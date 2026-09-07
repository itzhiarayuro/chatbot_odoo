"""Búsqueda por vehículo (marca/modelo/categoría/año), imágenes y precio
especial por cliente en el catálogo."""

from ..backends.memoria import BackendMemoria
from ..herramientas.catalogo import (
    EntradaConsultarStock, _consultar_stock, buscar, es_marca_propia,
    parsear_sinonimos,
)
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
    # CLI-000001 tiene -8%: la balata de 320 se muestra a 294 (redondeado,
    # sin decimales — un peso colombiano no tiene fracciones que mostrar).
    cliente = Cliente(telefono="3105551001", id_cliente="CLI-000001")
    ctx = Contexto(config=config, backend=backend, cliente=cliente)
    salida = _consultar_stock(EntradaConsultarStock(consulta="balata delantera Versa"), ctx)
    assert "294" in salida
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


def test_filtro_modelo_tolera_typo_del_cliente(config):
    """Bug reportado: el cliente escribió "gran vitara" (sin la 'd' de
    "grand vitara") y el bot dijo que no tenía, aunque el producto exacto
    estaba disponible. El filtro de modelo era substring literal, sin
    tolerancia a typos."""
    backend = BackendMemoria()
    backend.reemplazar_productos([
        Producto(
            default_code="41601-78K01+", name="AMORTIGUADOR DEL. DER. GRAND VITARA SZ 05/",
            marca="GTI", list_price=125650, stock_real=3540,
            modelo="GRAND VITARA", categoria="Suspension",
        ),
    ])
    ctx = Contexto(config=config, backend=backend, cliente=Cliente())
    salida = _consultar_stock(
        EntradaConsultarStock(
            consulta="amortiguador delantero derecho", modelo="gran vitara sz",
        ), ctx,
    )
    assert "41601-78K01+" in salida


def test_filtro_modelo_no_mezcla_vehiculos_distintos(config):
    """La tolerancia a typos no debe abrir la puerta a ofrecer otro carro:
    "Aveo" y "Spark" son modelos reales distintos, no un error de tipeo."""
    backend = BackendMemoria()
    resultados, _ = buscar(backend, "", modelo="Spork")  # typo de "Spark"
    assert [r.default_code for r in resultados] == ["FIL-AIR-01"]
    resultados_aveo, _ = buscar(backend, "", modelo="Aveo")
    assert "FIL-AIR-01" not in [r.default_code for r in resultados_aveo]


def test_muestra_todas_las_referencias_con_stock_del_mismo_repuesto(config):
    """Bug reportado: dos SKU del mismo repuesto (línea propia GTI y otro
    proveedor), ambos con stock — el bot solo mostraba la GTI. Sin que el
    cliente pida una marca explícita, deben aparecer las dos."""
    backend = BackendMemoria()
    backend.reemplazar_productos([
        Producto(
            default_code="41601-78K01+", name="AMORTIGUADOR DEL. DER. GRAND VITARA SZ 05/",
            marca="GTI", list_price=125650, stock_real=3540,
            modelo="GRAND VITARA", categoria="Suspension",
        ),
        Producto(
            default_code="41601-78K01BP+", name="AMORTIGUADOR DEL. DER. GRAND VITARA SZ 05/",
            marca="BEST PARTS", list_price=101200, stock_real=1100,
            modelo="GRAND VITARA", categoria="Suspension",
        ),
    ])
    ctx = Contexto(config=config, backend=backend, cliente=Cliente())
    salida = _consultar_stock(
        EntradaConsultarStock(
            consulta="amortiguador delantero derecho grand vitara", modelo="GRAND VITARA",
        ), ctx,
    )
    assert "41601-78K01+" in salida
    assert "41601-78K01BP+" in salida
    assert "línea propia" in salida  # solo la GTI debe llevar la etiqueta


# --- Filtro de modelo anclado al texto (multi-modelo, universal, sin cruce) ---


