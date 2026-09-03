"""/analitica/*: lectura para el panel comercial.

Mismo patrón de auth que /admin/config (test_panel_config.py): token propio
(CONFIG_ADMIN_TOKEN), cerrado por defecto, sin bypass en modo simulado.
"""

from fastapi.testclient import TestClient

from .. import main as main_module
from ..backends import fijar_backend
from ..backends.memoria import BackendMemoria
from ..config import Config
from ..eventos import fijar_registro_eventos
from ..eventos.almacenes.memoria import AlmacenMemoria
from ..eventos.modelos import Atribucion, Evento, TipoAtribucion, TipoEvento
from ..eventos.registro import RegistroEventos
from ..modelos import Cliente, EstadoPedido, LineaPedido, Pedido


def _cliente_de_prueba(config_admin_token: str = "secreto-admin"):
    backend = BackendMemoria()
    fijar_backend(backend)
    registro = RegistroEventos(AlmacenMemoria())
    fijar_registro_eventos(registro)
    cfg = Config()
    cfg.config_admin_token = config_admin_token
    main_module._config = cfg
    return TestClient(main_module.app), backend, registro


def _cabecera(token: str = "secreto-admin") -> dict:
    return {"x-api-key": token}


def test_embudo_sin_token_rechaza():
    client, _, _ = _cliente_de_prueba()
    assert client.get("/analitica/embudo").status_code == 401


def test_embudo_con_token_cuenta_conversaciones_y_pedidos():
    client, _, registro = _cliente_de_prueba()
    almacen = registro.almacen
    almacen.registrar(Evento(tipo=TipoEvento.CONVERSACION_INICIADA, conversacion_id="c1"))
    almacen.registrar(Evento(tipo=TipoEvento.CONVERSACION_INICIADA, conversacion_id="c2"))
    almacen.registrar(Evento(tipo=TipoEvento.PEDIDO_CREADO, conversacion_id="c1", pedido_id="P1"))
    almacen.registrar(Evento(tipo=TipoEvento.PAGO_CONFIRMADO, pedido_id="P1"))
    almacen.registrar(Evento(tipo=TipoEvento.VENTA_CONFIRMADA, pedido_id="P1"))

    r = client.get("/analitica/embudo", headers=_cabecera())
    assert r.status_code == 200
    cuerpo = r.json()
    assert cuerpo["conversaciones"] == 2
    assert cuerpo["pedidos"] == 1
    assert cuerpo["pagos_confirmados"] == 1
    assert cuerpo["ventas"] == 1
    assert cuerpo["despachos"] == 0


def test_serie_diaria_rellena_dias_sin_actividad():
    from datetime import datetime

    client, _, registro = _cliente_de_prueba()
    almacen = registro.almacen
    almacen.registrar(Evento(
        tipo=TipoEvento.CONVERSACION_INICIADA, conversacion_id="c1",
        ocurrido_en=datetime(2026, 9, 1, 10, 0),
    ))
    almacen.registrar(Evento(
        tipo=TipoEvento.PEDIDO_CREADO, conversacion_id="c1", pedido_id="P1",
        ocurrido_en=datetime(2026, 9, 3, 12, 0),
    ))
    almacen.guardar_atribucion(Atribucion(
        pedido_id="P1", tipo=TipoAtribucion.VENTA_DIRECTA_IA, monto=90_000,
        creada_en=datetime(2026, 9, 3, 12, 5),
    ))

    r = client.get("/analitica/serie-diaria", headers=_cabecera())
    assert r.status_code == 200
    serie = r.json()
    assert [d["fecha"] for d in serie] == ["2026-09-01", "2026-09-02", "2026-09-03"]
    assert serie[0]["conversaciones"] == 1 and serie[0]["ventas_monto"] == 0.0
    assert serie[1] == {
        "fecha": "2026-09-02", "ventas_monto": 0.0, "pedidos": 0, "conversaciones": 0,
    }
    assert serie[2]["pedidos"] == 1 and serie[2]["ventas_monto"] == 90_000


def test_serie_diaria_sin_token_rechaza():
    client, _, _ = _cliente_de_prueba()
    assert client.get("/analitica/serie-diaria").status_code == 401


