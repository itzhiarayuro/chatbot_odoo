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


def _texto_al_cliente(resultado, ctx=None) -> str:
    """Lo que de verdad le llega al cliente.

    El resumen con el total y la pregunta de confirmación NO se devuelve como
    texto para que el modelo lo repita —un modelo pequeño lo dejaba caer y
    contestaba solo "Sí."—: se fija en `ctx.respuesta_obligatoria`, y main.py
    lo usa TAL CUAL como respuesta del turno (ver `_texto_final`). Antes salía
    como mensaje aparte, pero entonces el texto del modelo salía ADEMÁS del
    resumen y lo contradecía (ver herramientas/pedidos.py)."""
    if ctx is not None and ctx.respuesta_obligatoria:
        return ctx.respuesta_obligatoria
    if isinstance(resultado, tuple):
        _, mensajes = resultado
        return "\n".join(m.texto for m in mensajes)
    return resultado


def test_primera_llamada_solo_muestra_resumen_no_registra(config):
    ctx = _ctx(config)
    entrada = EntradaRegistrarPedido(items=[ItemPedido(default_code="BAL-NV-01", qty=2)])

    resultado = _registrar_pedido(entrada, ctx)

    al_cliente = _texto_al_cliente(resultado, ctx)
    assert "2" in al_cliente  # la cantidad pedida sí aparece en el resumen
    assert "se lo dejo listo" in al_cliente.lower()
    assert ctx.backend.listar_pedidos() == []
    assert ctx.cliente.pedido_por_confirmar_hash != ""


def test_resumen_no_depende_del_modelo_y_es_la_respuesta_del_turno(config):
    """Reportado dos veces en vivo: el cliente daba la dirección y el bot
    contestaba solo "Sí.", sin mostrar nunca el total. El resumen tiene que
    salir sí o sí.

    Y reportado una tercera vez: salía el resumen y, pegado, el texto del
    modelo ("quedamos a la espera de su confirmación de pago"), que le decía
    al cliente que el pedido ya estaba hecho cuando aún no existía. Por eso el
    resumen no es un mensaje ADEMÁS de la respuesta: ES la respuesta."""
    ctx = _ctx(config)
    entrada = EntradaRegistrarPedido(items=[ItemPedido(default_code="BAL-NV-01", qty=2)])

    texto_para_el_modelo, mensajes = _registrar_pedido(entrada, ctx)

    # No sale como mensaje aparte: iría ADEMÁS del texto del modelo.
    assert mensajes == []
    assert "se lo dejo listo" in ctx.respuesta_obligatoria.lower()
    # El total va al cliente, no en la instrucción al modelo.
    assert "total" in ctx.respuesta_obligatoria.lower()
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

    assert "se lo dejo listo" in _texto_al_cliente(resultado, ctx).lower()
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

    assert "se lo dejo listo" in _texto_al_cliente(resultado, ctx).lower()
    assert ctx.backend.listar_pedidos() == []

    # Ahora sí confirma el nuevo resumen (5 unidades).
    _, mensajes = _registrar_pedido(entrada_2, ctx)
    assert any(m.tipo == "documento" for m in mensajes)
    pedido = ctx.backend.listar_pedidos()[0]
    assert pedido.lineas[0].qty == 5
