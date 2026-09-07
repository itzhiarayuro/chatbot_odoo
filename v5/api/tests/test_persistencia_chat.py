"""Regresión: cada turno de /chat es una llamada HTTP nueva. Si un gate que
bloquea no guarda el cliente, el siguiente turno pierde la etapa y el bot
repite la misma pregunta en bucle en vez de avanzar."""

from fastapi.testclient import TestClient

from .. import main as main_module
from ..backends import fijar_backend
from ..backends.memoria import BackendMemoria
from ..config import Config


def _cliente_de_prueba():
    backend = BackendMemoria()
    fijar_backend(backend)
    main_module._config = Config()
    main_module._buffer_lock = None
    client = TestClient(main_module.app)
    return client, backend


def test_consentimiento_persiste_entre_turnos():
    client, backend = _cliente_de_prueba()
    body = {"canal": "telegram", "chat_id": "turno-1", "telefono": "3000000111"}

    r1 = client.post("/chat", json={**body, "texto": "hola"})
    assert r1.status_code == 200
    assert "1581" in r1.json()["respuesta"] or "Acepto" in r1.json()["respuesta"]

    r2 = client.post("/chat", json={**body, "texto": "Acepto"})
    assert r2.status_code == 200
    # Si no persistió el consentimiento, este turno vuelve a pedir Habeas Data.
    assert "1581" not in r2.json()["respuesta"]

    cliente = backend.obtener_cliente_por_telefono("3000000111")
    assert cliente is not None
    assert cliente.consentimiento_aceptado is True


def test_consentimiento_acepta_si_sin_tilde_entre_turnos():
    client, backend = _cliente_de_prueba()
    body = {"canal": "telegram", "chat_id": "turno-si", "telefono": "3000000222"}

    r1 = client.post("/chat", json={**body, "texto": "hola"})
    assert r1.status_code == 200
    assert "Acepto" in r1.json()["respuesta"]

    r2 = client.post("/chat", json={**body, "texto": "si"})
    assert r2.status_code == 200
    assert "política de protección de datos" not in r2.json()["respuesta"]
    assert "Autoriza el tratamiento" not in r2.json()["respuesta"]

    cliente = backend.obtener_cliente_por_telefono("3000000222")
    assert cliente is not None
    assert cliente.consentimiento_aceptado is True


def test_identificacion_persiste_y_no_repite_pregunta():
    """El bot pide un solo dato (cédula/NIT) y nunca pregunta ni anuncia
    crédito/contado — eso se resuelve internamente contra la ficha."""
    client, backend = _cliente_de_prueba()
    body = {"canal": "telegram", "chat_id": "turno-2", "telefono": "3105551003"}  # Andrés, contado

    client.post("/chat", json={**body, "texto": "hola"})
    client.post("/chat", json={**body, "texto": "Acepto"})
    r3 = client.post("/chat", json={**body, "texto": "hola"})
    assert r3.status_code == 200
    assert "Crédito" not in r3.json()["respuesta"] and "Contado" not in r3.json()["respuesta"]

    r4 = client.post("/chat", json={**body, "texto": "800111222"})  # NIT real de Andrés
    respuesta = r4.json()["respuesta"]
    assert "credito" not in respuesta.lower() and "crédito" not in respuesta.lower()

    cliente = backend.obtener_cliente_por_telefono("3105551003")
    assert cliente is not None
    assert cliente.etapa.value in ("KYC", "ASESORIA")


def test_credito_pide_nit_y_lo_valida_entre_turnos():
    """Regresión: la pregunta de identificación y el NIT comparten
    etapa=TIPO. Sin una bandera explícita, el turno donde el cliente escribe
    el NIT se malinterpretaba como una respuesta inválida y el bot volvía a
    preguntar en vez de validar el NIT — se vio en vivo contra el servicio
    desplegado antes de este fix."""
    client, backend = _cliente_de_prueba()
    body = {"canal": "telegram", "chat_id": "turno-3", "telefono": "3105551001"}  # Carlos, crédito

    client.post("/chat", json={**body, "texto": "hola"})
    client.post("/chat", json={**body, "texto": "Acepto"})
    client.post("/chat", json={**body, "texto": "hola"})  # dispara la pregunta de ID
    r = client.post("/chat", json={**body, "texto": "900123456"})  # NIT real de Carlos

    respuesta = r.json()["respuesta"]
    assert "Crédito" not in respuesta and "Contado" not in respuesta  # no repreguntó ni anunció
    cliente = backend.obtener_cliente_por_telefono("3105551001")
    assert cliente.esperando_nit is False
    assert cliente.etapa.value in ("KYC", "ASESORIA")
