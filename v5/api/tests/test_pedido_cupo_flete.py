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
                      tipo=TipoCliente.CREDITO, cupo_credito=200,
                      direccion="Cra 45 #12-30, Bogotá")
    ctx = _ctx(config, cliente)

    resultado = _registrar_pedido(
        EntradaRegistrarPedido(items=[ItemPedido(default_code="BAL-NV-01", qty=1)]), ctx
    )

    assert isinstance(resultado, str)  # rechazo, no la tupla de éxito
    assert "Cartera" in resultado
    assert ctx.backend.listar_pedidos() == []  # no se registró nada


def test_credito_dentro_del_cupo_si_registra(config):
    cliente = Cliente(telefono="3009990002", chat_id="1", canal="telegram",
                      tipo=TipoCliente.CREDITO, cupo_credito=5_000_000,
                      direccion="Cra 45 #12-30, Bogotá")
    ctx = _ctx(config, cliente)

    resultado = confirmar_pedido(
        EntradaRegistrarPedido(items=[ItemPedido(default_code="BAL-NV-01", qty=1)]), ctx
    )

    assert isinstance(resultado, tuple)  # (texto, mensajes) => éxito
    assert len(ctx.backend.listar_pedidos()) == 1


def test_flete_se_suma_al_total(config):
    cliente = Cliente(telefono="3009990003", chat_id="1", canal="telegram",
                      tipo=TipoCliente.CONTADO,
                      direccion="Cra 45 #12-30, Bogotá")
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


def test_el_cupo_cuenta_lo_ya_comprometido_en_otros_pedidos(config):
    """Bug real: la validación comparaba el total de ESTE pedido contra el
    cupo COMPLETO, sin restar lo que el cliente ya tenía pendiente de pago.
    Con cupo de $1.000, un pedido de $700 pasaba; otro pedido de $700 después
    —individualmente también por debajo del cupo— también pasaba, dejando al
    cliente con $1.400 comprometidos contra un cupo de $1.000.

    BAL-NV-01 (320) y BAL-NV-02 (280) son productos distintos a propósito:
    con la MISMA referencia y cantidad, el candado de duplicados de
    `_pedido_duplicado` bloquea el segundo intento antes de llegar siquiera a
    la validación de cupo, y no probaría lo que se quiere probar acá."""
    backend = BackendMemoria()
    cliente = Cliente(telefono="3009990099", chat_id="1", canal="telegram",
                      tipo=TipoCliente.CREDITO, cupo_credito=350,
                      direccion="Cra 45 #12-30, Bogotá")
    ctx = Contexto(config=config, backend=backend, cliente=cliente)

    primero = confirmar_pedido(
        EntradaRegistrarPedido(items=[ItemPedido(default_code="BAL-NV-01", qty=1)]), ctx
    )
    texto_primero = primero[0] if isinstance(primero, tuple) else primero
    assert "PED-" in texto_primero, "el primer pedido, solo, sí cabe en el cupo"

    segundo = _registrar_pedido(
        EntradaRegistrarPedido(items=[ItemPedido(default_code="BAL-NV-02", qty=1)]), ctx
    )
    assert isinstance(segundo, str), "el segundo se rechaza, no se registra"
    assert "Cartera" in segundo
    assert "comprometidos" in segundo

    vivos = {"PENDIENTE_PAGO", "PAGO_EN_REVISION", "PAGADO", "FACTURADO"}
    total_comprometido = sum(
        p.total for p in backend.listar_pedidos("3009990099") if p.estado.value in vivos
    )
    assert total_comprometido <= cliente.cupo_credito, (
        f"quedaron ${total_comprometido:,.0f} comprometidos contra un cupo de "
        f"${cliente.cupo_credito:,.0f}"
    )
