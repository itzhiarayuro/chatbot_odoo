"""Round-trip de Cliente/FichaCliente <-> fila de Sheets (backend Sheets).

Misma idea que test_sheets_pedidos.py: `fila_desde_cliente`/`cliente_desde_fila`
y `fila_desde_ficha`/`ficha_desde_fila` deben ser inversas exactas para TODOS
los campos del modelo. Se extiende aquí porque el bug real más reciente (el
bot repitiendo la pregunta de seguridad en bucle) vivía justo en esta pestaña:
kyc_verificado/kyc_campo_pendiente se escribían bien, pero el rango de LECTURA
truncado en 'A:Z' no alcanzaba a traerlos de vuelta una vez que Clientes pasó
de 26 columnas.

El round-trip por sí solo NO habría atrapado ese bug específico (vivía en el
rango de la llamada a la API de Sheets, no en el mapeo de campos) — para eso
está `test_columna_a1_pasa_de_z` en test_sheets_pedidos.py. Lo que SÍ atrapa
este archivo es la otra mitad del mismo problema estructural: un campo nuevo
que se agregue al modelo y se quede fuera de `fila_desde_*` o de `CABECERAS`
sin que ningún test lo note. Entre las dos pruebas, un campo nuevo no puede
quedar sin persistir/leer en silencio de ninguna de las dos formas.
"""

from ..backends.sheets import (
    CABECERAS,
    cliente_desde_fila,
    ficha_desde_fila,
    fila_desde_cliente,
    fila_desde_ficha,
)
from ..modelos import Cliente, EstadoCliente, EtapaFlujo, FichaCliente, TipoCliente, TipoDocumento, ahora


def _cliente_completo() -> Cliente:
    """Un Cliente con TODOS los campos poblados con valores no-default, para
    que el round-trip no pase "por accidente" comparando ceros/vacíos contra
    ceros/vacíos."""
    return Cliente(
        telefono="3001234567",
        chat_id="chat-001",
        nombre="Cliente de Prueba",
        canal="whatsapp",
        direccion="Calle 1 # 2-3",
        creado_en=ahora(),
        ultimo_contacto=ahora(),
        id_cliente="CLI-000099",
        nit="900123456",
        tipo=TipoCliente.CREDITO,
        estado_cliente=EstadoCliente.BLOQUEADO,
        saldo_deuda=2_500_000.0,
        correo="cliente@ejemplo.com",
        ciudad="Medellín",
        placa="ABC123",
        ref_ultimo_pedido="PED-000042",
        cupo_credito=10_000_000.0,
        consentimiento_aceptado=True,
        oferta_reenvio_habeas=True,
        etapa=EtapaFlujo.KYC,
        esperando_nit=True,
        nit_intentos=2,
        confirmar_nuevo=True,
        esperando_tipo_documento=True,
        tipo_documento_declarado=TipoDocumento.NIT,
        registro_paso="ciudad",
        kyc_verificado=True,
        kyc_campo_pendiente="placa",
        kyc_intentos=1,
        perfil_cargado=True,
    )


def _ficha_completa() -> FichaCliente:
    return FichaCliente(
        id_cliente="CLI-000099",
        nombre="Cliente de Prueba SAS",
        celular="3001234567",
        nit="900123456",
        tipo_documento=TipoDocumento.NIT,
        tipo=TipoCliente.CREDITO,
        estado=EstadoCliente.BLOQUEADO,
        saldo_deuda=2_500_000.0,
        correo="ficha@ejemplo.com",
        direccion="Calle 1 # 2-3",
        ciudad="Medellín",
        placa="ABC123",
        ref_ultimo_pedido="PED-000042",
        cupo_credito=10_000_000.0,
    )


def test_round_trip_cliente_completo_preserva_todos_los_campos():
    original = _cliente_completo()
    reconstruido = cliente_desde_fila(fila_desde_cliente(original))
    assert reconstruido.model_dump() == original.model_dump()


def test_round_trip_preserva_kyc_para_que_no_repita_la_pregunta_en_bucle():
    # Caso concreto del bug reportado: la respuesta a la pregunta de
    # seguridad debe seguir ahí al "recargar" el cliente (como pasa en cada
    # request contra Sheets), o el bot vuelve a preguntar desde cero.
    original = _cliente_completo()
    reconstruido = cliente_desde_fila(fila_desde_cliente(original))
    assert reconstruido.kyc_verificado is True
    assert reconstruido.kyc_campo_pendiente == "placa"
    assert reconstruido.kyc_intentos == 1


def test_round_trip_preserva_tipo_documento_declarado():
    original = _cliente_completo()
    reconstruido = cliente_desde_fila(fila_desde_cliente(original))
    assert reconstruido.esperando_tipo_documento is True
    assert reconstruido.tipo_documento_declarado == TipoDocumento.NIT


def test_cliente_desde_fila_campos_faltantes_usa_defaults_seguros():
    # Fila mínima (como una hoja vieja sin las columnas nuevas todavía): no
    # debe reventar, y los campos ausentes caen a defaults seguros — nunca a
    # un valor que salte una pregunta ya hecha (tipo=None, no CONTADO).
    minimo = cliente_desde_fila({"telefono": "300"})
    assert minimo.telefono == "300"
    assert minimo.kyc_verificado is False
    assert minimo.kyc_campo_pendiente == ""
    assert minimo.tipo_documento_declarado is None
    assert minimo.tipo is None  # "" se mapea a None, no a CONTADO


def test_round_trip_ficha_completa_preserva_todos_los_campos():
    original = _ficha_completa()
    reconstruido = ficha_desde_fila(fila_desde_ficha(original))
    assert reconstruido is not None
    assert reconstruido.model_dump() == original.model_dump()


def test_ficha_desde_fila_vacia_devuelve_none():
    assert ficha_desde_fila({"celular": "", "nombre": ""}) is None
    assert ficha_desde_fila({}) is None


def test_ficha_desde_fila_campos_faltantes_usa_defaults_seguros():
    minimo = ficha_desde_fila({"celular": "3001234567", "nombre": "X"})
    assert minimo is not None
    assert minimo.tipo == TipoCliente.CONTADO
    assert minimo.estado == EstadoCliente.ACTIVO
    assert minimo.tipo_documento == TipoDocumento.CEDULA


# --- Ningún campo puede quedar fuera de CABECERAS ----------------------------
#
# _escribir_todo() deriva las columnas que de verdad se escriben ESTRICTAMENTE
# de CABECERAS[pestana] (`[r.get(col, "") for col in cabecera]`) — una clave
# presente en el dict de fila_desde_* pero AUSENTE de CABECERAS se descarta en
# silencio al escribir, sin error. Así se coló originalmente el bug de 2FA en
# Pedidos. Estas dos pruebas cierran esa misma clase de bug para Clientes y
# Clientes_Seguridad: si alguien agrega un campo al modelo y a fila_desde_*
# pero se olvida de sumarlo a CABECERAS, fallan aquí en vez de en producción.

def test_todas_las_claves_de_fila_desde_cliente_estan_en_cabeceras():
    claves = set(fila_desde_cliente(_cliente_completo()).keys())
    faltantes = claves - set(CABECERAS["Clientes"])
    assert not faltantes, f"columnas que _escribir_todo descartaría en silencio: {faltantes}"


def test_todas_las_claves_de_fila_desde_ficha_estan_en_cabeceras():
    claves = set(fila_desde_ficha(_ficha_completa()).keys())
    faltantes = claves - set(CABECERAS["Clientes_Seguridad"])
    assert not faltantes, f"columnas que _escribir_todo descartaría en silencio: {faltantes}"
