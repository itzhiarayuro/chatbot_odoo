"""Fase 3: preguntas de seguridad (KYC)."""

from ..flujo import (
    MENSAJE_KYC_FALLIDO, gate_kyc, identificar, saludo_identificado,
)
from ..modelos import Cliente, EtapaFlujo, FichaCliente, TipoCliente


def _cliente_carlos_en_asesoria(backend) -> Cliente:
    cliente = Cliente(telefono="3105551001", canal="telegram", chat_id="99")
    cliente.consentimiento_aceptado = True
    cliente = identificar(backend, cliente)
    cliente.etapa = EtapaFlujo.ASESORIA
    return cliente


def test_kyc_pregunta_una_vez_y_bloquea(backend):
    cliente = _cliente_carlos_en_asesoria(backend)
    r = gate_kyc(backend, cliente, "hola")
    assert r.bloquear
    assert cliente.kyc_campo_pendiente
    assert not cliente.kyc_verificado


def test_kyc_respuesta_correcta_desbloquea(backend):
    cliente = _cliente_carlos_en_asesoria(backend)
    gate_kyc(backend, cliente, "")  # dispara la pregunta, fija el campo
    campo = cliente.kyc_campo_pendiente
    valor_correcto = {
        "ciudad": cliente.ciudad,
        "placa": cliente.placa,
        "ref_ultimo_pedido": cliente.ref_ultimo_pedido,
    }[campo]
    r = gate_kyc(backend, cliente, valor_correcto)
    # bloquear=True (no False): el gate cierra el turno con una confirmación
    # limpia, en vez de dejar caer el texto de la respuesta de seguridad
    # (ej. una placa como "ABC123") crudo al agente de IA libre — ver el bug
    # de seguridad real de abajo.
    assert r.bloquear
    assert r.texto == saludo_identificado(r.cliente)
    assert cliente.kyc_verificado


def test_kyc_respuesta_correcta_no_se_cuela_al_agente_como_mensaje_libre(backend):
    """Bug de seguridad real reportado en producción: gate_kyc validaba bien
    la placa (nunca sobrescribía cliente.placa, nunca dejaba pasar una placa
    incorrecta), pero al acertar devolvía bloquear=False — como es el ÚLTIMO
    gate determinista antes del agente, el mismo texto de la respuesta de
    seguridad ('ABC123') caía crudo al modelo de lenguaje en el mismo turno,
    que lo interpretaba como una consulta de producto ('no tengo el ABC123
    exacto...') o como dato de vehículo a guardar en el perfil. El fix es que
    el gate corte el turno ahí mismo — de vuelta hacia el llamador (main.py)
    esto se traduce en bloquear=True, así que /chat nunca invoca al agente
    con ese texto."""
    cliente = _cliente_carlos_en_asesoria(backend)
    cliente.kyc_campo_pendiente = "placa"
    placa_real = cliente.placa

    r = gate_kyc(backend, cliente, placa_real)
    assert r.bloquear, (
        "gate_kyc debe bloquear el turno tras una validación exitosa, para "
        "que /chat nunca reenvíe la respuesta de seguridad al agente de IA "
        "libre como si fuera un mensaje normal del cliente"
    )
    assert cliente.placa == placa_real  # nunca se sobrescribe con la respuesta dada


def test_kyc_respuesta_incorrecta_reintenta(backend):
    cliente = _cliente_carlos_en_asesoria(backend)
    gate_kyc(backend, cliente, "")
    r = gate_kyc(backend, cliente, "esto no coincide con nada")
    assert r.bloquear
    assert not cliente.kyc_verificado
    assert cliente.kyc_intentos == 1


def test_kyc_tres_fallos_deriva_a_humano_y_no_deja_al_cliente_sin_salida(backend):
    """Bug reportado: al agotar los 3 intentos el gate seguía bloqueando
    (bloquear=True) sin cambiar ningún estado, así que en el siguiente turno
    gate_kyc volvía a caer aquí y repetía el mismo mensaje para siempre — un
    loop real, sin que ningún humano se enterara. Tras el tercer fallo debe
    DESBLOQUEAR (mismo patrón de escape que gate_nit) para que la
    conversación pueda seguir."""
    cliente = _cliente_carlos_en_asesoria(backend)
    gate_kyc(backend, cliente, "")
    for _ in range(3):
        r = gate_kyc(backend, cliente, "respuesta mala")
    assert not r.bloquear
    assert r.texto == MENSAJE_KYC_FALLIDO

    # Y el turno siguiente NO debe volver a preguntar (eso sería el loop).
    r2 = gate_kyc(backend, cliente, "necesito una bujía")
    assert not r2.bloquear


def test_kyc_no_aplica_a_cliente_sin_ficha(backend):
    cliente = Cliente(telefono="3000000000", canal="telegram", chat_id="1")
    cliente.consentimiento_aceptado = True
    cliente.etapa = EtapaFlujo.ASESORIA
    r = gate_kyc(backend, cliente, "hola")
    assert not r.bloquear


def test_kyc_ya_verificado_no_vuelve_a_preguntar(backend):
    cliente = _cliente_carlos_en_asesoria(backend)
    cliente.kyc_verificado = True
    r = gate_kyc(backend, cliente, "cualquier cosa")
    assert not r.bloquear