def test_modelo_en_nombre_aunque_columna_incompleta(config):
    """El repuesto sirve para VERNA y GYRO (nombre con '/'), pero la columna
    `modelo` solo trae VERNA. El cliente de GYRO debe encontrarlo igual —sin
    tener que duplicar la fila ni perfeccionar la columna en 50k productos."""
    backend = BackendMemoria()
    backend.reemplazar_productos([
        Producto(
            default_code="ABRZ-01",
            name="ABRAZADERA BARRA ESTAB. DEL. HD. VERNA/GYRO",
            list_price=15000, stock_real=10, modelo="VERNA", categoria="Suspension",
        ),
    ])
    ctx = Contexto(config=config, backend=backend, cliente=Cliente())
    salida = _consultar_stock(
        EntradaConsultarStock(consulta="abrazadera barra estabilizadora", modelo="gyro"), ctx
    )
    assert "ABRZ-01" in salida


def test_multimodelo_por_separador_en_el_nombre(config):
    """Dos modelos en el nombre (TUCSON / SPORTAGE): encontrable por cualquiera."""
    backend = BackendMemoria()
    backend.reemplazar_productos([
        Producto(
            default_code="ACPL-01",
            name="ACOPLE BOMBA INYECCION HD. TUCSON/KIA NEW SPORTAGE DIESEL",
            list_price=90000, stock_real=5, modelo="", categoria="Motor",
        ),
    ])
    ctx = Contexto(config=config, backend=backend, cliente=Cliente())
    por_tucson = _consultar_stock(
        EntradaConsultarStock(consulta="acople bomba inyeccion", modelo="tucson"), ctx
    )
    por_sportage = _consultar_stock(
        EntradaConsultarStock(consulta="acople bomba inyeccion", modelo="sportage"), ctx
    )
    assert "ACPL-01" in por_tucson
    assert "ACPL-01" in por_sportage


def test_pieza_generica_sin_modelo_y_no_cruza_carros(config):
    """Una abrazadera genérica se pide SIN modelo (así pregunta el cliente por un
    repuesto universal) y se encuentra. Y una pieza de OTRO carro cuyo vehículo
    solo está en el nombre como código (R9) NO se cuela cuando el cliente da su
    carro — ante la duda con "sin modelo", se prefiere no ofrecer de más."""
    backend = BackendMemoria()
    backend.reemplazar_productos([
        Producto(
            default_code="ABRZ-4060", name="ABRAZADERA 40-60 MM",
            list_price=8000, stock_real=100, modelo="", categoria="",
        ),
        # Pieza de otro carro con el vehículo SOLO en el nombre (código raro R9).
        Producto(
            default_code="ABRZ-R9", name="ABRAZADERA BARRA ESTAB. PUNTA R9",
            list_price=9000, stock_real=20, modelo="", categoria="",
        ),
    ])
    ctx = Contexto(config=config, backend=backend, cliente=Cliente())

    # Sin modelo (consulta genérica): la abrazadera universal aparece.
    generica = _consultar_stock(EntradaConsultarStock(consulta="abrazadera 40-60"), ctx)
    assert "ABRZ-4060" in generica

    # Con un carro distinto (optra): la de R9 NO se cuela.
    con_carro = _consultar_stock(
        EntradaConsultarStock(consulta="abrazadera barra estabilizadora", modelo="optra"), ctx
    )
    assert "ABRZ-R9" not in con_carro


def test_universal_no_inunda_navegacion_de_solo_modelo(config):
    """Sin consulta ('qué hay para mi Spark'), los consumibles universales NO se
    vuelcan: se mantiene estricto al vehículo."""
    backend = BackendMemoria()
    backend.reemplazar_productos([
        Producto(
            default_code="FIL-SPARK", name="Filtro de aire Spark",
            list_price=70, stock_real=25, modelo="Spark", categoria="Filtros",
        ),
        Producto(
            default_code="ACEITE-75W90", name="ACEITE CAJA 75W90 (X CUARTO)",
            list_price=30000, stock_real=50, modelo="", categoria="",
        ),
    ])
    ctx = Contexto(config=config, backend=backend, cliente=Cliente())
    salida = _consultar_stock(EntradaConsultarStock(modelo="Spark"), ctx)  # sin consulta
    assert "FIL-SPARK" in salida
    assert "ACEITE-75W90" not in salida


