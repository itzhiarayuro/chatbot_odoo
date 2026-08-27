"""Round-trip de Pedido <-> fila de Sheets (backend Sheets).

Lógica pura (sin llamar a la API de Google): `fila_desde_pedido` y
`pedido_desde_fila` deben ser inversas exactas para TODOS los campos del
modelo. Así se coló el bug real donde el código de verificación 2FA siempre
salía "incorrecto": el campo se guardaba en el Pedido en memoria, pero
`guardar_pedido` nunca lo escribía en la hoja y `listar_pedidos` nunca lo
releía, junto con flete, despachado, reserva y pago parcial confirmado — todos
ausentes del mapeo de columnas desde que se agregaron (Fases 6 y 7). Como
`BackendMemoria` guarda el objeto Pedido completo (no pasa por un dict de
fila), los tests contra ese backend nunca lo habrían detectado.

Este test round-trip existe para que un campo NUEVO que se agregue a `Pedido`
en el futuro y se quede sin persistir/leer, falle aquí — no en producción,
con un cliente esperando su código de verificación.
"""

from datetime import timedelta

from ..backends.sheets import CABECERAS, fila_desde_pedido, pedido_desde_fila
from ..modelos import EstadoPedido, LineaPedido, Pedido, ahora


def _pedido_completo() -> Pedido:
    """Un pedido con TODOS los campos poblados con valores no-default, para
    que el round-trip no pase "por accidente" comparando ceros/vacíos contra
    ceros/vacíos."""
    ahora_ = ahora()
    return Pedido(
        pedido_id="PED-0001",
        telefono="3001234567",
        cliente="Cliente de Prueba",
        canal="whatsapp",
        destino="3001234567",
        direccion_entrega="Calle 1 # 2-3",
        lineas=[LineaPedido(default_code="BAL-NV-01", name="Balata", qty=2, list_price=320000)],
        estado=EstadoPedido.PAGADO,
        creado_en=ahora_,
        pago_referencia="REF-123",
        pago_validado_en=ahora_ + timedelta(minutes=5),
        factura_numero="FAC-0001",
        facturado_en=ahora_ + timedelta(minutes=10),
        reserva_expira_en=ahora_ + timedelta(hours=2),
        total_pagado_confirmado=150000.0,
        dosfa_codigo="123456",
        dosfa_expira_en=ahora_ + timedelta(minutes=15),
        dosfa_intentos=2,
        dosfa_verificado=True,
        despachado=True,
        bodega_asignada="BOD-NORTE",
        flete=15000.0,
    )


def test_round_trip_pedido_completo_preserva_todos_los_campos():
    original = _pedido_completo()
    reconstruido = pedido_desde_fila(fila_desde_pedido(original))
    assert reconstruido is not None
    assert reconstruido.model_dump() == original.model_dump()


def test_round_trip_preserva_2fa_para_que_el_codigo_se_pueda_verificar():
    # Caso concreto del bug reportado: el código llega bien, pero al
    # "recargar" el pedido (como pasa en cada request contra Sheets), el
    # código debe seguir ahí para poder compararlo.
    original = _pedido_completo()
    reconstruido = pedido_desde_fila(fila_desde_pedido(original))
    assert reconstruido.dosfa_codigo == "123456"
    assert reconstruido.dosfa_intentos == 2
    assert reconstruido.dosfa_verificado is True


def test_round_trip_preserva_flete_despachado_reserva_y_pago_parcial():
    original = _pedido_completo()
    reconstruido = pedido_desde_fila(fila_desde_pedido(original))
    assert reconstruido.flete == 15000.0
    assert reconstruido.despachado is True
    assert reconstruido.bodega_asignada == "BOD-NORTE"
    assert reconstruido.total_pagado_confirmado == 150000.0
    assert reconstruido.reserva_expira_en is not None


def test_pedido_desde_fila_sin_pedido_id_devuelve_none():
    assert pedido_desde_fila({"pedido_id": ""}) is None


def test_pedido_desde_fila_campos_faltantes_usa_defaults_seguros():
    # Fila mínima (como una hoja vieja sin las columnas nuevas todavía): no
    # debe reventar, y los campos ausentes caen a los defaults del modelo.
    minimo = pedido_desde_fila({"pedido_id": "PED-0002", "telefono": "300"})
    assert minimo is not None
    assert minimo.dosfa_codigo == ""
    assert minimo.dosfa_verificado is False
    assert minimo.despachado is False
    assert minimo.flete == 0.0


# --- Lectura de columnas más allá de Z (regresión KYC en bucle) --------------

def test_columna_a1_pasa_de_z():
    """El rango de lectura/limpieza se calcula por número de columna, no con un
    tope fijo 'A:Z'. La pestaña Clientes ya pasa de 26 columnas, así que
    truncar en Z dejaba sin leer kyc_verificado/kyc_campo_pendiente (col 27+),
    y el bot repetía la pregunta de seguridad en bucle porque cada turno
    releía esos campos como vacíos."""
    from ..backends.sheets import CABECERAS, BackendSheets

    a1 = BackendSheets._columna_a1
    assert a1(1) == "A"
    assert a1(26) == "Z"
    assert a1(27) == "AA"
    assert a1(30) == "AD"
    assert a1(52) == "AZ"
    assert a1(53) == "BA"

    # Ninguna columna gestionada puede caer más allá de lo que el rango cubre:
    # como ahora el rango se deriva de len(cabecera), esto se cumple por
    # construcción — pero se deja explícito que Clientes YA supera la Z.
    assert len(CABECERAS["Clientes"]) > 26
    # kyc_campo_pendiente, el campo cuyo truncamiento causaba el bucle, debe
    # existir y estar entre las columnas ahora sí legibles.
    assert "kyc_campo_pendiente" in CABECERAS["Clientes"]


def test_todas_las_claves_de_fila_desde_pedido_estan_en_cabeceras():
    # Misma protección que test_sheets_clientes.py: una clave presente en
    # fila_desde_pedido pero ausente de CABECERAS["Pedidos"] se descarta en
    # silencio al escribir (_escribir_todo itera solo sobre CABECERAS) — así
    # se coló originalmente el bug de 2FA que motivó este archivo.
    claves = set(fila_desde_pedido(_pedido_completo()).keys())
    faltantes = claves - set(CABECERAS["Pedidos"])
    assert not faltantes, f"columnas que _escribir_todo descartaría en silencio: {faltantes}"
