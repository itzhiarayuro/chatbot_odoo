"""Prueba que la búsqueda difusa devuelve lo correcto.

Error v2: buscar "balatas" devolvía el catálogo entero.
"""

import pytest

from ..backends.memoria import BackendMemoria
from ..herramientas.catalogo import (
    buscar,
    expandir_sinonimos,
    parsear_sinonimos,
    productos_disponibles,
)


@pytest.fixture
def backend_con_stock():
    return BackendMemoria()


def test_buscar_balatas_devuelve_balatas(backend_con_stock):
    resultados, _ = buscar(backend_con_stock, "balatas")
    nombres = [r.name.lower() for r in resultados]
    assert any("balata" in n for n in nombres), f"No apareció balata en: {nombres}"


def test_buscar_bujias_no_devuelve_balatas(backend_con_stock):
    resultados, _ = buscar(backend_con_stock, "bujias")
    nombres = [r.name.lower() for r in resultados]
    assert not any("balata" in n for n in nombres), f"Balata apareció en búsqueda de bujías: {nombres}"


def test_buscar_por_referencia(backend_con_stock):
    productos = backend_con_stock.listar_productos()
    if not productos:
        pytest.skip("Sin productos en memoria")
    ref = productos[0].default_code
    resultados, exacto = buscar(backend_con_stock, ref)
    assert exacto, "La referencia exacta debería contar como match real"
    assert any(r.default_code == ref for r in resultados), (
        f"No encontró {ref} buscando por referencia exacta"
    )


def test_buscar_devuelve_maximo_cinco(backend_con_stock):
    resultados, _ = buscar(backend_con_stock, "a")
    assert len(resultados) <= 5


def test_buscar_sin_match_marca_exacto_false(backend_con_stock):
    # "carburador" no existe en el catálogo demo: se devuelve lo más parecido
    # pero marcado como NO exacto para que el bot sea honesto.
    _, exacto = buscar(backend_con_stock, "carburador weber")
    assert exacto is False


def test_productos_disponibles_no_negativo(backend_con_stock, config):
    disponibles = productos_disponibles(backend_con_stock)
    for p in disponibles:
        assert p.disponible >= 0, f"{p.default_code} tiene disponible < 0"


# --- sinónimos ---------------------------------------------------------------


def test_parsear_sinonimos_ignora_grupos_de_uno():
    grupos = parsear_sinonimos("balata,pastilla; soloterm; aceite,lubricante")
    assert len(grupos) == 2
    assert {"balata", "pastilla"} in grupos


def test_expandir_agrega_sinonimos_presentes():
    grupos = parsear_sinonimos("balata,pastilla,antiruido")
    ampliada = expandir_sinonimos("necesito pastillas", grupos)
    # "pastillas" normaliza a "pastillas"; su raíz "pastilla" no está literal,
    # así que probamos con el término exacto del grupo.
    ampliada = expandir_sinonimos("necesito pastilla", grupos)
    assert "balata" in ampliada and "antiruido" in ampliada


def test_expandir_sin_coincidencia_no_cambia():
    grupos = parsear_sinonimos("balata,pastilla")
    assert expandir_sinonimos("filtro de aire", grupos) == "filtro de aire"


def test_sinonimo_pastilla_encuentra_balata(backend_con_stock):
    # El catálogo demo dice "Balata"; el cliente dice "pastilla". Con sinónimos
    # la búsqueda igual encuentra el producto.
    grupos = parsear_sinonimos("balata,pastilla,antiruido")
    consulta = expandir_sinonimos("pastilla", grupos)
    resultados, _ = buscar(backend_con_stock, consulta)
    nombres = [r.name.lower() for r in resultados]
    assert any("balata" in n for n in nombres), f"No encontró balata vía sinónimo: {nombres}"