def test_no_confunde_grand_vitara_con_grand_i10(config):
    """Modelos multi-palabra que comparten un token ('grand') no deben cruzarse:
    el de Grand Vitara no debe traer el de Grand i10."""
    backend = BackendMemoria()
    backend.reemplazar_productos([
        Producto(
            default_code="AMO-GV", name="AMORTIGUADOR DEL. GRAND VITARA",
            list_price=125000, stock_real=8, modelo="GRAND VITARA", categoria="Suspension",
        ),
        Producto(
            default_code="AMO-GI10", name="AMORTIGUADOR DEL. GRAND I10",
            list_price=110000, stock_real=8, modelo="GRAND I10", categoria="Suspension",
        ),
    ])
    ctx = Contexto(config=config, backend=backend, cliente=Cliente())
    salida = _consultar_stock(
        EntradaConsultarStock(consulta="amortiguador", modelo="grand vitara"), ctx
    )
    assert "AMO-GV" in salida
    assert "AMO-GI10" not in salida


# --- Año en vivo desde el nombre cuando la columna está vacía ----------------


def test_anio_se_infiere_del_nombre_cuando_columna_esta_en_cero(config):
    """Si anio_desde/anio_hasta quedaron en 0 (columna sin poblar), el filtro
    de año no debe volverse un no-op: se infiere del propio nombre, igual que
    ya hace inferir_vehiculo en el sync. 'SCENIC II 2003/2009' debe aplicar
    para 2005 (dentro del rango) y no para 2015 (fuera)."""
    backend = BackendMemoria()
    backend.reemplazar_productos([
        Producto(
            default_code="AMO-SCENIC", name="AMORTIGUADOR TRAS. SCENIC II 2003/2009 (GAS)",
            list_price=150000, stock_real=5, modelo="",
            anio_desde=0, anio_hasta=0,  # columna vacía, a propósito
        ),
    ])
    dentro, _ = buscar(backend, "amortiguador", modelo="scenic", anio=2005)
    fuera, _ = buscar(backend, "amortiguador", modelo="scenic", anio=2015)
    assert [r.default_code for r in dentro] == ["AMO-SCENIC"]
    assert fuera == []


def test_anio_en_cero_no_rompe_el_caso_sin_anio_en_ningun_lado(config):
    """Un repuesto que de verdad no declara año (ni en columna ni en nombre)
    sigue aplicando a cualquier año — no se vuelve más estricto de lo que ya
    era. Es el comportamiento de la mayoría del catálogo."""
    backend = BackendMemoria()
    backend.reemplazar_productos([
        Producto(
            default_code="AMO-GENERICO", name="AMORTIGUADOR TRASERO UNIVERSAL",
            list_price=90000, stock_real=5, modelo="", anio_desde=0, anio_hasta=0,
        ),
    ])
    resultados, _ = buscar(backend, "amortiguador", anio=2019)
    assert [r.default_code for r in resultados] == ["AMO-GENERICO"]


def test_columna_real_sigue_ganando_sobre_inferencia_del_nombre(config):
    """Si la columna SÍ trae un año explícito, se respeta tal cual — no se
    reemplaza por lo que diga (o no diga) el nombre."""
    backend = BackendMemoria()
    backend.reemplazar_productos([
        Producto(
            default_code="AMO-CURADO", name="AMORTIGUADOR SIN AÑO EN EL NOMBRE",
            list_price=90000, stock_real=5, modelo="",
            anio_desde=2015, anio_hasta=2018,
        ),
    ])
    dentro, _ = buscar(backend, "amortiguador", anio=2016)
    fuera, _ = buscar(backend, "amortiguador", anio=2020)
    assert [r.default_code for r in dentro] == ["AMO-CURADO"]
    assert fuera == []


def test_pregunta_por_anio_funciona_con_columna_en_cero(config):
    """La pregunta '¿de qué año es su carro?' (cuando el mismo repuesto tiene
    variantes por año) también debe seguir funcionando aunque la columna
    anio_desde/anio_hasta esté en cero — se arma desde el nombre."""
    backend = BackendMemoria()
    backend.reemplazar_productos([
        Producto(
            default_code="AMO-AVEO-08", name="AMORTIGUADOR AVEO 2008/2010",
            list_price=100000, stock_real=5, modelo="Aveo",
            anio_desde=0, anio_hasta=0,
        ),
        Producto(
            default_code="AMO-AVEO-11", name="AMORTIGUADOR AVEO 2011/2015",
            list_price=110000, stock_real=5, modelo="Aveo",
            anio_desde=0, anio_hasta=0,
        ),
    ])
    ctx = Contexto(config=config, backend=backend, cliente=Cliente())
    salida = _consultar_stock(
        EntradaConsultarStock(consulta="amortiguador", modelo="Aveo"), ctx  # sin año
    )
    assert "¿De qué año" in salida


