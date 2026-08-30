"""Fase 3: preguntas de seguridad (KYC)."""

from ..flujo import MENSAJE_KYC_FALLIDO, MENSAJE_KYC_OK, gate_kyc, identificar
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
    assert r.texto == MENSAJE_KYC_OK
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
