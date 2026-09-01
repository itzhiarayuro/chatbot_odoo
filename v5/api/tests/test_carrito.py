"""Prueba la matemática del carrito y la validación de stock."""

import pytest

from ..backends.memoria import BackendMemoria
from ..config import Config
from ..herramientas.carrito import EntradaCarrito, herramientas as herramientas_carrito, resumir
from ..herramientas.registro import Contexto
from ..modelos import Carrito, Cliente, LineaPedido


@pytest.fixture
def ctx(config, backend):
    cliente = Cliente(telefono="3001234567", canal="telegram")
    return Contexto(config=config, backend=backend, cliente=cliente)


def _herramienta_carrito():
    for h in herramientas_carrito():
        if h.nombre == "carrito":
            return h
    raise KeyError("carrito")


def test_ver_carrito_vacio(ctx):
    h = _herramienta_carrito()
    entrada = EntradaCarrito(accion="ver")
    resultado = h.ejecutar(entrada, ctx)
    assert "vacío" in resultado.lower() or "vacio" in resultado.lower(), resultado


def test_agregar_producto_valido(ctx):
    productos = ctx.backend.listar_productos()
    if not productos:
        pytest.skip("Sin productos")
    p = [pr for pr in productos if pr.stock_real > 0]
    if not p:
        pytest.skip("Sin productos con stock")
    producto = p[0]

    h = _herramienta_carrito()
    entrada = EntradaCarrito(accion="agregar", default_code=producto.default_code, qty=1)
    resultado = h.ejecutar(entrada, ctx)
    assert "listo" in resultado.lower() or "quedaron" in resultado.lower(), resultado


def test_agregar_exceso_stock(ctx):
    productos = [pr for pr in ctx.backend.listar_productos() if pr.stock_real > 0]
    if not productos:
        pytest.skip("Sin productos con stock")
    p = productos[0]

    h = _herramienta_carrito()
    cantidad_imposible = p.stock_real + 999
    entrada = EntradaCarrito(accion="agregar", default_code=p.default_code, qty=cantidad_imposible)
    resultado = h.ejecutar(entrada, ctx)
    # Debe informar que no hay suficiente
    assert any(w in resultado.lower() for w in ["solo hay", "no hay", "disponible"]), resultado


def test_resumir_precio_alto_no_usa_notacion_cientifica():
    carrito = Carrito(
        telefono="3001234567",
        lineas=[LineaPedido(default_code="X1", name="Repuesto caro", qty=3, precio_unitario=1_500_000.0)],
    )
    resultado = resumir(carrito, "$")
    assert "e+" not in resultado.lower(), resultado
    assert "4,500,000" in resultado, resultado


def test_vaciar_carrito(ctx):
    productos = [pr for pr in ctx.backend.listar_productos() if pr.stock_real > 0]
    if not productos:
        pytest.skip("Sin productos con stock")
    p = productos[0]

    h = _herramienta_carrito()
    # Agregar algo
    h.ejecutar(EntradaCarrito(accion="agregar", default_code=p.default_code, qty=1), ctx)
    # Vaciar
    resultado = h.ejecutar(EntradaCarrito(accion="vaciar"), ctx)
    assert "vaciad" in resultado.lower() or "vaciado" in resultado.lower(), resultado

    carrito = ctx.backend.leer_carrito(ctx.telefono)
    assert carrito.vacio


def test_total_carrito(ctx):
    productos = [pr for pr in ctx.backend.listar_productos() if pr.stock_real > 0]
    if len(productos) < 1:
        pytest.skip("Sin productos con stock")
    p = productos[0]

    h = _herramienta_carrito()
    h.ejecutar(EntradaCarrito(accion="agregar", default_code=p.default_code, qty=2), ctx)
    carrito = ctx.backend.leer_carrito(ctx.telefono)
    esperado = round(p.list_price * 2, 2)
    assert abs(carrito.total - esperado) < 0.01


def test_agregar_sin_qty_no_borra_pide_cantidad(ctx):
    # Bug reportado: "dame 10" terminaba registrado como 1 unidad. Una causa
    # era que "agregar" con qty=0 (el LLM omitió la cantidad) se trataba
    # igual que "quitar" y borraba la línea en silencio. Ahora debe pedir la
    # cantidad, nunca borrar ni asumir 1.
    productos = [pr for pr in ctx.backend.listar_productos() if pr.stock_real > 0]
    if not productos:
        pytest.skip("Sin productos con stock")
    p = productos[0]

    h = _herramienta_carrito()
    h.ejecutar(EntradaCarrito(accion="agregar", default_code=p.default_code, qty=3), ctx)
    resultado = h.ejecutar(EntradaCarrito(accion="agregar", default_code=p.default_code, qty=0), ctx)

    assert "cuántas" in resultado.lower() or "cuantas" in resultado.lower(), resultado
    carrito = ctx.backend.leer_carrito(ctx.telefono)
    lineas = [l for l in carrito.lineas if l.default_code == p.default_code]
    assert lineas and lineas[0].qty == 3  # la línea sigue ahí, intacta
