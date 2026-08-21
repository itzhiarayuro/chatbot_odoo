"""Fase 3: preguntas de seguridad (KYC)."""

from ..flujo import MENSAJE_KYC_FALLIDO, gate_kyc, identificar
from ..modelos import Cliente, EtapaFlujo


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
    assert not r.bloquear
    assert cliente.kyc_verificado


def test_kyc_respuesta_incorrecta_reintenta(backend):
    cliente = _cliente_carlos_en_asesoria(backend)
    gate_kyc(backend, cliente, "")
    r = gate_kyc(backend, cliente, "esto no coincide con nada")
    assert r.bloquear
    assert not cliente.kyc_verificado
    assert cliente.kyc_intentos == 1


def test_kyc_tres_fallos_deriva_a_humano(backend):
    cliente = _cliente_carlos_en_asesoria(backend)
    gate_kyc(backend, cliente, "")
    for _ in range(3):
        r = gate_kyc(backend, cliente, "respuesta mala")
    assert r.bloquear
    assert r.texto == MENSAJE_KYC_FALLIDO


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
