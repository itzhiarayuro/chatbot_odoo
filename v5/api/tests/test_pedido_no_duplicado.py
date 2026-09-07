"""Un mismo pedido no puede quedar registrado dos veces.

Caso real reportado: en una conversación con fallos transitorios de la IA
("se me trabó acá un momento") y confirmaciones repetidas ("Sí" varias
veces, incluida una respondiendo "¿le envío la factura?"), cada "Sí" volvió
a llamar registrar_pedido para las MISMAS referencias y cantidades — el
cliente terminó con 4 pedidos idénticos, todos PENDIENTE_PAGO, reservando
4 veces el stock real de una sola compra.
"""

from ..backends.memoria import BackendMemoria
from ..herramientas.pedidos import EntradaRegistrarPedido, ItemPedido, _registrar_pedido
from ..herramientas.registro import Contexto
from ..modelos import Cliente
from .conftest import confirmar_pedido


def _ctx(config, cliente):
    return Contexto(config=config, backend=BackendMemoria(), cliente=cliente)


def test_confirmar_dos_veces_no_crea_dos_pedidos(config):
    cliente = Cliente(telefono="3009991111", chat_id="1", canal="telegram",
                     direccion="Cra 45 #12-30, Bogotá")
    ctx = _ctx(config, cliente)
    entrada = EntradaRegistrarPedido(items=[ItemPedido(default_code="BAL-NV-01", qty=2)])

    r1 = confirmar_pedido(entrada, ctx)
    assert isinstance(r1, tuple)  # se registró de verdad
    assert len(ctx.backend.listar_pedidos()) == 1

    # El cliente (o la IA, tras un fallo transitorio) vuelve a confirmar lo
    # mismo. NO debe crear un segundo pedido ni reservar el stock otra vez.
    r2 = _registrar_pedido(entrada, ctx)
    assert isinstance(r2, str)  # aviso de duplicado, no un registro nuevo
    assert "Ya existe el pedido" in r2
    assert len(ctx.backend.listar_pedidos()) == 1


def test_cuatro_confirmaciones_seguidas_dejan_un_solo_pedido(config):
    """Reproduce el caso real: 4 "Sí" para lo mismo, un solo pedido al final."""
    cliente = Cliente(telefono="3009992222", chat_id="2", canal="telegram",
                     direccion="Cra 45 #12-30, Bogotá")
    ctx = _ctx(config, cliente)
    entrada = EntradaRegistrarPedido(items=[
        ItemPedido(default_code="BAL-NV-01", qty=2),
    ])

    # Las 4 confirmaciones ya vienen con un "sí" (reproduce el caso real: el
    # cliente ya había confirmado antes del fallo transitorio de la IA). La
    # primera llamada deja el resumen listo; la segunda lo registra; la
    # tercera y cuarta las intercepta el candado de duplicado.
    ctx.ultima_entrada_afirmativa = True
    for _ in range(4):
        _registrar_pedido(entrada, ctx)

    pedidos = ctx.backend.listar_pedidos()
    assert len(pedidos) == 1
    # El stock reservado es el de UN pedido, no cuatro.
    assert pedidos[0].lineas[0].qty == 2


def test_pedido_con_lineas_distintas_si_se_registra_aparte(config):
    # Un pedido genuinamente distinto (otras referencias/cantidades) del
    # mismo cliente no debe bloquearse — el candado es por contenido, no por
    # cliente.
    cliente = Cliente(telefono="3009993333", chat_id="3", canal="telegram",
                     direccion="Cra 45 #12-30, Bogotá")
    ctx = _ctx(config, cliente)

    confirmar_pedido(
        EntradaRegistrarPedido(items=[ItemPedido(default_code="BAL-NV-01", qty=1)]), ctx
    )
    r2 = confirmar_pedido(
        EntradaRegistrarPedido(items=[ItemPedido(default_code="BAL-NV-01", qty=3)]), ctx
    )
    assert isinstance(r2, tuple)  # cantidad distinta => no es duplicado, sí se registra
    assert len(ctx.backend.listar_pedidos()) == 2
