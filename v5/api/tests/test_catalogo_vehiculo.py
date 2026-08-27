"""Búsqueda por vehículo (marca/modelo/categoría/año), imágenes y precio
especial por cliente en el catálogo."""

from ..backends.memoria import BackendMemoria
from ..herramientas.catalogo import EntradaConsultarStock, _consultar_stock, buscar, es_marca_propia
from ..herramientas.registro import Contexto
from ..modelos import Cliente, Producto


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


# --- Bug 1: sustitución por marca propia (GTI) y no cross-vehículo -----------


def test_sustituye_por_linea_propia_gti_cuando_no_hay_stock(config):
    backend = BackendMemoria()
    backend.reemplazar_productos([
        # El exacto está AGOTADO (stock_real=0). "GTI" en el NOMBRE (versión
        # del vehículo) no debe contarse como marca propia — el campo `marca`
        # de este producto no es GTI.
        Producto(
            default_code="BAT-AVEO-01",
            name="BATERIA AVEO EMOTION/GTI/FIVE/OPTRA 34I-1000",
            marca="BOSCH",
            list_price=200000, stock_real=0, modelo="Aveo", categoria="Baterias",
            anio_desde=2008, anio_hasta=2015,
        ),
        # Línea propia real: campo marca="GTI" (así llega de Odoo vía
        # x_marca_texto) — la referencia NO trae ningún prefijo distintivo,
        # como pasa con el catálogo real (ej. "543028029R+" con marca GTI).
        # Solo debe aparecer por la vía de sustitución por marca, no por
        # coincidencia de texto con la consulta.
        Producto(
            default_code="90916552", name="BATERIA 34AH", marca="GTI",
            list_price=150000, stock_real=10, modelo="Aveo", categoria="Baterias",
            anio_desde=2008, anio_hasta=2015,
        ),
    ])
    ctx = Contexto(config=config, backend=backend, cliente=Cliente())
    # El mayorista pide el producto específico que ya conoce (por su referencia);
    # está agotado, así que se sustituye por la línea propia del mismo vehículo.
    salida = _consultar_stock(
        EntradaConsultarStock(consulta="BAT-AVEO-01", modelo="Aveo", anio=2012), ctx
    )
    assert "línea propia" in salida
    assert "90916552" in salida


def test_etiqueta_linea_propia_cuando_convive_con_otras_marcas(config):
    """No solo en la sustitución de emergencia: si el mismo repuesto tiene
    varias marcas con stock a la vez, la de línea propia se etiqueta en el
    listado normal, para que el cliente sepa cuál es antes de elegir."""
    backend = BackendMemoria()
    backend.reemplazar_productos([
        Producto(
            default_code="543028029R+", name="AMORTIGUADOR DEL. CLIO CAMPUS",
            marca="GTI", list_price=91100, stock_real=3390,
            modelo="Clio", categoria="Suspension",
        ),
        Producto(
            default_code="543028029RN+", name="AMORTIGUADOR DEL. CLIO CAMPUS",
            marca="RENAULT", list_price=140000, stock_real=50,
            modelo="Clio", categoria="Suspension",
        ),
    ])
    ctx = Contexto(config=config, backend=backend, cliente=Cliente())
    salida = _consultar_stock(
        EntradaConsultarStock(consulta="amortiguador", modelo="Clio"), ctx
    )
    assert "543028029R+" in salida and "línea propia" in salida
    assert "543028029RN+" in salida
    # La de RENAULT no debe quedar marcada como línea propia.
    assert salida.count("línea propia") == 1


def test_es_marca_propia_reconoce_multiples_etiquetas():
    # Odoo puede resolver más de un tag a la vez en un solo campo de texto
    # (ej. "GTI, IDEAL") — debe seguir contando como línea propia.
    assert es_marca_propia(Producto(default_code="X", name="Y", marca="GTI, IDEAL"))
    assert es_marca_propia(Producto(default_code="X", name="Y", marca="IDEAL, GTI"))
    assert es_marca_propia(Producto(default_code="X", name="Y", marca="gti"))
    assert not es_marca_propia(Producto(default_code="X", name="Y", marca="RENAULT"))
    assert not es_marca_propia(Producto(default_code="X", name="Y", marca=""))