def test_revalidar_fuerza_lectura_fresca_del_backend(config):
    """Si el cliente pide confirmar stock de algo ya mostrado, no debe
    responderse con el dato en caché — se relee el catálogo antes de buscar."""
    backend = BackendMemoria()
    backend.reemplazar_productos([
        Producto(
            default_code="41601-78K01BP+", name="AMORTIGUADOR DEL. DER. GRAND VITARA SZ 05/",
            marca="BEST PARTS", list_price=101200, stock_real=0,
            modelo="GRAND VITARA", categoria="Suspension",
        ),
    ])
    ctx = Contexto(config=config, backend=backend, cliente=Cliente())

    llamadas = []
    original = backend.refrescar_cache
    def _espia():
        llamadas.append(True)
        original()
    backend.refrescar_cache = _espia

    _consultar_stock(
        EntradaConsultarStock(consulta="41601-78K01BP+", revalidar=True), ctx
    )
    assert llamadas, "revalidar=True debe llamar a refrescar_cache() antes de buscar"


# --- Sustitución que ofrecía OTRA pieza --------------------------------------


def _backend_versa_sin_balatas(con_balatas_agotadas: bool) -> BackendMemoria:
    """Versa con batería GTI en stock. `con_balatas_agotadas` agrega las
    balatas que el cliente pide, existentes pero en cero."""
    productos = [
        Producto(
            default_code="BAT-GTI-01", name="BATERIA 34AH", marca="GTI",
            list_price=150000, stock_real=10, modelo="Versa", categoria="Baterias",
        ),
    ]
    if con_balatas_agotadas:
        productos.append(
            Producto(
                default_code="BAL-NV-09", name="PASTILLA DE FRENO VERSA",
                marca="BOSCH", list_price=90000, stock_real=0,
                modelo="Versa", categoria="Frenos",
            )
        )
    backend = BackendMemoria()
    backend.reemplazar_productos(productos)
    return backend


def test_no_sustituye_con_otra_pieza_cuando_no_hay_senal_de_categoria(config):
    """El filtro de vehículo por sí solo no alcanza: pedir balatas del Versa
    y recibir una batería GTI del Versa es el peor resultado posible — el
    cliente cree que le ofrecieron el repuesto que pidió. Sin nada que diga
    qué pieza es, hay que abstenerse."""
    ctx = Contexto(config=config, backend=_backend_versa_sin_balatas(False), cliente=Cliente())
    salida = _consultar_stock(
        EntradaConsultarStock(consulta="balatas", modelo="Versa"), ctx
    )
    assert "BAT-GTI-01" not in salida
    assert "BATERIA" not in salida.upper()
    assert "no tengo" in salida.lower()


def test_no_sustituye_con_otra_pieza_usando_el_agotado_como_pista(config):
    """Mismo caso pero el catálogo SÍ tiene las balatas, en cero. Ese agotado
    dice que la pieza es de Frenos, así que la batería sigue sin ser un
    sustituto válido."""
    ctx = Contexto(config=config, backend=_backend_versa_sin_balatas(True), cliente=Cliente())
    salida = _consultar_stock(
        EntradaConsultarStock(consulta="balatas", modelo="Versa"), ctx
    )
    assert "BAT-GTI-01" not in salida
    assert "no tengo" in salida.lower()


