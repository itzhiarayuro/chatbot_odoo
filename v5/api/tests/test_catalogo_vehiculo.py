"""Búsqueda por vehículo (marca/modelo/categoría/año), imágenes y precio
especial por cliente en el catálogo."""

from ..backends.memoria import BackendMemoria
from ..herramientas.catalogo import EntradaConsultarStock, _consultar_stock, buscar
from ..herramientas.registro import Contexto
from ..modelos import Cliente


# --- filtro por vehículo en buscar() -----------------------------------------


def test_filtrar_por_marca_solo_nissan():
    backend = BackendMemoria()
    resultados, _ = buscar(backend, "", marca="Nissan")
    assert resultados, "Debería haber productos Nissan en el catálogo demo"
    assert all(r.marca.lower() == "nissan" for r in resultados)
    # Las dos balatas Versa son Nissan; el filtro no debe traer otras marcas.
    codigos = {r.default_code for r in resultados}
    assert codigos == {"BAL-NV-01", "BAL-NV-02"}


def test_filtrar_por_modelo():
    backend = BackendMemoria()
    resultados, _ = buscar(backend, "", modelo="Spark")
    assert [r.default_code for r in resultados] == ["FIL-AIR-01"]


def test_filtrar_por_categoria():
    backend = BackendMemoria()
    resultados, _ = buscar(backend, "", categoria="Frenos")
    codigos = {r.default_code for r in resultados}
    # DOT4 + las dos balatas Versa son Frenos.
    assert codigos == {"DOT4-1L", "BAL-NV-01", "BAL-NV-02"}


def test_filtrar_por_anio_excluye_fuera_de_rango():
    backend = BackendMemoria()
    # La balata Versa aplica 2012-2019. En 2022 no debe aparecer.
    en_rango, _ = buscar(backend, "", marca="Nissan", anio=2015)
    fuera, _ = buscar(backend, "", marca="Nissan", anio=2022)
    assert {r.default_code for r in en_rango} == {"BAL-NV-01", "BAL-NV-02"}
    assert fuera == []


def test_filtro_marca_combina_con_texto():
    backend = BackendMemoria()
    # "balata" + marca Nissan: sigue devolviendo solo balatas Nissan.
    resultados, exacto = buscar(backend, "balata", marca="Nissan")
    assert exacto
    assert {r.default_code for r in resultados} == {"BAL-NV-01", "BAL-NV-02"}


def test_marca_inexistente_no_devuelve_nada():
    backend = BackendMemoria()
    resultados, exacto = buscar(backend, "", marca="Ferrari")
    assert resultados == []
    assert exacto is False


# --- salida de la herramienta: imagen + precio especial ----------------------


def test_consultar_stock_muestra_imagen(config):
    backend = BackendMemoria()
    ctx = Contexto(config=config, backend=backend, cliente=Cliente())
    salida = _consultar_stock(EntradaConsultarStock(consulta="", marca="Nissan"), ctx)
    assert "foto:" in salida
    assert "https://demo.latiendadelrepuesto.co/img/BAL-NV-01.jpg" in salida


def test_consultar_stock_precio_lista_sin_condiciones(config):
    backend = BackendMemoria()
    # Cliente sin ficha/condiciones: ve el precio de lista (320).
    ctx = Contexto(config=config, backend=backend, cliente=Cliente())
    salida = _consultar_stock(EntradaConsultarStock(marca="Nissan"), ctx)
    assert "320" in salida


def test_consultar_stock_precio_especial_por_cliente(config):
    backend = BackendMemoria()
    # CLI-000001 tiene -8%: la balata de 320 se muestra a 294.4.
    cliente = Cliente(telefono="3105551001", id_cliente="CLI-000001")
    ctx = Contexto(config=config, backend=backend, cliente=cliente)
    salida = _consultar_stock(EntradaConsultarStock(consulta="balata delantera Versa"), ctx)
    assert "294.4" in salida
    assert "320" not in salida


def test_filtrar_por_modelo_via_herramienta(config):
    backend = BackendMemoria()
    ctx = Contexto(config=config, backend=backend, cliente=Cliente())
    salida = _consultar_stock(EntradaConsultarStock(modelo="Versa"), ctx)
    assert "BAL-NV-01" in salida and "BAL-NV-02" in salida
    assert "Spark" not in salida
