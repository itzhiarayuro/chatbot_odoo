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


def test_buscar_sin_match_no_inventa_alternativa(backend_con_stock):
    # "carburador" no existe en el catálogo demo: antes se devolvían los "3
    # menos malos" del catálogo entero como cortesía (fallback eliminado por
    # el Fallo 1 reportado: ofrecía neumáticos/guayas para un filtro de
    # aceite). Ahora, sin match real, no se devuelve nada.
    resultados, exacto = buscar(backend_con_stock, "carburador weber")
    assert exacto is False
    assert resultados == []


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


# --- precio sin notación científica -------------------------------------------


def test_consultar_stock_precio_alto_no_usa_notacion_cientifica(config, backend):
    from ..herramientas.catalogo import EntradaConsultarStock, _consultar_stock
    from ..herramientas.registro import Contexto
    from ..modelos import Cliente, Producto

    backend.reemplazar_productos([
        Producto(
            default_code="MOTOR-V8-CARO",
            name="Motor completo V8 importado",
            list_price=2_500_000.0,
            stock_real=5,
            disponible=5,
        ),
    ])
    ctx = Contexto(
        config=config, backend=backend,
        cliente=Cliente(telefono="3001234567", canal="telegram"),
    )
    entrada = EntradaConsultarStock(consulta="Motor completo V8 importado")
    resultado = _consultar_stock(entrada, ctx)
    assert "e+" not in resultado.lower(), resultado
    assert "2,500,000" in resultado, resultado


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


# --- Fallos 1 y 5 reportados en pruebas adversariales -------------------------


def test_sin_match_ni_vehiculo_no_ofrece_producto_ajeno(backend_con_stock):
    # Reportado en producción: al no encontrar nada, el bot ofrecía productos
    # sin ninguna relación real (neumáticos/guayas para un filtro de aceite).
    # "correa de distribución Renault Clio" no comparte ni una palabra con el
    # catálogo demo (Toyota/Corolla, Nissan/Versa, Jetta, Spark...): sin el
    # fallback ciego, no debe ofrecer NADA.
    resultados, exacto = buscar(backend_con_stock, "correa de distribucion renault clio")
    assert exacto is False
    assert resultados == []


def test_pastillas_de_freno_no_ofrece_liquido_de_frenos(backend_con_stock):
    # Fallo 5 reportado: "pastillas de freno" no puede devolver "líquido de
    # frenos" solo porque comparten la palabra "freno" — son piezas de
    # función distinta dentro de la misma categoría.
    grupos = parsear_sinonimos("balata,balatas,pastilla,pastillas,antiruido;"
                                "refrigerante,liquido,anticongelante,coolant")
    consulta_original = "pastillas de freno"
    consulta = expandir_sinonimos(consulta_original, grupos)
    resultados, _ = buscar(
        backend_con_stock, consulta,
        grupos_sinonimos=grupos, consulta_original=consulta_original,
    )
    nombres = [r.name.lower() for r in resultados]
    assert any("balata" in n for n in nombres), f"No encontró balata: {nombres}"
    assert not any("liquido" in n or "líquido" in n for n in nombres), (
        f"Ofreció líquido de frenos para una consulta de pastillas: {nombres}"
    )
