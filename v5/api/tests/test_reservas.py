"""Fase 7: reserva con vencimiento. Carrito transparente, la reserva se
aparta al CONFIRMAR el pedido y se libera sola si no se paga a tiempo."""

from datetime import timedelta

from ..backends.memoria import BackendMemoria
from ..ciclo import tick_reservas
from ..herramientas.catalogo import productos_disponibles
from ..herramientas.pedidos import EntradaRegistrarPedido, ItemPedido, _registrar_pedido
from ..herramientas.registro import Contexto
from ..modelos import Cliente, EstadoPedido, LineaPedido, Pedido, Producto, ahora
from .conftest import confirmar_pedido


def _backend_con_producto(stock=10):
    return BackendMemoria(
        productos=[Producto(default_code="X1", name="Balata Versa",
                            list_price=100_000, stock_real=stock)]
    )


def test_registrar_pedido_fija_reserva_segun_config(config):
    backend = _backend_con_producto()
    cliente = Cliente(telefono="3000000123", chat_id="1", canal="telegram",
                      direccion="Cra 45 #12-30, Bogotá")
    ctx = Contexto(config=config, backend=backend, cliente=cliente)

    confirmar_pedido(
        EntradaRegistrarPedido(items=[ItemPedido(default_code="X1", qty=1)]), ctx
    )
    pedido = backend.listar_pedidos()[0]
    assert pedido.reserva_expira_en is not None
    delta_horas = (pedido.reserva_expira_en - pedido.creado_en).total_seconds() / 3600
    assert abs(delta_horas - config.reserva_ttl_horas) < 0.01


def test_tick_reservas_expira_pedido_vencido(config):
    backend = _backend_con_producto()
    pedido = Pedido(
        pedido_id="PED-000099", telefono="300", canal="telegram", destino="1",
        lineas=[LineaPedido(default_code="X1", name="Balata Versa", qty=3, precio_unitario=100_000)],
        estado=EstadoPedido.PENDIENTE_PAGO,
        creado_en=ahora() - timedelta(hours=48),
        reserva_expira_en=ahora() - timedelta(hours=24),
    )
    backend.guardar_pedido(pedido)

    mensajes = tick_reservas(config, backend)
    assert len(mensajes) == 1
    assert backend.obtener_pedido("PED-000099").estado == EstadoPedido.EXPIRADO


def test_tick_reservas_libera_stock(config):
    backend = _backend_con_producto(stock=5)
    pedido = Pedido(
        pedido_id="PED-000100", telefono="300", canal="telegram", destino="1",
        lineas=[LineaPedido(default_code="X1", name="Balata Versa", qty=5, precio_unitario=100_000)],
        estado=EstadoPedido.PENDIENTE_PAGO,
        creado_en=ahora() - timedelta(hours=48),
        reserva_expira_en=ahora() - timedelta(hours=24),
    )
    backend.guardar_pedido(pedido)

    antes = next(p for p in productos_disponibles(backend) if p.default_code == "X1")
    assert antes.disponible == 0  # las 5 unidades están comprometidas

    tick_reservas(config, backend)

    despues = next(p for p in productos_disponibles(backend) if p.default_code == "X1")
    assert despues.disponible == 5  # el tick liberó la reserva


def test_tick_reservas_no_toca_pedidos_vigentes(config):
    backend = _backend_con_producto()
    pedido = Pedido(
        pedido_id="PED-000101", telefono="300", canal="telegram", destino="1",
        lineas=[LineaPedido(default_code="X1", name="Balata Versa", qty=1, precio_unitario=100_000)],
        estado=EstadoPedido.PENDIENTE_PAGO,
        creado_en=ahora(),
        reserva_expira_en=ahora() + timedelta(hours=24),
    )
    backend.guardar_pedido(pedido)

    mensajes = tick_reservas(config, backend)
    assert mensajes == []
    assert backend.obtener_pedido("PED-000101").estado == EstadoPedido.PENDIENTE_PAGO


def test_tick_reservas_es_idempotente(config):
    backend = _backend_con_producto()
    pedido = Pedido(
        pedido_id="PED-000102", telefono="300", canal="telegram", destino="1",
        lineas=[LineaPedido(default_code="X1", name="Balata Versa", qty=1, precio_unitario=100_000)],
        estado=EstadoPedido.PENDIENTE_PAGO,
        creado_en=ahora() - timedelta(hours=48),
        reserva_expira_en=ahora() - timedelta(hours=24),
    )
    backend.guardar_pedido(pedido)

    primero = tick_reservas(config, backend)
    segundo = tick_reservas(config, backend)
    assert len(primero) == 1
    assert len(segundo) == 0  # ya estaba EXPIRADO, no se repite el aviso
