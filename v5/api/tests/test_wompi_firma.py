"""Alcance de la firma del webhook de Wompi.

La lista `signature.properties` viene en el PROPIO cuerpo del webhook, así que
quien controla el cuerpo elige qué campos quedan cubiertos por el checksum.
Sin exigir un mínimo, `properties: []` firmaba la cadena vacía y dejaba
`reference` y `amount_in_cents` —los dos campos con los que se decide a qué
pedido se le acredita cuánto— completamente libres.

Forjar desde cero sigue requiriendo el secreto de eventos (el falla-cerrado de
`validar_evento` está bien). El riesgo real es un cuerpo legítimo filtrado (un
log de n8n, un proxy, un reintento capturado) convertido en "acredita lo que
quieras donde quieras".
"""

import hashlib

from ..config import Config
from ..pagos.wompi import validar_evento

SECRETO = "secreto-de-eventos-de-prueba"
PROPIEDADES = ["transaction.id", "transaction.status", "transaction.amount_in_cents"]


def _config() -> Config:
    cfg = Config()
    cfg.wompi_events_secret = SECRETO
    return cfg


def _cuerpo(propiedades, *, referencia="PED-000001", monto=100_000,
            estado="APPROVED", tid="tx-1", timestamp=1_700_000_000):
    datos = {
        "transaction": {
            "id": tid, "status": estado,
            "amount_in_cents": monto, "reference": referencia,
        }
    }
    valores = []
    for ruta in propiedades:
        nodo = datos
        for parte in ruta.split("."):
            nodo = nodo.get(parte, "") if isinstance(nodo, dict) else ""
        valores.append(str(nodo))
    cadena = "".join(valores) + str(timestamp) + SECRETO
    return {
        "data": datos,
        "timestamp": timestamp,
        "signature": {
            "properties": propiedades,
            "checksum": hashlib.sha256(cadena.encode()).hexdigest(),
        },
    }


def test_un_evento_bien_firmado_se_acepta():
    evento = validar_evento(_config(), _cuerpo(PROPIEDADES))
    assert evento.valido and evento.aprobado
    assert evento.referencia == "PED-000001"
    assert evento.monto_centavos == 100_000


def test_properties_vacias_no_firman_nada_y_se_rechazan():
    """El atacante elige no firmar nada y el checksum de la cadena vacía
    valida igual: quedaba libre para poner cualquier monto y cualquier pedido."""
    cuerpo = _cuerpo([], monto=999_999_900)
    assert not validar_evento(_config(), cuerpo).valido


def test_una_firma_que_no_cubre_el_monto_se_rechaza():
    cuerpo = _cuerpo(["transaction.id", "transaction.status"])
    assert not validar_evento(_config(), cuerpo).valido


def test_una_firma_que_no_cubre_el_estado_se_rechaza():
    cuerpo = _cuerpo(["transaction.id", "transaction.amount_in_cents"])
    assert not validar_evento(_config(), cuerpo).valido


def test_manipular_el_monto_invalida_el_checksum():
    cuerpo = _cuerpo(PROPIEDADES)
    cuerpo["data"]["transaction"]["amount_in_cents"] = 1
    assert not validar_evento(_config(), cuerpo).valido


def test_sin_secreto_de_eventos_no_se_acepta_nada():
    cfg = Config()
    cfg.wompi_events_secret = ""
    assert not validar_evento(cfg, _cuerpo(PROPIEDADES)).valido


def test_un_estado_no_aprobado_no_libera_el_pedido():
    evento = validar_evento(_config(), _cuerpo(PROPIEDADES, estado="DECLINED"))
    assert evento.valido and not evento.aprobado
