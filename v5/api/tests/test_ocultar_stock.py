"""Fase 5: nunca se revela la cantidad de existencias en el chat."""

from ..backends.memoria import BackendMemoria
from ..herramientas.catalogo import EntradaConsultarStock, _consultar_stock
from ..herramientas.registro import Contexto
from ..modelos import Cliente, Producto


def test_consultar_stock_no_menciona_numeros(config):
    backend = BackendMemoria(
        productos=[Producto(default_code="X1", name="Balata delantera Versa",
                            list_price=100, stock_real=45)]
    )
    ctx = Contexto(config=config, backend=backend, cliente=Cliente())
    resultado = _consultar_stock(EntradaConsultarStock(consulta="balata"), ctx)
    assert "45" not in resultado
    assert "disponible" in resultado.lower()


def test_consultar_stock_agotado_no_aparece(config):
    backend = BackendMemoria(
        productos=[Producto(default_code="X1", name="Balata delantera Versa",
                            list_price=100, stock_real=0)]
    )
    ctx = Contexto(config=config, backend=backend, cliente=Cliente())
    resultado = _consultar_stock(EntradaConsultarStock(consulta="balata"), ctx)
    assert "X1" not in resultado
    assert "no hay existencias" in resultado.lower()
