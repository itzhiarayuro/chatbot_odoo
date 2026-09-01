"""Prueba las recomendaciones basadas en historial real (no en el modelo)."""

from ..herramientas.recomendaciones import EntradaRecomendaciones, _recomendar
from ..herramientas.registro import Contexto
from ..modelos import Cliente, LineaPedido, Pedido, Producto


def test_recomendar_precio_alto_no_usa_notacion_cientifica(config, backend):
    backend.reemplazar_productos([
        Producto(
            default_code="MOTOR-V8-CARO",
            name="Motor completo V8 importado",
            list_price=1_800_000.0,
            stock_real=5,
            disponible=5,
        ),
    ])
    telefono = "3001234567"
    backend.guardar_pedido(
        Pedido(
            pedido_id="PED-000001",
            telefono=telefono,
            lineas=[LineaPedido(default_code="MOTOR-V8-CARO", name="Motor completo V8 importado", qty=1, precio_unitario=1_800_000.0)],
        )
    )
    cliente = Cliente(telefono=telefono, canal="telegram", id_cliente="C1")
    ctx = Contexto(config=config, backend=backend, cliente=cliente)

    resultado = _recomendar(EntradaRecomendaciones(limite=3), ctx)
    assert "e+" not in resultado.lower(), resultado
    assert "1,800,000" in resultado, resultado
