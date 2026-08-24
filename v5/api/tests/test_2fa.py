"""Fase 6: 2FA por correo antes de liberar el despacho."""

import pytest

from ..backends.memoria import BackendMemoria
from ..ciclo import procesar_pago
from ..herramientas.pedidos import EntradaRegistrarPedido, ItemPedido, _registrar_pedido
from ..herramientas.registro import Contexto
from ..herramientas.seguridad import EntradaVerificarOTP, _verificar
from ..modelos import Cliente, EstadoPedido, Producto, ahora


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

    _registrar_pedido(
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

    _registrar_pedido(
        EntradaRegistrarPedido(items=[ItemPedido(default_code="X1", qty=1)]),
        ctx,
    )
    pedido = backend.listar_pedidos()[0]
    assert pedido.dosfa_codigo == ""
    assert pedido.requiere_2fa is False


def test_verificar_codigo_correcto(config):
    backend = _backend_con_producto()
    ctx = _ctx_con_carrito(backend, config, correo="cliente@gmail.com")
    _registrar_pedido(
        EntradaRegistrarPedido(items=[ItemPedido(default_code="X1", qty=1)]), ctx
    )
    pedido = backend.listar_pedidos()[0]

    resultado = _verificar(EntradaVerificarOTP(codigo=pedido.dosfa_codigo), ctx)
    texto = resultado[0] if isinstance(resultado, tuple) else resultado
    assert "verificado" in texto.lower()
    assert backend.obtener_pedido(pedido.pedido_id).dosfa_verificado is True


def test_verificar_codigo_incorrecto_incrementa_intentos(config):
    backend = _backend_con_producto()
    ctx = _ctx_con_carrito(backend, config, correo="cliente@gmail.com")
    _registrar_pedido(
        EntradaRegistrarPedido(items=[ItemPedido(default_code="X1", qty=1)]), ctx
    )
    pedido = backend.listar_pedidos()[0]

    _verificar(EntradaVerificarOTP(codigo="000000"), ctx)
    actualizado = backend.obtener_pedido(pedido.pedido_id)
    assert actualizado.dosfa_intentos == 1
    assert actualizado.dosfa_verificado is False


@pytest.mark.asyncio
async def test_procesar_pago_no_despacha_sin_2fa(config):
    backend = _backend_con_producto()
    ctx = _ctx_con_carrito(backend, config, correo="cliente@gmail.com")
    _registrar_pedido(
        EntradaRegistrarPedido(items=[ItemPedido(default_code="X1", qty=1)]), ctx
    )
    pedido = backend.listar_pedidos()[0]

    pedido_final, mensajes = await procesar_pago(config, backend, pedido, aprobado=True)
    assert pedido_final.despachado is False
    assert any("código" in m.texto.lower() for m in mensajes if m.texto)


@pytest.mark.asyncio
async def test_verificar_libera_despacho_si_ya_pagado(config):
    backend = _backend_con_producto()
    ctx = _ctx_con_carrito(backend, config, correo="cliente@gmail.com")
    _registrar_pedido(
        EntradaRegistrarPedido(items=[ItemPedido(default_code="X1", qty=1)]), ctx
    )
    pedido = backend.listar_pedidos()[0]

    # Se paga primero (queda facturado, pero sin despachar por falta de 2FA)
    pedido_pagado, _ = await procesar_pago(config, backend, pedido, aprobado=True)
    assert pedido_pagado.estado == EstadoPedido.FACTURADO
    assert pedido_pagado.despachado is False


@pytest.mark.asyncio
async def test_procesar_pago_envia_factura_por_correo_si_cliente_tiene_correo(config, monkeypatch):
    """Tras confirmarse el pago, si el cliente (persistido, no solo el ctx)
    tiene correo, se manda la factura por Gmail como canal adicional."""
    from .. import ciclo

    backend = _backend_con_producto()
    cliente = Cliente(telefono="3000000123", chat_id="1", canal="telegram",
                      correo="cliente@gmail.com")
    backend.guardar_cliente(cliente)
    ctx = _ctx_con_carrito(backend, config, correo="cliente@gmail.com")
    _registrar_pedido(
        EntradaRegistrarPedido(items=[ItemPedido(default_code="X1", qty=1)]), ctx
    )
    pedido = backend.listar_pedidos()[0]

    llamadas = []
    monkeypatch.setattr(
        ciclo, "enviar_factura",
        lambda cfg, correo, pid, num, total, pdf, nombre: llamadas.append(correo) or True,
    )

    await procesar_pago(config, backend, pedido, aprobado=True)
    assert llamadas == ["cliente@gmail.com"]


@pytest.mark.asyncio
async def test_procesar_pago_sin_cliente_persistido_no_falla(config, monkeypatch):
    """Si el teléfono no tiene Cliente guardado en el backend (solo vivía en
    el Contexto), no debe intentar enviar correo ni romper el pago."""
    from .. import ciclo

    backend = _backend_con_producto()
    ctx = _ctx_con_carrito(backend, config, correo="cliente@gmail.com")
    _registrar_pedido(
        EntradaRegistrarPedido(items=[ItemPedido(default_code="X1", qty=1)]), ctx
    )
    pedido = backend.listar_pedidos()[0]

    llamadas = []
    monkeypatch.setattr(
        ciclo, "enviar_factura",
        lambda *a, **k: llamadas.append(1) or True,
    )

    pedido_final, _ = await procesar_pago(config, backend, pedido, aprobado=True)
    assert pedido_final.estado == EstadoPedido.FACTURADO
    assert llamadas == []

    # Ahora llega el código correcto
    codigo = backend.obtener_pedido(pedido.pedido_id).dosfa_codigo
    _verificar(EntradaVerificarOTP(codigo=codigo), ctx)

    assert backend.obtener_pedido(pedido.pedido_id).despachado is True
