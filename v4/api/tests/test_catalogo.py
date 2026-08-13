"""Prueba que la búsqueda difusa devuelve lo correcto.

Error v2: buscar "balatas" devolvía el catálogo entero.
"""

import pytest

from ..backends.memoria import BackendMemoria
from ..herramientas.catalogo import buscar, productos_disponibles


@pytest.fixture
def backend_con_stock():
    return BackendMemoria()


def test_buscar_balatas_devuelve_balatas(backend_con_stock):
    resultados = buscar(backend_con_stock, "balatas")
    nombres = [r.name.lower() for r in resultados]
    assert any("balata" in n for n in nombres), f"No apareció balata en: {nombres}"


def test_buscar_bujias_no_devuelve_balatas(backend_con_stock):
    resultados = buscar(backend_con_stock, "bujias")
    nombres = [r.name.lower() for r in resultados]
    assert not any("balata" in n for n in nombres), f"Balata apareció en búsqueda de bujías: {nombres}"


def test_buscar_por_referencia(backend_con_stock):
    productos = backend_con_stock.listar_productos()
    if not productos:
        pytest.skip("Sin productos en memoria")
    ref = productos[0].default_code
    resultados = buscar(backend_con_stock, ref)
    assert any(r.default_code == ref for r in resultados), (
        f"No encontró {ref} buscando por referencia exacta"
    )


def test_buscar_devuelve_maximo_cinco(backend_con_stock):
    resultados = buscar(backend_con_stock, "a")
    assert len(resultados) <= 5


def test_productos_disponibles_no_negativo(backend_con_stock, config):
    disponibles = productos_disponibles(backend_con_stock)
    for p in disponibles:
        assert p.disponible >= 0, f"{p.default_code} tiene disponible < 0"
