"""Fase 6: 2FA por correo antes de liberar el despacho."""

import pytest

from ..backends.memoria import BackendMemoria
from ..ciclo import procesar_pago
from ..herramientas.pedidos import EntradaRegistrarPedido, ItemPedido
from ..herramientas.registro import Contexto
from ..herramientas.seguridad import EntradaReenviarOTP, EntradaVerificarOTP, _reenviar, _verificar
from ..modelos import Cliente, EstadoPedido, Producto, ahora
from .conftest import confirmar_pedido


def _backend_con_producto():
    return BackendMemoria(
        productos=[Producto(default_code="X1", name="Balata Versa",
                            list_price=100_000, stock_real=10)]
    )


def _ctx_con_carrito(backend, config, correo=""):
    cliente = Cliente(telefono="3000000123", chat_id="1", canal="telegram", correo=correo)
    return Contexto(config=config, backend=backend, cliente=cliente)


def test_registrar_pedido_genera_otp_si_hay_correo(config):
    backend = _backend_con_producto()
    ctx = _ctx_con_carrito(backend, config, correo="cliente@gmail.com")

    confirmar_pedido(
        EntradaRegistrarPedido(items=[ItemPedido(default_code="X1", qty=1)]),
        ctx,
    )
    pedido = backend.listar_pedidos()[0]
    assert len(pedido.dosfa_codigo) == 6
    assert pedido.dosfa_expira_en is not None
    assert pedido.requiere_2fa is True


def test_registrar_pedido_sin_correo_no_exige_2fa(config):
    backend = _backend_con_producto()
    ctx = _ctx_con_carrito(backend, config, correo="")

    confirmar_pedido(
        EntradaRegistrarPedido(items=[ItemPedido(default_code="X1", qty=1)]),
        ctx,
    )
    pedido = backend.listar_pedidos()[0]
    assert pedido.dosfa_codigo == ""
    assert pedido.requiere_2fa is False


@pytest.mark.asyncio
async def test_verificar_codigo_correcto(config):
    backend = _backend_con_producto()
    ctx = _ctx_con_carrito(backend, config, correo="cliente@gmail.com")
    confirmar_pedido(
        EntradaRegistrarPedido(items=[ItemPedido(default_code="X1", qty=1)]), ctx
    )
    pedido = backend.listar_pedidos()[0]

    resultado = await _verificar(EntradaVerificarOTP(codigo=pedido.dosfa_codigo), ctx)
    texto = resultado[0] if isinstance(resultado, tuple) else resultado
    assert "verificado" in texto.lower()
    assert backend.obtener_pedido(pedido.pedido_id).dosfa_verificado is True


@pytest.mark.asyncio
async def test_verificar_codigo_incorrecto_incrementa_intentos(config):
    backend = _backend_con_producto()
    ctx = _ctx_con_carrito(backend, config, correo="cliente@gmail.com")
    confirmar_pedido(
        EntradaRegistrarPedido(items=[ItemPedido(default_code="X1", qty=1)]), ctx
    )
    pedido = backend.listar_pedidos()[0]

    await _verificar(EntradaVerificarOTP(codigo="000000"), ctx)
    actualizado = backend.obtener_pedido(pedido.pedido_id)
    assert actualizado.dosfa_intentos == 1
    assert actualizado.dosfa_verificado is False


@pytest.mark.asyncio
async def test_procesar_pago_no_despacha_sin_2fa(config):
    backend = _backend_con_producto()
    ctx = _ctx_con_carrito(backend, config, correo="cliente@gmail.com")
    confirmar_pedido(
        EntradaRegistrarPedido(items=[ItemPedido(default_code="X1", qty=1)]), ctx
    )
    pedido = backend.listar_pedidos()[0]

    pedido_final, mensajes = await procesar_pago(config, backend, pedido, aprobado=True)
    assert pedido_final.despachado is False
    assert any("código" in m.texto.lower() for m in mensajes if m.texto)


