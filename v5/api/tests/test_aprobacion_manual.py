"""`/pagos/aprobar` no puede facturar y despachar sin que el banco haya cobrado.

Bug de seguridad real: `/pagos/comprobante` sí frenaba en modo wompi, pero
`/pagos/aprobar` no. Como usa el `API_TOKEN` general —el mismo que tienen n8n
y el webhook de Odoo— cualquiera con ese token pasaba un pedido a FACTURADO y
disparaba el despacho sin un peso cobrado. Verificado con un pedido de $500.000.
"""

import pytest
from fastapi.testclient import TestClient

from .. import main as main_module
from ..backends import fijar_backend
from ..backends.memoria import BackendMemoria
from ..config import Config
from ..main import app
from ..modelos import EstadoPedido, LineaPedido, Pedido


@pytest.fixture
def entorno():
    previo_cfg = getattr(main_module, "_config", None)
    backend = BackendMemoria()
    fijar_backend(backend)
    pedido = Pedido(
        pedido_id="PED-000888", telefono="573001112233", canal="telegram",
        destino="573001112233", estado=EstadoPedido.PENDIENTE_PAGO,
        lineas=[LineaPedido(default_code="A", name="Repuesto", qty=1,
                            precio_unitario=500_000.0)],
    )
    backend.guardar_pedido(pedido)
    yield backend, pedido
    if previo_cfg is not None:
        main_module._config = previo_cfg


def _config(pago: str, manual: bool) -> None:
    """Se llama DENTRO del `with TestClient(...)`: el lifespan de la app
    reconstruye `main._config` al arrancar y pisaría cualquier ajuste previo."""
    cfg = Config()
    cfg.pago = pago
    cfg.permitir_aprobacion_manual = manual
    cfg.api_token = ""
    cfg.modo_simulado = True
    main_module._config = cfg


def test_en_modo_wompi_no_se_puede_aprobar_a_mano(entorno):
    backend, pedido = entorno
    with TestClient(app) as cliente:
        _config("wompi", manual=False)
        fijar_backend(backend)
        r = cliente.post("/pagos/aprobar", json={"pedido_id": pedido.pedido_id})

    assert r.json()["ok"] is False
    assert backend.obtener_pedido("PED-000888").estado == EstadoPedido.PENDIENTE_PAGO


def test_con_el_escape_habilitado_el_vendedor_sí_puede(entorno):
    """El comercio a veces necesita aprobar a mano (pago en mostrador). Se
    permite solo si se habilita explícitamente."""
    backend, pedido = entorno
    with TestClient(app) as cliente:
        _config("wompi", manual=True)
        fijar_backend(backend)
        r = cliente.post("/pagos/aprobar", json={"pedido_id": pedido.pedido_id})

    assert r.json()["ok"] is True
    assert backend.obtener_pedido("PED-000888").estado == EstadoPedido.FACTURADO


def test_sin_wompi_el_panel_funciona_como_siempre(entorno):
    backend, pedido = entorno
    with TestClient(app) as cliente:
        _config("comprobante", manual=False)
        fijar_backend(backend)
        r = cliente.post("/pagos/aprobar", json={"pedido_id": pedido.pedido_id})

    assert r.json()["ok"] is True
    assert backend.obtener_pedido("PED-000888").estado == EstadoPedido.FACTURADO