def test_atribucion_agrega_por_tipo():
    client, _, registro = _cliente_de_prueba()
    registro.almacen.guardar_atribucion(
        Atribucion(pedido_id="P1", tipo=TipoAtribucion.VENTA_DIRECTA_IA, monto=100_000)
    )
    registro.almacen.guardar_atribucion(
        Atribucion(pedido_id="P1", tipo=TipoAtribucion.CROSS_SELL_IA, monto=50_000)
    )

    r = client.get("/analitica/atribucion", headers=_cabecera())
    assert r.status_code == 200
    cuerpo = r.json()
    assert cuerpo["total"] == 150_000
    assert cuerpo["por_tipo"]["VENTA_DIRECTA_IA"] == 100_000
    assert cuerpo["por_tipo"]["CROSS_SELL_IA"] == 50_000


def test_cross_sell_mide_conversion_por_conversacion():
    client, _, registro = _cliente_de_prueba()
    almacen = registro.almacen
    almacen.registrar(Evento(
        tipo=TipoEvento.CROSS_SELL_OFRECIDO, conversacion_id="c1",
        metadata={"ofrecidos": [{"referencia": "DISCO-1", "motivo": "afinidad"}]},
    ))
    almacen.registrar(Evento(
        tipo=TipoEvento.CARRITO_ACTUALIZADO, conversacion_id="c1",
        metadata={"accion": "agregar", "referencia": "DISCO-1"},
    ))
    # Otra conversación: se le ofreció pero NO lo aceptó.
    almacen.registrar(Evento(
        tipo=TipoEvento.CROSS_SELL_OFRECIDO, conversacion_id="c2",
        metadata={"ofrecidos": [{"referencia": "DISCO-1", "motivo": "afinidad"}]},
    ))

    r = client.get("/analitica/cross-sell", headers=_cabecera())
    assert r.status_code == 200
    cuerpo = r.json()
    assert cuerpo["ofrecidas"] == 2
    assert cuerpo["aceptadas"] == 1
    assert cuerpo["conversion"] == 0.5


def test_conversacion_detalle_reconstruye_pedido_y_atribucion():
    client, _, registro = _cliente_de_prueba()
    almacen = registro.almacen
    almacen.registrar(Evento(
        tipo=TipoEvento.PEDIDO_CREADO, conversacion_id="conv-x", pedido_id="PED-X",
        telefono="300", canal="telegram", cliente_id="CLI-X",
    ))
    almacen.registrar(Evento(tipo=TipoEvento.VENTA_CONFIRMADA, pedido_id="PED-X"))
    almacen.guardar_atribucion(
        Atribucion(pedido_id="PED-X", conversacion_id="conv-x",
                   tipo=TipoAtribucion.VENTA_DIRECTA_IA, monto=100_000)
    )

    r = client.get("/analitica/conversaciones/conv-x", headers=_cabecera())
    assert r.status_code == 200
    cuerpo = r.json()
    assert cuerpo["telefono"] == "300"
    assert cuerpo["pedidos"] == ["PED-X"]
    tipos = [e["tipo"] for e in cuerpo["eventos"]]
    assert "PEDIDO_CREADO" in tipos and "VENTA_CONFIRMADA" in tipos
    assert cuerpo["atribuciones"][0]["monto"] == 100_000


def test_conversacion_detalle_inexistente_404():
    client, _, _ = _cliente_de_prueba()
    r = client.get("/analitica/conversaciones/no-existe", headers=_cabecera())
    assert r.status_code == 404


def test_cliente_detalle_historial_y_productos_habituales():
    client, backend, _ = _cliente_de_prueba()
    backend.guardar_cliente(Cliente(telefono="300", canal="telegram",
                                    id_cliente="CLI-1", nombre="Repuestos El Sol"))
    backend.guardar_pedido(Pedido(
        pedido_id="PED-1", telefono="300", estado=EstadoPedido.FACTURADO,
        lineas=[LineaPedido(default_code="A", name="A", qty=2, precio_unitario=1000)],
    ))
    backend.guardar_pedido(Pedido(
        pedido_id="PED-2", telefono="300", estado=EstadoPedido.FACTURADO,
        lineas=[LineaPedido(default_code="A", name="A", qty=1, precio_unitario=1000)],
    ))

    r = client.get("/analitica/clientes/CLI-1", headers=_cabecera())
    assert r.status_code == 200
    cuerpo = r.json()
    assert cuerpo["nombre"] == "Repuestos El Sol"
    assert cuerpo["total_pedidos"] == 2
    assert cuerpo["productos_habituales"][0] == {"referencia": "A", "veces": 3}


def test_cliente_detalle_inexistente_404():
    client, _, _ = _cliente_de_prueba()
    r = client.get("/analitica/clientes/NO-EXISTE", headers=_cabecera())
    assert r.status_code == 404