def test_no_ofrece_otro_vehiculo_y_pide_otro_modelo(config):
    backend = BackendMemoria()
    backend.reemplazar_productos([
        Producto(
            default_code="BAT-AVEO-01", name="BATERIA AVEO", list_price=200000,
            stock_real=0, modelo="Aveo", categoria="Baterias",
        ),
        # Batería de OTRO carro, con stock: no debe colarse como "lo más parecido".
        Producto(
            default_code="BAT-SPARK-01", name="BATERIA SPARK", list_price=180000,
            stock_real=10, modelo="Spark", categoria="Baterias",
        ),
    ])
    ctx = Contexto(config=config, backend=backend, cliente=Cliente())
    salida = _consultar_stock(
        EntradaConsultarStock(consulta="bateria", modelo="Aveo", anio=2012), ctx
    )
    assert "SPARK" not in salida.upper()
    assert "otro modelo o año" in salida


def test_buscar_no_cae_a_cross_vehiculo_con_vehiculo_dado():
    backend = BackendMemoria()
    backend.reemplazar_productos([
        Producto(
            default_code="BAT-SPARK-01", name="BATERIA SPARK", stock_real=10,
            modelo="Spark", categoria="Baterias",
        ),
    ])
    # Pido batería de Aveo (no existe): sin fallback a la Spark por texto.
    resultados, exacto = buscar(backend, "bateria", modelo="Aveo")
    assert resultados == []
    assert exacto is False


# --- Año solo si hay ambigüedad real (la mayoría de productos no lo tienen) --


def test_no_pide_anio_si_el_repuesto_aplica_a_cualquier_ano(config):
    backend = BackendMemoria()
    backend.reemplazar_productos([
        Producto(
            default_code="AMO-AVEO-01", name="AMORTIGUADOR AVEO", list_price=100000,
            stock_real=5, modelo="Aveo", categoria="Suspension",
            # Sin año cargado (0/0) = aplica a cualquiera — es el caso más común.
        ),
    ])
    ctx = Contexto(config=config, backend=backend, cliente=Cliente())
    salida = _consultar_stock(
        EntradaConsultarStock(consulta="amortiguador", modelo="Aveo"), ctx  # sin año
    )
    assert "AMO-AVEO-01" in salida
    assert "¿De qué año" not in salida


def test_pide_anio_solo_si_el_mismo_repuesto_tiene_variantes_por_ano(config):
    backend = BackendMemoria()
    backend.reemplazar_productos([
        Producto(
            default_code="AMO-AVEO-08", name="AMORTIGUADOR AVEO 08-10", list_price=100000,
            stock_real=5, modelo="Aveo", categoria="Suspension",
            anio_desde=2008, anio_hasta=2010,
        ),
        Producto(
            default_code="AMO-AVEO-11", name="AMORTIGUADOR AVEO 11-15", list_price=110000,
            stock_real=5, modelo="Aveo", categoria="Suspension",
            anio_desde=2011, anio_hasta=2015,
        ),
    ])
    ctx = Contexto(config=config, backend=backend, cliente=Cliente())
    salida = _consultar_stock(
        EntradaConsultarStock(consulta="amortiguador", modelo="Aveo"), ctx  # sin año
    )
    assert "¿De qué año" in salida
    # No se le ofrece ninguna todavía — falta saber cuál le sirve.
    assert "AMO-AVEO-08" not in salida
    assert "AMO-AVEO-11" not in salida

    # Ahora sí da el año: se resuelve a la variante correcta.
    salida2 = _consultar_stock(
        EntradaConsultarStock(consulta="amortiguador", modelo="Aveo", anio=2012), ctx
    )
    assert "AMO-AVEO-11" in salida2
    assert "AMO-AVEO-08" not in salida2
