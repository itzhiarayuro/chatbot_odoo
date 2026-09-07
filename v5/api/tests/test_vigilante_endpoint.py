"""/vigilante/*: el endpoint HTTP, la autenticación y el modo apagado por
defecto — no vuelve a probar las reglas (eso es test_vigilante_deteccion.py)
ni el tick puro (test_vigilante_tick.py)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from .. import main as main_module
from ..backends import fijar_backend
from ..backends.memoria import BackendMemoria
from ..config import Config
from ..eventos import fijar_registro_eventos
from ..eventos.almacenes.memoria import AlmacenMemoria
from ..eventos.modelos import Evento, TipoEvento
from ..eventos.registro import RegistroEventos
from ..herramientas import todas as todas_las_herramientas
from ..ia.agente import Agente, MemoriaConversaciones
from ..ia.rotador import Rotador
from ..vigilante import fijar_bitacora
from ..vigilante.almacenes.memoria import AlmacenIncidentesMemoria
from ..vigilante.bitacora import Bitacora


def _cliente_de_prueba(modo: str = "observa", api_token: str = "secreto-api"):
    backend = BackendMemoria()
    fijar_backend(backend)
    registro = RegistroEventos(AlmacenMemoria())
    fijar_registro_eventos(registro)
    bitacora = Bitacora(AlmacenIncidentesMemoria())
    fijar_bitacora(bitacora)

    cfg = Config()
    cfg.api_token = api_token
    cfg.config_admin_token = "secreto-admin"
    cfg.vigilante_modo = modo
    main_module._config = cfg
    main_module._agente = Agente(
        Rotador(config=cfg, proveedores=[]), todas_las_herramientas(),
        MemoriaConversaciones(), cfg,
    )
    return TestClient(main_module.app), registro, bitacora


def test_tick_sin_token_rechaza():
    client, _, _ = _cliente_de_prueba()
    assert client.post("/vigilante/tick").status_code == 401


def test_tick_en_modo_apagado_no_detecta_nada():
    client, registro, bitacora = _cliente_de_prueba(modo="apagado")
    registro.almacen.registrar(Evento(
        tipo=TipoEvento.MENSAJE_RECIBIDO, conversacion_id="c1",
        ocurrido_en=datetime.now(timezone.utc) - timedelta(minutes=10),
    ))

    r = client.post("/vigilante/tick", headers={"x-api-key": "secreto-api"})

    assert r.status_code == 200
    assert r.json() == {"ok": True, "modo": "apagado", "incidentes": 0}
    assert bitacora.listar_abiertos() == []


def test_tick_en_modo_observa_detecta_y_es_consultable():
    client, registro, bitacora = _cliente_de_prueba(modo="observa")
    registro.almacen.registrar(Evento(
        tipo=TipoEvento.MENSAJE_RECIBIDO, conversacion_id="c1",
        ocurrido_en=datetime.now(timezone.utc) - timedelta(minutes=10),
    ))

    r = client.post("/vigilante/tick", headers={"x-api-key": "secreto-api"})
    assert r.json()["incidentes"] == 1

    listado = client.get("/vigilante/incidentes", headers={"x-api-key": "secreto-admin"})
    assert listado.status_code == 200
    assert len(listado.json()) == 1


def test_incidentes_sin_token_rechaza():
    client, _, _ = _cliente_de_prueba()
    assert client.get("/vigilante/incidentes").status_code == 401


def test_resolver_incidente():
    client, registro, bitacora = _cliente_de_prueba(modo="observa")
    registro.almacen.registrar(Evento(
        tipo=TipoEvento.MENSAJE_RECIBIDO, conversacion_id="c1",
        ocurrido_en=datetime.now(timezone.utc) - timedelta(minutes=10),
    ))
    client.post("/vigilante/tick", headers={"x-api-key": "secreto-api"})
    incidente_id = bitacora.listar_abiertos()[0].incidente_id

    r = client.post(
        f"/vigilante/incidentes/{incidente_id}/resolver",
        headers={"x-api-key": "secreto-admin"},
    )
    assert r.status_code == 200
    assert bitacora.listar_abiertos() == []


def test_resolver_incidente_inexistente_da_404():
    client, _, _ = _cliente_de_prueba(modo="observa")
    r = client.post(
        "/vigilante/incidentes/no-existe/resolver",
        headers={"x-api-key": "secreto-admin"},
    )
    assert r.status_code == 404
