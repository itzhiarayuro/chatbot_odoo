"""Candado de confirmación antes de registrar_pedido.

Fallos reportados en pruebas adversariales: el bot registraba el pedido sin
que el cliente confirmara explícitamente (una pregunta como "¿cuánto es?" se
trataba como un "sí"), sin mostrarle antes cantidades y total, y con la
cantidad pedida perdida. registrar_pedido ahora es un protocolo de dos pasos:
la primera llamada solo muestra el resumen, y hace falta un "sí" determinista
sobre ESE resumen exacto para que la segunda llamada registre de verdad.
"""

from ..backends.memoria import BackendMemoria
from ..herramientas.pedidos import EntradaRegistrarPedido, ItemPedido, _registrar_pedido
from ..herramientas.registro import Contexto
from ..modelos import Cliente


def _ctx(config, cliente=None):
    cliente = cliente or Cliente(telefono="3008880001", chat_id="1", canal="telegram",
                                 direccion="Cra 45 #12-30, Bogotá")
    return Contexto(config=config, backend=BackendMemoria(), cliente=cliente)


def _texto_al_cliente(resultado) -> str:
    """Lo que de verdad le llega al cliente.

    El resumen con el total y la pregunta de confirmación NO se devuelve como
    texto para que el modelo lo repita: sale como mensaje saliente propio,
    porque un modelo pequeño lo dejaba caer y contestaba solo "Sí." (ver el
    porqué en herramientas/pedidos.py)."""
    if isinstance(resultado, tuple):
        _, mensajes = resultado
        return "\n".join(m.texto for m in mensajes)
    return resultado


def test_primera_llamada_solo_muestra_resumen_no_registra(config):
    ctx = _ctx(config)
    entrada = EntradaRegistrarPedido(items=[ItemPedido(default_code="BAL-NV-01", qty=2)])

    resultado = _registrar_pedido(entrada, ctx)

    al_cliente = _texto_al_cliente(resultado)
    assert "2" in al_cliente  # la cantidad pedida sí aparece en el resumen
    assert "se lo dejo listo" in al_cliente.lower()
    assert ctx.backend.listar_pedidos() == []
    assert ctx.cliente.pedido_por_confirmar_hash != ""


def test_resumen_sale_como_mensaje_propio_no_depende_del_modelo(config):
    """Reportado dos veces en vivo: el cliente daba la dirección y el bot
    contestaba solo "Sí.", sin mostrar nunca el total. El resumen tiene que
    salir por su cuenta, y el texto que recibe el modelo debe decirle que NO
    lo repita."""
    ctx = _ctx(config)
    entrada = EntradaRegistrarPedido(items=[ItemPedido(default_code="BAL-NV-01", qty=2)])

    texto_para_el_modelo, mensajes = _registrar_pedido(entrada, ctx)

    assert len(mensajes) == 1
    assert mensajes[0].tipo == "texto"
    assert mensajes[0].destino == ctx.destino
    assert "se lo dejo listo" in mensajes[0].texto.lower()
    # El total va en el mensaje al cliente, no en la instrucción al modelo.
    assert "total" in mensajes[0].texto.lower()
    assert "no repitas" in texto_para_el_modelo.lower()


def test_segunda_llamada_con_si_y_mismo_resumen_registra(config):
    ctx = _ctx(config)
    entrada = EntradaRegistrarPedido(items=[ItemPedido(default_code="BAL-NV-01", qty=2)])

    _registrar_pedido(entrada, ctx)  # muestra el resumen
    ctx.ultima_entrada_afirmativa = True
    _, mensajes = _registrar_pedido(entrada, ctx)

    # El comprobante en PDF solo sale de un registro real.
    assert any(m.tipo == "documento" for m in mensajes)
    assert len(ctx.backend.listar_pedidos()) == 1
    assert ctx.cliente.pedido_por_confirmar_hash == ""  # snapshot limpiado


def test_pregunta_no_confirma_no_registra(config):
    # "¿Cuánto es?" no es un "sí": interpretar_si_no lo deja en None, así que
    # main.py fija ultima_entrada_afirmativa=False para ese turno.
    ctx = _ctx(config)
    entrada = EntradaRegistrarPedido(items=[ItemPedido(default_code="BAL-NV-01", qty=2)])

    _registrar_pedido(entrada, ctx)  # muestra el resumen
    ctx.ultima_entrada_afirmativa = False  # "¿cuánto es?"
    resultado = _registrar_pedido(entrada, ctx)

    assert "se lo dejo listo" in _texto_al_cliente(resultado).lower()
    assert ctx.backend.listar_pedidos() == []


def test_cambiar_cantidad_entre_turnos_invalida_snapshot_y_repide_confirmacion(config):
    ctx = _ctx(config)
    entrada_1 = EntradaRegistrarPedido(items=[ItemPedido(default_code="BAL-NV-01", qty=2)])
    entrada_2 = EntradaRegistrarPedido(items=[ItemPedido(default_code="BAL-NV-01", qty=5)])

    _registrar_pedido(entrada_1, ctx)  # resumen con 2 unidades
    ctx.ultima_entrada_afirmativa = True
    # El cliente cambió de cantidad antes de decir "sí" — el hash ya no
    # coincide con lo que se le mostró, así que debe volver a pedir
    # confirmación en vez de registrar 5 unidades con un "sí" que era para 2.
    resultado = _registrar_pedido(entrada_2, ctx)

    assert "se lo dejo listo" in _texto_al_cliente(resultado).lower()
    assert ctx.backend.listar_pedidos() == []

    # Ahora sí confirma el nuevo resumen (5 unidades).
    _, mensajes = _registrar_pedido(entrada_2, ctx)
    assert any(m.tipo == "documento" for m in mensajes)
    pedido = ctx.backend.listar_pedidos()[0]
    assert pedido.lineas[0].qty == 5