@pytest.mark.asyncio
async def test_pago_sin_2fa_verificado_no_factura_todavia(config):
    """El código certifica la identidad ANTES de entregar la factura, no
    solo antes de despachar: sin verificarlo, el pago queda confirmado pero
    ni se genera la factura ni se despacha."""
    backend = _backend_con_producto()
    ctx = _ctx_con_carrito(backend, config, correo="cliente@gmail.com")
    confirmar_pedido(
        EntradaRegistrarPedido(items=[ItemPedido(default_code="X1", qty=1)]), ctx
    )
    pedido = backend.listar_pedidos()[0]

    pedido_pagado, _ = await procesar_pago(config, backend, pedido, aprobado=True)
    assert pedido_pagado.estado == EstadoPedido.PAGADO
    assert pedido_pagado.factura_numero == ""
    assert pedido_pagado.despachado is False


@pytest.mark.asyncio
async def test_verificar_factura_y_libera_despacho_tras_pago(config):
    """Al verificar el código DESPUÉS de pagado, se genera la factura (chat +
    intento de correo) y se libera el despacho en el mismo paso."""
    backend = _backend_con_producto()
    ctx = _ctx_con_carrito(backend, config, correo="cliente@gmail.com")
    confirmar_pedido(
        EntradaRegistrarPedido(items=[ItemPedido(default_code="X1", qty=1)]), ctx
    )
    pedido = backend.listar_pedidos()[0]
    await procesar_pago(config, backend, pedido, aprobado=True)

    resultado = await _verificar(EntradaVerificarOTP(codigo=pedido.dosfa_codigo), ctx)
    texto, mensajes = resultado
    assert "factura" in texto.lower() and "despacho" in texto.lower()
    assert any(m.tipo == "documento" for m in mensajes)

    actualizado = backend.obtener_pedido(pedido.pedido_id)
    assert actualizado.estado == EstadoPedido.FACTURADO
    assert actualizado.factura_numero != ""
    assert actualizado.despachado is True


@pytest.mark.asyncio
async def test_verificar_envia_factura_por_correo_si_cliente_tiene_correo(config, monkeypatch):
    """Al verificar el 2FA (que es cuando se genera la factura), si el
    cliente persistido tiene correo, se manda la factura por Gmail como
    canal adicional."""
    from .. import ciclo

    backend = _backend_con_producto()
    cliente = Cliente(telefono="3000000123", chat_id="1", canal="telegram",
                      correo="cliente@gmail.com")
    backend.guardar_cliente(cliente)
    ctx = _ctx_con_carrito(backend, config, correo="cliente@gmail.com")
    confirmar_pedido(
        EntradaRegistrarPedido(items=[ItemPedido(default_code="X1", qty=1)]), ctx
    )
    pedido = backend.listar_pedidos()[0]
    await procesar_pago(config, backend, pedido, aprobado=True)

    llamadas = []
    monkeypatch.setattr(
        ciclo, "enviar_factura",
        lambda cfg, correo, pid, num, total, pdf, nombre: llamadas.append(correo) or True,
    )

    await _verificar(EntradaVerificarOTP(codigo=pedido.dosfa_codigo), ctx)
    assert llamadas == ["cliente@gmail.com"]


@pytest.mark.asyncio
async def test_verificar_sin_cliente_persistido_no_falla(config, monkeypatch):
    """Si el teléfono no tiene Cliente guardado en el backend (solo vivía en
    el Contexto), no debe intentar enviar correo ni romper el flujo."""
    from .. import ciclo

    backend = _backend_con_producto()
    ctx = _ctx_con_carrito(backend, config, correo="cliente@gmail.com")
    confirmar_pedido(
        EntradaRegistrarPedido(items=[ItemPedido(default_code="X1", qty=1)]), ctx
    )
    # El candado de confirmación de registrar_pedido persiste al cliente (para
    # que el snapshot de confirmación sobreviva entre turnos reales) — se
    # borra acá para simular el caso que este test de verdad prueba: un
    # Cliente que solo vive en el Contexto, nunca guardado en el backend.
    backend._clientes.pop(ctx.telefono, None)
    pedido = backend.listar_pedidos()[0]
    await procesar_pago(config, backend, pedido, aprobado=True)

    llamadas = []
    monkeypatch.setattr(
        ciclo, "enviar_factura",
        lambda *a, **k: llamadas.append(1) or True,
    )

    await _verificar(EntradaVerificarOTP(codigo=pedido.dosfa_codigo), ctx)
    actualizado = backend.obtener_pedido(pedido.pedido_id)
    assert actualizado.estado == EstadoPedido.FACTURADO
    assert actualizado.despachado is True
    assert llamadas == []


