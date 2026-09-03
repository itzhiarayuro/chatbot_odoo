"""Habeas Data en modo implícito (Config.habeas_data_modo == "implicito").

Feature flag, no reemplazo: el default sigue siendo "explicito" (el flujo
original, sin cambios), y este archivo prueba SOLO la rama nueva —
`test_clientes.py` sigue cubriendo el flujo explícito intacto.

Ver ADR-0001 (docs/adr/) para el contexto de negocio y la advertencia legal:
esto es consentimiento TÁCITO, y la Ley 1581 exige autorización previa,
EXPRESA e informada — la validez de este diseño es una decisión de negocio,
no algo que estas pruebas puedan certificar.
"""

from ..backends.memoria import BackendMemoria
from ..config import Config
from ..flujo import MENSAJE_HABEAS_IMPLICITO, gate_consentimiento
from ..modelos import Cliente, EtapaFlujo


def _config_implicita() -> Config:
    cfg = Config()
    cfg.habeas_data_modo = "implicito"
    return cfg


def test_primer_contacto_muestra_el_aviso_y_bloquea_ese_turno(backend):
    cliente = Cliente(canal="telegram", chat_id="1")
    r = gate_consentimiento(backend, cliente, "hola, quiero un filtro", _config_implicita())

    assert r.bloquear
    assert r.texto == MENSAJE_HABEAS_IMPLICITO
    assert not cliente.consentimiento_aceptado, "no se acepta solo, tiene que verse primero"


def test_cualquier_mensaje_despues_del_aviso_cuenta_como_continuar(backend):
    cliente = Cliente(canal="telegram", chat_id="2")
    gate_consentimiento(backend, cliente, "hola", _config_implicita())  # muestra el aviso

    r = gate_consentimiento(backend, cliente, "necesito una balata para un Rio 2019",
                            _config_implicita())

    assert not r.bloquear, "el segundo mensaje, sea el que sea, ya cuenta como continuar"
    assert cliente.consentimiento_aceptado
    assert cliente.etapa == EtapaFlujo.IDENTIFICACION


def test_un_texto_vacio_tras_el_aviso_tambien_cuenta(backend):
    """Cualquier mensaje — incluso vacío/ruido — es "seguir en la conversación".
    Solo el rechazo EXPLÍCITO frena."""
    cliente = Cliente(canal="telegram", chat_id="3")
    gate_consentimiento(backend, cliente, "hola", _config_implicita())

    r = gate_consentimiento(backend, cliente, "asdkjh", _config_implicita())
    assert not r.bloquear
    assert cliente.consentimiento_aceptado


def test_rechazo_explicito_se_respeta_incluso_en_modo_implicito(backend):
    """'Si continúas, aceptas' no puede leerse al revés como 'aunque digas
    que no, igual sigues'."""
    cliente = Cliente(canal="telegram", chat_id="4")
    gate_consentimiento(backend, cliente, "hola", _config_implicita())

    r = gate_consentimiento(backend, cliente, "No acepto", _config_implicita())

    assert r.bloquear
    assert not cliente.consentimiento_aceptado
    assert "1581" not in r.texto  # es el mensaje final, no vuelve a mostrar el aviso


def test_rechazo_explicito_en_el_primer_mensaje_tambien_se_respeta(backend):
    """El rechazo pesa más que 'mostrar el aviso primero': si el cliente ya
    dice que no desde el primer mensaje, no hace falta forzarlo a ver el
    aviso completo antes de creerle."""
    cliente = Cliente(canal="telegram", chat_id="5")
    r = gate_consentimiento(backend, cliente, "No acepto", _config_implicita())

    assert r.bloquear
    assert not cliente.consentimiento_aceptado


def test_consentimiento_ya_aceptado_no_repite_el_aviso(backend):
    """Idempotente entre turnos: una vez aceptado (tácita o explícitamente),
    los turnos siguientes no vuelven a preguntar nada — mismo contrato que el
    flujo explícito."""
    cliente = Cliente(canal="telegram", chat_id="6")
    gate_consentimiento(backend, cliente, "hola", _config_implicita())
    gate_consentimiento(backend, cliente, "sigo aquí", _config_implicita())

    r = gate_consentimiento(backend, cliente, "otra pregunta más", _config_implicita())
    assert not r.bloquear
    assert r.texto != MENSAJE_HABEAS_IMPLICITO


def test_sin_config_o_con_modo_invalido_cae_al_flujo_explicito(backend):
    """Falla cerrado: un typo en HABEAS_DATA_MODO no puede aflojar el
    consentimiento por accidente — cualquier valor que no sea exactamente
    "implicito" usa el flujo explícito (el más protector)."""
    from ..flujo import MENSAJE_HABEAS

    cfg_typo = Config()
    cfg_typo.habeas_data_modo = "implicta"  # typo real

    cliente = Cliente(canal="telegram", chat_id="7")
    r = gate_consentimiento(backend, cliente, "hola", cfg_typo)
    assert r.texto == MENSAJE_HABEAS  # el explícito, no el implícito

    cliente2 = Cliente(canal="telegram", chat_id="8")
    r2 = gate_consentimiento(backend, cliente2, "hola", config=None)
    assert r2.texto == MENSAJE_HABEAS


def test_modo_implicito_sigue_protegiendo_pii_del_turno_del_aviso(backend, config):
    """El fix de Habeas Data (main.py: no se guarda teléfono/texto antes del
    consentimiento) depende de `cliente.consentimiento_aceptado`. Verificar
    que en modo implícito ese flag se comporta igual: False durante el turno
    del aviso, True desde el turno en que el cliente sigue escribiendo — así
    la protección existente sigue aplicando sin cambios."""
    cliente = Cliente(canal="telegram", chat_id="9")

    r1 = gate_consentimiento(backend, cliente, "mi cedula es 123, necesito ayuda",
                             _config_implicita())
    assert not cliente.consentimiento_aceptado, "durante el aviso, todavía no hay autorización"

    gate_consentimiento(backend, cliente, "sigo aquí", _config_implicita())
    assert cliente.consentimiento_aceptado
