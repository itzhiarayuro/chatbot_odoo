"""Ley 1581: nada de datos personales antes de que el cliente autorice.

El gate de consentimiento frenaba bien la VENTA, pero `CONVERSACION_INICIADA`
y `MENSAJE_RECIBIDO` se emitían ANTES de él, con el teléfono y 500 caracteres
del mensaje. Ese dato quedaba en el registro de eventos —y salía por
/analitica/conversaciones con transcripción completa— incluso para quien
RECHAZABA explícitamente el tratamiento de datos.
"""

import pytest
from fastapi.testclient import TestClient

from .. import main as main_module
from ..backends import fijar_backend
from ..backends.memoria import BackendMemoria
from ..config import Config
from ..eventos import RegistroEventos, fijar_registro_eventos
from ..eventos.almacenes.memoria import AlmacenMemoria
from ..eventos.modelos import TipoEvento
from ..main import app

TELEFONO = "573001112233"
SECRETO = "necesito una bomba de gasolina para mi Kia Rio 2015"


@pytest.fixture
def almacen():
    previo = getattr(main_module, "_config", None)
    alm = AlmacenMemoria()
    fijar_registro_eventos(RegistroEventos(alm))
    yield alm
    fijar_registro_eventos(None)
    if previo is not None:
        main_module._config = previo


def _hablar(texto: str) -> None:
    with TestClient(app) as cliente:
        cfg = Config()
        cfg.modo_simulado = True
        cfg.api_token = ""
        main_module._config = cfg
        fijar_backend(BackendMemoria())
        cliente.post("/chat", json={
            "telefono": TELEFONO, "canal": "telegram",
            "chat_id": TELEFONO, "texto": texto,
        })


def test_sin_consentimiento_no_se_guarda_el_telefono_ni_el_texto(almacen):
    _hablar(SECRETO)

    eventos = almacen.consultar()
    assert eventos, "la conversación sí se cuenta, solo que sin datos personales"
    for e in eventos:
        assert e.telefono == "", f"{e.tipo} guardó el teléfono sin autorización"
        assert SECRETO not in str(e.metadata), f"{e.tipo} guardó el mensaje"


def test_la_conversacion_se_sigue_contando_para_el_embudo(almacen):
    """Redactar no puede costar la métrica de cuánta gente se cae en el
    consentimiento."""
    _hablar("hola")
    tipos = [e.tipo for e in almacen.consultar()]
    assert TipoEvento.CONVERSACION_INICIADA in tipos
    assert TipoEvento.MENSAJE_RECIBIDO in tipos