def test_reenviar_codigo_genera_uno_nuevo_y_confirma_envio(config, monkeypatch):
    """Caso feliz: el código anterior venció, reenviar_codigo_2fa genera uno
    nuevo, lo guarda y confirma que salió — solo si el envío real fue True."""
    from ..herramientas import seguridad

    backend = _backend_con_producto()
    ctx = _ctx_con_carrito(backend, config, correo="cliente@gmail.com")
    confirmar_pedido(
        EntradaRegistrarPedido(items=[ItemPedido(default_code="X1", qty=1)]), ctx
    )
    pedido = backend.listar_pedidos()[0]
    codigo_viejo = pedido.dosfa_codigo

    monkeypatch.setattr(seguridad, "enviar_codigo", lambda *a, **k: True)
    texto = _reenviar(EntradaReenviarOTP(), ctx)

    assert "enviado" in texto.lower()
    actualizado = backend.obtener_pedido(pedido.pedido_id)
    assert actualizado.dosfa_codigo != codigo_viejo
    assert len(actualizado.dosfa_codigo) == 6
    assert actualizado.dosfa_intentos == 0


def test_reenviar_codigo_no_miente_si_el_envio_falla(config, monkeypatch):
    """Si enviar_codigo devuelve False (SMTP caído, sin credenciales), el
    texto NUNCA puede decir que se mandó — es justo la alucinación que este
    tool existe para evitar."""
    from ..herramientas import seguridad

    backend = _backend_con_producto()
    ctx = _ctx_con_carrito(backend, config, correo="cliente@gmail.com")
    confirmar_pedido(
        EntradaRegistrarPedido(items=[ItemPedido(default_code="X1", qty=1)]), ctx
    )

    monkeypatch.setattr(seguridad, "enviar_codigo", lambda *a, **k: False)
    texto = _reenviar(EntradaReenviarOTP(), ctx)

    assert "no le digas" in texto.lower() or "falló" in texto.lower()
    assert "enviado" not in texto.lower()


def test_reenviar_codigo_sin_correo_no_intenta_enviar(config):
    backend = _backend_con_producto()
    ctx = _ctx_con_carrito(backend, config, correo="")
    confirmar_pedido(
        EntradaRegistrarPedido(items=[ItemPedido(default_code="X1", qty=1)]), ctx
    )

    texto = _reenviar(EntradaReenviarOTP(), ctx)
    assert "correo" in texto.lower()


@pytest.mark.asyncio
async def test_reenviar_codigo_pedido_ya_verificado(config, monkeypatch):
    from ..herramientas import seguridad

    backend = _backend_con_producto()
    ctx = _ctx_con_carrito(backend, config, correo="cliente@gmail.com")
    confirmar_pedido(
        EntradaRegistrarPedido(items=[ItemPedido(default_code="X1", qty=1)]), ctx
    )
    pedido = backend.listar_pedidos()[0]
    await _verificar(EntradaVerificarOTP(codigo=pedido.dosfa_codigo), ctx)

    monkeypatch.setattr(seguridad, "enviar_codigo", lambda *a, **k: True)
    texto = _reenviar(EntradaReenviarOTP(), ctx)
    assert "ya estaba verificado" in texto.lower()