def test_sustituye_cuando_la_linea_propia_es_de_la_misma_pieza(config):
    """El contrapeso: con la MISMA pieza en línea propia sí debe ofrecerla,
    aunque el cliente haya pedido por referencia y no por nombre."""
    backend = BackendMemoria()
    backend.reemplazar_productos([
        Producto(
            default_code="BAL-NV-09", name="PASTILLA DE FRENO VERSA",
            marca="BOSCH", list_price=90000, stock_real=0,
            modelo="Versa", categoria="Frenos",
        ),
        Producto(
            default_code="BAL-GTI-09", name="BALATA DELANTERA VERSA",
            marca="GTI", list_price=70000, stock_real=25,
            modelo="Versa", categoria="Frenos",
        ),
        Producto(
            default_code="BAT-GTI-01", name="BATERIA 34AH", marca="GTI",
            list_price=150000, stock_real=10, modelo="Versa", categoria="Baterias",
        ),
    ])
    ctx = Contexto(config=config, backend=backend, cliente=Cliente())
    salida = _consultar_stock(
        EntradaConsultarStock(consulta="BAL-NV-09", modelo="Versa"), ctx
    )
    assert "línea propia" in salida
    assert "BAL-GTI-09" in salida
    # Y la batería del mismo carro NO se cuela en la sustitución.
    assert "BAT-GTI-01" not in salida


# --- "correa" no puede devolver una POLEA ni un TENSOR ------------------------
#
# Reportado en vivo: el cliente pidió "una correa para un aveo" y el bot le
# ofreció, como si fueran opciones de correa, un "Tensor Correa" y una "Polea
# Correa Alt.". Las tres traen la palabra "correa" en el nombre, así que las
# tres saturan la cobertura de palabras en 1.0 — el puntaje no las separaba.


def _backend_correas_aveo() -> BackendMemoria:
    backend = BackendMemoria()
    backend.reemplazar_productos([
        Producto(default_code="96417177+", name="CORREA REP. AVEO/OPTRA 1.4",
                 marca="GTI", list_price=47970, stock_real=50, modelo="Aveo"),
        Producto(default_code="POL-001", name="POLEA CORREA ALT. AVEO 1.4",
                 marca="IDEAL", list_price=16650, stock_real=20, modelo="Aveo"),
        Producto(default_code="COR-002", name="CORREA ALTERNADOR AVEO 1.6",
                 marca="GTI", list_price=52000, stock_real=15, modelo="Aveo"),
        Producto(default_code="COR-003", name="CORREA REPARTICION AVEO 1.6",
                 marca="IDEAL", list_price=61000, stock_real=8, modelo="Aveo"),
    ])
    return backend


def test_correa_rankea_correas_sobre_poleas_y_tensores(config):
    grupos = parsear_sinonimos(config.negocio_sinonimos)
    res, _ = buscar(_backend_correas_aveo(), "correa", modelo="Aveo",
                    grupos_sinonimos=grupos, consulta_original="correa")
    # Con tres correas de verdad, la polea NO se le entrega al modelo: no
    # puede ofrecerla como si fuera una opción de correa.
    assert all(p.name.startswith("CORREA") for p in res), [p.name for p in res]
    assert "POL-001" not in [p.default_code for p in res]


def test_pedir_polea_si_devuelve_la_polea(config):
    """El contrapeso: la penalización no puede esconder la pieza cuando el
    cliente SÍ la pide por su nombre."""
    grupos = parsear_sinonimos(config.negocio_sinonimos)
    res, _ = buscar(_backend_correas_aveo(), "polea", modelo="Aveo",
                    grupos_sinonimos=grupos, consulta_original="polea")
    assert res[0].default_code == "POL-001"


def test_con_pocas_correas_no_se_esconde_la_polea(config):
    """La cabeza es una heurística y en el catálogo real falla a veces. Con
    menos de tres aciertos puede estar fallando ella, no el catálogo: ahí se
    prefiere mostrar de más antes que dejar al cliente sin nada."""
    backend = BackendMemoria()
    backend.reemplazar_productos([
        Producto(default_code="96417177+", name="CORREA REP. AVEO/OPTRA 1.4",
                 marca="GTI", list_price=47970, stock_real=50, modelo="Aveo"),
        Producto(default_code="POL-001", name="POLEA CORREA ALT. AVEO 1.4",
                 marca="IDEAL", list_price=16650, stock_real=20, modelo="Aveo"),
    ])
    grupos = parsear_sinonimos(config.negocio_sinonimos)
    res, _ = buscar(backend, "correa", modelo="Aveo",
                    grupos_sinonimos=grupos, consulta_original="correa")
    refs = [p.default_code for p in res]
    assert "POL-001" in refs
    # Pero la correa de verdad sigue primero.
    assert refs[0] == "96417177+"