def test_kyc_descarta_valores_de_relleno_como_placa_cero(backend):
    """Una ficha con placa='0' (nunca se cargó una placa real, quedó ese
    relleno) no debe usarse como pregunta de seguridad: la comparación por
    substring (`esperado in dado`) haría que CUALQUIER mensaje con un '0' en
    algún lado —p.ej. un año como '2010'— la "acertara" sin verificar nada."""
    backend.guardar_ficha(FichaCliente(
        nombre="Cliente Placa Vacia", celular="3200000099",
        nit="777000111", tipo=TipoCliente.CONTADO,
        ciudad="Cali", placa="0",
    ))
    cliente = Cliente(telefono="3200000099", canal="telegram", chat_id="88")
    cliente.consentimiento_aceptado = True
    cliente = identificar(backend, cliente)
    cliente.etapa = EtapaFlujo.ASESORIA

    r = gate_kyc(backend, cliente, "hola")
    assert r.bloquear
    # Con placa='0' descartada, el único campo real disponible es ciudad.
    assert cliente.kyc_campo_pendiente == "ciudad"

    # Un mensaje que NO es la ciudad, pero que sí contiene un "0" (como
    # cualquier año), no debe pasar la verificación.
    r2 = gate_kyc(backend, cliente, "necesito una pieza para mi carro modelo 2010")
    assert r2.bloquear
    assert not cliente.kyc_verificado


# ---------------------------------------------------------------------------
# Endurecimiento de seguridad
# ---------------------------------------------------------------------------


def test_kyc_agotado_no_regala_la_identidad_de_otro_cliente(backend):
    """Bug de seguridad real: al agotar los 3 intentos el gate hacía
    `kyc_verificado = True` — el único control de identidad del sistema se
    auto-desactivaba justo al fallarlo.

    Como `gate_nit` adopta la ficha de cualquiera que teclee un número de
    identificación, y un NIT en Colombia es dato público, bastaba con fallar
    tres veces la pregunta de seguridad para quedar operando con el nombre,
    correo, dirección, placa, cupo de crédito e historial de otra persona.

    Ahora la ficha se DESADOPTA: la conversación sigue (sin loop), pero como
    un desconocido de contado."""
    cliente = _cliente_carlos_en_asesoria(backend)
    assert cliente.id_cliente and cliente.correo  # la ficha ajena está cargada

    gate_kyc(backend, cliente, "")
    for _ in range(3):
        gate_kyc(backend, cliente, "respuesta mala")

    assert not cliente.kyc_verificado, "fallar el KYC no puede marcarlo como superado"
    assert cliente.kyc_fallido
    for campo in ("id_cliente", "nit", "correo", "direccion", "ciudad",
                  "placa", "ref_ultimo_pedido", "nombre"):
        assert not getattr(cliente, campo), f"quedó dato de la ficha ajena en {campo}"
    assert cliente.cupo_credito == 0.0
    assert cliente.tipo == TipoCliente.CONTADO


def test_tras_kyc_fallido_no_se_puede_readoptar_la_ficha(backend):
    """Desadoptar sería inútil si bastara con volver a dar el mismo número, o
    con que el modelo llamara `consultar_cliente`. `aplicar_ficha` es el único
    camino de adopción y queda cerrado para esta conversación."""
    from ..flujo import aplicar_ficha

    cliente = _cliente_carlos_en_asesoria(backend)
    ficha = backend.obtener_ficha_por_celular("3105551001")
    assert ficha is not None

    gate_kyc(backend, cliente, "")
    for _ in range(3):
        gate_kyc(backend, cliente, "respuesta mala")

    aplicar_ficha(cliente, ficha)
    assert not cliente.id_cliente, "la ficha se readoptó tras un KYC fallido"
    assert cliente.cupo_credito == 0.0


def test_kyc_no_se_pasa_enumerando_todas_las_respuestas(backend):
    """La comparación era `esperado in dado` (substring), así que un solo
    mensaje con todas las ciudades posibles superaba la pregunta sin saber la
    respuesta. Ahora exige coincidencia exacta."""
    cliente = _cliente_carlos_en_asesoria(backend)
    cliente.kyc_campo_pendiente = "ciudad"
    ciudad_real = cliente.ciudad

    r = gate_kyc(
        backend, cliente,
        f"bogota medellin cali barranquilla cartagena bucaramanga {ciudad_real} pereira",
    )
    assert not cliente.kyc_verificado, "una lista de opciones no puede pasar el KYC"
    assert r.bloquear


def test_kyc_sigue_aceptando_la_respuesta_exacta_con_ruido_de_formato(backend):
    """No se puede volver tan estricto que rechace al cliente legítimo: la
    normalización (minúsculas, tildes, puntuación) tiene que seguir aplicando."""
    cliente = _cliente_carlos_en_asesoria(backend)
    cliente.kyc_campo_pendiente = "ciudad"
    r = gate_kyc(backend, cliente, f"  {cliente.ciudad.upper()}.  ")
    assert cliente.kyc_verificado
    assert r.texto == saludo_identificado(r.cliente)


# --- saludo tras validar identidad -------------------------------------------


def test_saludo_identificado_usa_el_primer_nombre_y_presenta_al_asesor():
    from ..flujo import saludo_identificado
    from ..ia.persona import NOMBRE_ASESOR

    saludo = saludo_identificado(Cliente(nombre="JUAN CARLOS PEREZ GOMEZ"))
    assert "Hola Juan," in saludo
    # Ni el nombre completo ni lenguaje de sistema.
    assert "PEREZ" not in saludo
    assert "identidad" not in saludo.lower()
    assert NOMBRE_ASESOR in saludo


def test_saludo_identificado_sin_nombre_no_deja_hueco():
    """Ficha sin nombre: se saluda igual, sin inventar uno y sin un "Hola ,"."""
    from ..flujo import saludo_identificado

    saludo = saludo_identificado(Cliente(nombre=""))
    assert saludo.startswith("Hola, ")
    assert "Hola ," not in saludo
