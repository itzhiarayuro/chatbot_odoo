"""Pedido v5: precio especial por cliente, cupo de crédito, bodega y flete."""

from ..backends.memoria import BackendMemoria
from ..herramientas.pedidos import EntradaRegistrarPedido, ItemPedido, _registrar_pedido
from ..herramientas.registro import Contexto
from ..modelos import Cliente, TipoCliente
from .conftest import confirmar_pedido


def _ctx(config, cliente):
    return Contexto(config=config, backend=BackendMemoria(), cliente=cliente)


def test_credito_supera_cupo_no_registra_y_menciona_cartera(config):
    # BAL-NV-01 lista 320; con flete el total supera un cupo de 200.
    cliente = Cliente(telefono="3009990001", chat_id="1", canal="telegram",
                      tipo=TipoCliente.CREDITO, cupo_credito=200)
    ctx = _ctx(config, cliente)

    resultado = _registrar_pedido(
        EntradaRegistrarPedido(items=[ItemPedido(default_code="BAL-NV-01", qty=1)]), ctx
    )

    assert isinstance(resultado, str)  # rechazo, no la tupla de éxito
    assert "Cartera" in resultado
    assert ctx.backend.listar_pedidos() == []  # no se registró nada


def test_credito_dentro_del_cupo_si_registra(config):
    cliente = Cliente(telefono="3009990002", chat_id="1", canal="telegram",
                      tipo=TipoCliente.CREDITO, cupo_credito=5_000_000)
    ctx = _ctx(config, cliente)

    resultado = confirmar_pedido(
        EntradaRegistrarPedido(items=[ItemPedido(default_code="BAL-NV-01", qty=1)]), ctx
    )

    assert isinstance(resultado, tuple)  # (texto, mensajes) => éxito
    assert len(ctx.backend.listar_pedidos()) == 1


def test_flete_se_suma_al_total(config):
    cliente = Cliente(telefono="3009990003", chat_id="1", canal="telegram",
                      tipo=TipoCliente.CONTADO)
    ctx = _ctx(config, cliente)

    confirmar_pedido(
        EntradaRegistrarPedido(items=[ItemPedido(default_code="BAL-NV-01", qty=2)]), ctx
    )
    pedido = ctx.backend.listar_pedidos()[0]
    assert pedido.flete > 0
    assert pedido.total == pedido.subtotal + pedido.flete


def test_cliente_con_condiciones_precio_rebajado_y_bodega_bog(config):
    # CLI-000001 tiene ajuste -8% y bodega asignada BOG en la semilla.
    cliente = Cliente(telefono="3105551001", chat_id="1", canal="telegram",
                      id_cliente="CLI-000001", tipo=TipoCliente.CREDITO,
                      cupo_credito=5_000_000, direccion="Cra 15 #85-20, Bogotá")
    ctx = _ctx(config, cliente)

    confirmar_pedido(
        EntradaRegistrarPedido(items=[ItemPedido(default_code="BAL-NV-01", qty=1)]), ctx
    )
    pedido = ctx.backend.listar_pedidos()[0]
    # 320 con -8% = 294.4 (no el precio de lista 320).
    assert pedido.lineas[0].precio_unitario == 294.4
    assert pedido.bodega_asignada == "BOG"


def test_cliente_sin_condiciones_bodega_por_direccion(config):
    # Sin condiciones: la bodega sale de la dirección (Cali => CAL).
    cliente = Cliente(telefono="3009990005", chat_id="1", canal="telegram",
                      tipo=TipoCliente.CONTADO, direccion="Av 6N #23-40, Cali, Valle")
    ctx = _ctx(config, cliente)

    confirmar_pedido(
        EntradaRegistrarPedido(items=[ItemPedido(default_code="BAL-NV-01", qty=1)]), ctx
    )
    pedido = ctx.backend.listar_pedidos()[0]
    assert pedido.bodega_asignada == "CAL"
    # Sin condiciones paga precio de lista.
    assert pedido.lineas[0].precio_unitario == 320
