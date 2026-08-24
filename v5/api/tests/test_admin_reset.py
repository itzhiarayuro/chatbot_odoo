"""POST /admin/reiniciar-conversaciones: borra estado de conversación para
arrancar una demo desde cero, sin tocar catálogo ni base de negocio."""

from fastapi.testclient import TestClient

from .. import main as main_module
from ..backends import fijar_backend
from ..backends.memoria import BackendMemoria
from ..config import Config
from ..ia.agente import MemoriaConversaciones


def _cliente_de_prueba():
    backend = BackendMemoria()
    fijar_backend(backend)
    main_module._config = Config()  # MODO_SIMULADO=true en conftest: sin token, pasa
    main_module._memoria = MemoriaConversaciones()
    client = TestClient(main_module.app)
    return client, backend


def test_reiniciar_conversaciones_responde_ok_con_backend_memoria():
    """Con BackendMemoria, reiniciar_conversaciones() es no-op (default de la
    interfaz) — el endpoint no debe fallar por eso."""
    client, _backend = _cliente_de_prueba()
    r = client.post("/admin/reiniciar-conversaciones")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["filas_borradas"] == {}


def test_reiniciar_conversaciones_limpia_memoria_conversacional():
    client, _backend = _cliente_de_prueba()
    main_module._memoria.agregar("3000000000", "user", "hola")
    assert main_module._memoria.leer("3000000000")

    client.post("/admin/reiniciar-conversaciones")
    assert main_module._memoria.leer("3000000000") == []
