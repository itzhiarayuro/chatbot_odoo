"""Catálogo: existencias reales y búsqueda que de verdad busca.

En v2 esta herramienta recibía una consulta y devolvía el catálogo completo,
ignorándola. Por eso el bot contestaba "no tengo más balatas" justo después de
recibir una lista con filtros y bujías: el modelo tenía que filtrar de cabeza y
se equivocaba. Acá se filtra donde se debe filtrar.
"""

from __future__ import annotations

import unicodedata
from functools import lru_cache
from itertools import groupby

from rapidfuzz.distance import Indel

from pydantic import BaseModel, Field

from ..backends.base import Backend
from ..eventos.modelos import TipoEvento
from ..inventario import inferir_anios, normalizar_modelo_cliente
from ..modelos import ESTADOS_QUE_RESERVAN, Producto
from ..precios import precio_para
from .registro import Contexto, Herramienta

# Por debajo de esto no es un resultado, es ruido.
UMBRAL = 0.34
# Margen angosto de "casi llegó" — solo para rescatar matches reales que la
# expansión de sinónimos diluyó (ver buscar()). Un producto sin relación real
# con la consulta puntúa muy por debajo de esto, así que no reintroduce el
# fallback ciego que devolvía "lo más parecido" sin importar qué tan bajo.
UMBRAL_CORTESIA = 0.30
MAX_RESULTADOS = 5
# Cuánto se degrada un producto cuya CABEZA (el tipo de pieza, ver
# _cabeza_cacheada) no es lo que el cliente nombró. No es exclusión: queda por
# debajo de las piezas correctas, pero sigue disponible si no hay nada mejor.
PENALIZACION_OTRA_PIEZA = 0.5
# Cuántas piezas correctas tienen que aparecer para dejar de entregar las que
# solo nombran la pieza de refilón. Es el máximo que el bot muestra por
# mensaje: con tres correas de verdad, la polea sobra.
MIN_PIEZAS_CORRECTAS = 3

# Línea propia del negocio: se identifica por el campo `marca` (lo que Odoo
# resuelve vía x_marca_texto — ver ítem #Q5), NUNCA por el texto del nombre —
# ahí "GTI" puede ser una versión del vehículo (ej. "BATERIA AVEO EMOTION/
# GTI/FIVE/OPTRA") y no nuestra marca. Confirmado contra datos reales: el
# campo default_code NO trae ningún prefijo distintivo (ej. "543028029R+"
# con marca=GTI), así que un prefijo de referencia nunca iba a detectarla —
# se usaba para sustituir cuando el producto exacto no tenía stock, y
# tampoco se etiquetaba como línea propia en un listado normal con varias
# marcas disponibles a la vez.
MARCA_PROPIA = "GTI"

# Palabras que no aportan nada al match y solo ensucian el puntaje.
VACIAS = {
    "de", "del", "la", "el", "los", "las", "un", "una", "para", "por", "con",
    "y", "o", "que", "tiene", "tienen", "hay", "necesito", "quiero", "busco",
    "disponible", "disponibles", "precio", "cuanto", "cuesta", "mi", "me",
}


def normalizar(texto: str) -> str:
    limpio = unicodedata.normalize("NFD", str(texto or "").lower())
    limpio = "".join(c for c in limpio if unicodedata.category(c) != "Mn")
    return " ".join(limpio.replace("-", " ").replace("/", " ").split())


def _tokens(texto: str) -> list[str]:
    return [t for t in normalizar(texto).split() if t not in VACIAS and len(t) > 1]


@lru_cache(maxsize=200_000)
def _normalizar_cacheado(texto: str) -> str:
    """Igual que normalizar(), memoizado por CONTENIDO (no por objeto).

    Con 50.000 productos, cada búsqueda normalizaba/tokenizaba el nombre y la
    referencia de TODO el catálogo desde cero — así el catálogo no hubiera
    cambiado un carácter desde la búsqueda anterior. Medido con cProfile: era
    el costo dominante después de cachear la comparación difusa (~7-8s de
    ~8-9s totales). `default_code`/`name` casi nunca cambian entre búsquedas
    (a diferencia de stock/precio), así que se cachea por esos valores —
    función pura, resultado siempre idéntico para el mismo texto de entrada."""
    return normalizar(texto)


@lru_cache(maxsize=200_000)
def _tokens_producto_cacheado(default_code: str, name: str) -> frozenset[str]:
    """Vocabulario (nombre + referencia) de un producto, memoizado por su
    contenido — ver _normalizar_cacheado."""
    return frozenset(_tokens(name)) | frozenset(_tokens(default_code))


@lru_cache(maxsize=200_000)
def _cabeza_cacheada(name: str) -> str:
    """Primer token significativo del NOMBRE: en un catálogo de repuestos es
    el TIPO de pieza. "CORREA REP. AVEO" es una correa; "POLEA CORREA ALT." es
    una polea y "TENSOR CORREA" un tensor — las tres traen la palabra "correa"
    y por eso las tres puntúan 1.0 contra una consulta de "correa" (la
    cobertura de palabras se satura: el término aparece, y con eso basta).

    Reportado en vivo: a un cliente que pidió una correa para el Aveo se le
    ofrecieron, como si fueran opciones de correa, un tensor y una polea."""
    toks = _tokens(name)
    return toks[0] if toks else ""


def _cabeza_coincide(name: str, palabras_consulta) -> bool:
    """¿La pieza que nombra el producto es la que pidió el cliente?

    Compara solo la CABEZA (ver _cabeza_cacheada) contra las palabras de la
    consulta, exacta o difusa (mismo umbral 0.8 del puntuador, para que
    "correas" case con "correa"). Un producto sin cabeza legible se da por
    bueno: no hay evidencia de que sea otra pieza."""
    cabeza = _cabeza_cacheada(name)
    if not cabeza:
        return True
    if cabeza in palabras_consulta:
        return True
    for palabra in palabras_consulta:
        if min(len(palabra), len(cabeza)) < 0.667 * max(len(palabra), len(cabeza)):
            continue
        if Indel.normalized_similarity(palabra, cabeza) >= 0.8:
            return True
    return False


def _construir_puntuador(consulta: str, *, incluir_similitud_global: bool = True):
    """Arma la función de puntaje para UNA consulta, reutilizable contra todo
    el catálogo.

    Con 50.000 productos, la comparación difusa palabra-por-palabra
    (difflib.SequenceMatcher, Python puro) hacía que una búsqueda sin filtro
    de modelo tardara ~26s — medido con cProfile. Se usa rapidfuzz (Indel,
    acelerado en C) en su lugar: ~34x más rápido por comparación, verificado
    sin NINGUNA discrepancia de umbral (0.8) contra 335.489 comparaciones
    reales del vocabulario del catálogo (ver commit) — la decisión de
    "coincide" nunca cambia, solo la velocidad. Se mantiene el pre-filtro de
    largo (exacto, no aproximado: ratio >= 0.8 exige min/max >= 0.8/1.2 ≈
    0.667) y la memoización por (palabra_consulta, palabra_catálogo), porque
    la misma palabra del catálogo se repite en cientos de productos.

    `incluir_similitud_global=False` desactiva el componente de similitud de
    caracteres sobre la cadena completa (usado solo por el margen de cortesía
    en buscar()): dos palabras españolas largas y sin relación real pueden
    compartir suficientes letras para colar por ahí (ej. "carburador" vs
    "amortiguador"), mientras que la cobertura por palabra es una señal mucho
    más confiable de que de verdad se está hablando de lo mismo."""
    q = normalizar(consulta)
    if not q:
        return lambda producto: 0.5  # sin consulta, todo vale lo mismo

    palabras_q = _tokens(consulta)
    ratio_cache: dict[tuple[str, str], float] = {}
    global_cache: dict[str, float] = {}

    def puntuador(producto: Producto) -> float:
        codigo = _normalizar_cacheado(producto.default_code)
        nombre = _normalizar_cacheado(producto.name)

        if q == codigo:
            return 1.0
        if q in codigo or codigo in q:
            return 0.95
        if not palabras_q:
            return 0.5

        palabras_n = _tokens_producto_cacheado(producto.default_code, producto.name)

        aciertos = 0.0
        for palabra in palabras_q:
            if palabra in palabras_n:
                aciertos += 1.0
                continue
            # "balatas" contra "balata", "frenos" contra "freno".
            len_p = len(palabra)
            mejor = 0.0
            for otra in palabras_n:
                clave = (palabra, otra)
                r = ratio_cache.get(clave)
                if r is None:
                    if min(len_p, len(otra)) < 0.667 * max(len_p, len(otra)):
                        r = 0.0
                    else:
                        r = Indel.normalized_similarity(palabra, otra)
                    ratio_cache[clave] = r
                if r > mejor:
                    mejor = r
            if mejor >= 0.8:
                aciertos += mejor

        cobertura = aciertos / len(palabras_q)

        # La consulta nombra una pieza y ESTE producto no es esa pieza: el
        # término aparece, pero como complemento ("POLEA CORREA", "TENSOR
        # CORREA" contra "correa"). Se degrada en vez de excluirse: si de
        # verdad no hay ninguna correa, el complemento todavía puede aparecer
        # —degradado— en lugar de dejar al cliente sin nada. Con correas
        # reales en stock, estas caen por debajo y no entran a los tres que se
        # muestran. Solo aplica cuando la cabeza del producto es conocida y
        # ninguna palabra de la consulta la nombra, ni exacta ni difusa.
        if not _cabeza_coincide(producto.name, palabras_q):
            cobertura *= PENALIZACION_OTRA_PIEZA

        if not incluir_similitud_global:
            return cobertura
        global_ = global_cache.get(nombre)
        if global_ is None:
            global_ = Indel.normalized_similarity(q, nombre)
            global_cache[nombre] = global_
        return max(cobertura, global_ * 0.7)

    return puntuador


def puntuar(consulta: str, producto: Producto) -> float:
    """0 a 1. Premia la referencia exacta y la cobertura de palabras.

    Para un solo producto — usa `_construir_puntuador` directo si vas a
    puntuar muchos productos contra la misma consulta (evita reconstruir los
    SequenceMatcher en cada llamada, ver su docstring)."""
    return _construir_puntuador(consulta)(producto)


def comprometido(backend: Backend) -> dict[str, int]:
    """Unidades ya comprometidas por pedidos vivos del bot."""
    conteo: dict[str, int] = {}
    for pedido in backend.listar_pedidos():
        if pedido.estado not in ESTADOS_QUE_RESERVAN:
            continue
        for linea in pedido.lineas:
            conteo[linea.default_code] = conteo.get(linea.default_code, 0) + linea.qty
    return conteo


def productos_disponibles(backend: Backend) -> list[Producto]:
    """Catálogo con `disponible` = existencia real menos lo ya vendido por el bot."""
    reservado = comprometido(backend)
    salida = []
    for producto in backend.listar_productos():
        copia = producto.model_copy()
        copia.disponible = max(0, producto.stock_real - reservado.get(producto.default_code, 0))
        salida.append(copia)
    return salida


def parsear_sinonimos(config_str: str) -> list[set[str]]:
    """Convierte 'a,b;c,d' en [{a,b}, {c,d}], todo normalizado."""
    grupos: list[set[str]] = []
    for grupo in (config_str or "").split(";"):
        terminos = {normalizar(t) for t in grupo.split(",") if t.strip()}
        if len(terminos) > 1:
            grupos.append(terminos)
    return grupos


def expandir_sinonimos(consulta: str, grupos: list[set[str]]) -> str:
    """Agrega a la consulta los sinónimos de los términos que aparecen.

    Así 'balatas hyundai' pasa a incluir 'pastilla antiruido hd', que es como
    de verdad están escritos los productos en el catálogo.
    """
    if not grupos:
        return consulta
    presentes = set(normalizar(consulta).split())
    extra: set[str] = set()
    for grupo in grupos:
        if presentes & grupo:
            extra |= grupo - presentes
    if not extra:
        return consulta
    return f"{consulta} {' '.join(sorted(extra))}"


def _coincide_campo(valor_producto: str, filtro: str) -> bool:
    """Match normalizado y tolerante para marca/modelo/categoría. Un filtro
    vacío no filtra; un filtro con valor exige que el producto traiga ese dato
    (si el producto no lo tiene cargado, no puede afirmarse que coincide).

    Tolera errores de tipeo del cliente (ej. "gran vitara" sin la 'd' de
    "grand vitara"): un substring exacto sigue bastando, pero si no lo hay
    se admite también una cercanía alta de texto — si no, un typo hacía caer
    el filtro estricto de vehículo a cero resultados y el bot respondía "no
    tengo" con el producto disponible en el catálogo."""
    f = normalizar(filtro)
    if not f:
        return True
    v = normalizar(valor_producto)
    if not v:
        return False
    if f in v or v in f:
        return True
    # rapidfuzz (Indel, distancia de edición con inserción/borrado) en vez de
    # difflib.SequenceMatcher: ~34x más rápido, verificado sin ninguna
    # discrepancia de umbral (335k comparaciones reales del catálogo, ver
    # commit) — la decisión de "coincide" nunca cambia, solo la velocidad.
    return Indel.normalized_similarity(f, v) >= 0.8


def _modelo_coincide(producto: Producto, filtro: str) -> bool:
    """Filtro de modelo 'anclado al texto', pensado para un catálogo donde el
    vehículo a veces está en la columna `modelo` y a veces solo en el nombre.

    El modelo del cliente vale si:
      1) coincide con la columna `modelo` (con tolerancia a typos, como antes), o
      2) está ESCRITO en el nombre del producto — así funcionan los casos
         multi-modelo ('...VERNA/GYRO', la columna solo trae VERNA) y las filas
         con la columna incompleta, SIN tener que duplicar filas ni perfeccionar
         la columna en 50k productos.

    Deliberadamente NO se trata "sin modelo" como universal: en el catálogo real
    hay piezas de un carro puntual cuyo vehículo solo aparece como código en el
    nombre (R9, MB2000, NPR...) y no en la columna; darlas por universales las
    colaba en búsquedas de otro carro. Ante la duda, se excluye: es lo que evita
    ofrecer la pieza equivocada."""
    filtro = normalizar_modelo_cliente(filtro)
    if not filtro:
        return True

    # 1) Contra la columna: cubre el match exacto y el typo (ej. "gran vitara").
    #    Aquí la tolerancia a typos es segura: compara contra un valor corto y
    #    controlado (la columna modelo), no contra texto libre.
    if _coincide_campo(producto.modelo, filtro):
        return True

    # 2) Contra el nombre: el modelo aparece escrito ahí (multi-modelo con '/',
    #    o columna vacía/incompleta). Se exige match EXACTO de cada token —
    #    SIN tolerancia a typos: verificado contra el catálogo real, permitir
    #    fuzzy palabra-por-palabra contra texto libre es peligroso ("sportage"
    #    vs "soporte" da ratio 0.80, justo el umbral, y "soporte" es una de las
    #    palabras más comunes del catálogo — colaba piezas de CUALQUIER carro
    #    con "soporte" en el nombre como si fueran de Sportage). Se exigen
    #    TODOS los tokens del modelo para que "grand vitara" no lo arrastre un
    #    "grand i10" por compartir "grand".
    # La K es parte del modelo: descartarla como token corto hacía coincidir
    # K-2.7 con cualquier otro vehículo de motor 2.7.
    tokens_modelo = set(filtro.split())
    tokens_nombre = set(normalizar_modelo_cliente(producto.name).split())
    return bool(tokens_modelo) and tokens_modelo <= tokens_nombre


def _categoria_coincide(producto: Producto, filtro: str) -> bool:
    """Mismo problema que _modelo_coincide y misma solución: en catálogos
    reales la columna `categoria` puede venir vacía en TODA la hoja (export
    mínimo del cliente, sin esa columna), mientras el tipo de repuesto sigue
    escrito en el nombre ('INYECTOR GAS...', 'PASTILLAS DE FRENO...'). Si se
    exige solo la columna, una categoría inferida por el modelo (ej.
    'Inyectores') excluye TODO el catálogo aunque haya stock real — el mismo
    falso negativo que ya se corrigió para modelo."""
    if not normalizar(filtro):
        return True
    if _coincide_campo(producto.categoria, filtro):
        return True
    tokens_filtro = set(_tokens(filtro))
    tokens_nombre = set(_tokens(producto.name))
    return bool(tokens_filtro) and tokens_filtro <= tokens_nombre


def _rango_anio(producto: Producto) -> tuple[int, int]:
    """(anio_desde, anio_hasta) del producto: la columna si la trae, si no,
    inferido en vivo del `name` (mismos años que ya escribe/escribiría
    inferir_vehiculo en el sync). (0, 0) si no hay ninguna pista en ningún
    lado."""
    if producto.anio_desde or producto.anio_hasta:
        return (producto.anio_desde, producto.anio_hasta)
    return inferir_anios(producto.name)


def _anio_coincide(producto: Producto, anio: int) -> bool:
    """Como Producto.aplica_para_anio, pero sin depender de que la columna
    anio_desde/anio_hasta esté poblada: si viene vacía, se infiere del nombre
    al momento de buscar — igual que ya hace `_modelo_coincide` con el modelo,
    para no quedar a merced de una columna que puede estar mal cargada o en
    cero. Sin ninguna pista en ningún lado, aplica a cualquier año (mismo
    criterio ya usado cuando el repuesto de verdad no declara año)."""
    if not anio:
        return True
    desde, hasta = _rango_anio(producto)
    if not desde and not hasta:
        return True
    return desde <= anio <= hasta


def _filtrar_por_vehiculo(
    productos: list[Producto], marca: str, modelo: str, categoria: str, anio: int
) -> list[Producto]:
    return [
        p for p in productos
        if _coincide_campo(p.marca, marca)
        and _modelo_coincide(p, modelo)
        and _categoria_coincide(p, categoria)
        and _anio_coincide(p, anio)
    ]


def _familia_pieza(texto: str, grupos: list[set[str]]) -> frozenset[int]:
    """Ids de grupo de sinónimos (ver parsear_sinonimos) presentes en `texto`.

    Los grupos ya curados en NEGOCIO_SINONIMOS agrupan variantes de una MISMA
    pieza (ej. "balata,pastilla,antiruido"), pero grupos distintos son piezas
    de función distinta (ese grupo vs. "refrigerante,liquido,anticongelante").
    Sirve para distinguir "pastillas de freno" de "líquido de frenos": ambos
    comparten la palabra "freno" (pasan el puntaje léxico) pero caen en
    familias de sinónimos distintas."""
    tokens = set(_tokens(texto))
    return frozenset(i for i, grupo in enumerate(grupos) if tokens & grupo)


def buscar(backend: Backend, consulta: str,
           limite: int = MAX_RESULTADOS, *,
           marca: str = "", modelo: str = "", categoria: str = "",
           anio: int = 0,
           grupos_sinonimos: list[set[str]] | None = None,
           consulta_original: str = "") -> tuple[list[Producto], bool]:
    """Devuelve (productos, exacto). `exacto=False` cuando nada superó el
    umbral.

    Los filtros de vehículo (marca/modelo/categoría/año) son keyword opcionales
    y se aplican ANTES de puntuar, sobre todo el catálogo — no sobre el top-N —
    para que con 50.000 referencias un filtro por marca no se pierda porque el
    producto correcto no cayó en los primeros resultados de la búsqueda de texto.

    `grupos_sinonimos`/`consulta_original` habilitan el guard de familia de
    pieza (ver `_familia_pieza`): se pasa la consulta SIN expandir sinónimos
    (expandirla mezclaría las dos familias entre sí)."""
    candidatos = productos_disponibles(backend)
    candidatos = _filtrar_por_vehiculo(candidatos, marca, modelo, categoria, anio)
    # Una referencia o un nombre completo selecciona esa pieza. La cobertura
    # difusa también satura para sus variantes y antes ganaba la de más stock.
    original = normalizar(consulta_original or consulta)
    if original:
        referencias = [p for p in candidatos if _normalizar_cacheado(p.default_code) == original]
        nombres = [p for p in candidatos if _normalizar_cacheado(p.name) == original]
        seleccionados = referencias or nombres
        if seleccionados:
            seleccionados.sort(key=lambda p: -p.disponible)
            return seleccionados[:limite], True

    # Si el tipo pedido existe literalmente como cabeza, no completar la
    # oferta con otra pieza por compartir un complemento: TAPIZADO BAUL no
    # es TAPA BAUL, aunque solo haya dos tapizados. Los sinónimos conservan
    # las cabezas equivalentes (PASTILLA / BALATA / ANTIRUIDO).
    palabras_originales = _tokens(consulta_original or consulta)
    if palabras_originales:
        cabezas = {palabras_originales[0]}
        for grupo in grupos_sinonimos or []:
            if palabras_originales[0] in grupo:
                cabezas.update(grupo)
        if any(_cabeza_cacheada(p.name) in cabezas for p in candidatos):
            candidatos = [p for p in candidatos if _cabeza_coincide(p.name, cabezas)]
    # Con vehículo dado no hay margen de cortesía: o está lo suyo, o arriba se
    # resuelve con la línea propia (GTI) o se le pide otro modelo/año. Ofrecer
    # "lo más parecido" de otro vehículo es justo el cross-model reportado.
    hay_vehiculo = bool(normalizar(modelo)) or bool(anio)

    # Fallo 5 (pastillas de freno → líquido de frenos): si la consulta cae en
    # una familia de pieza conocida, se descartan candidatos cuyo nombre caiga
    # SOLO en familias conocidas que no comparten ninguna con la consulta (ej.
    # "líquido" contra una consulta de "balata"). Se exige intersección, no
    # subconjunto: un candidato puede tocar OTRA familia además de la correcta
    # sin ser descartado — "Balata delantera" también toca el grupo
    # delantero/trasero, y eso no lo vuelve una pieza distinta. Un candidato
    # sin familia detectada (la inmensa mayoría del catálogo real) nunca se
    # descarta por esto — el guard solo actúa cuando ambos lados son
    # inequívocos y no comparten ninguna familia.
    if grupos_sinonimos:
        familia_consulta = _familia_pieza(consulta_original or consulta, grupos_sinonimos)
        if familia_consulta:
            candidatos = [
                p for p in candidatos
                if not _familia_pieza(p.name, grupos_sinonimos)
                or (_familia_pieza(p.name, grupos_sinonimos) & familia_consulta)
            ]

    # También importa el complemento de la pieza: un BOCEL BOMPER no es un
    # BOCEL ESTRIBO; una BOMBA PPAL. no es AUX. Cuando el catálogo cubre todos
    # los términos pedidos, las coincidencias parciales no son alternativas.
    # Cada grupo representa alternativas de un concepto, nunca palabras que
    # el producto deba contener todas a la vez.
    conceptos = []
    for palabra in palabras_originales:
        alternativas = {palabra}
        for grupo in grupos_sinonimos or []:
            if palabra in grupo:
                alternativas.update(grupo)
        conceptos.append(alternativas)
    if conceptos:
        completos = [p for p in candidatos if all(
            alternativas & _tokens_producto_cacheado(p.default_code, p.name)
            for alternativas in conceptos
        )]
        if completos:
            candidatos = completos

    puntuador = _construir_puntuador(consulta)
    puntuados = [(puntuador(p), p) for p in candidatos]
    filtrados = [(s, p) for s, p in puntuados if s >= UMBRAL]
    exacto = bool(filtrados)
    # Fallo 1 (NEUMATICO/GUAYA ofrecidos para un filtro de aceite): antes había
    # aquí un fallback que devolvía "lo más parecido" del catálogo entero
    # cuando nada superaba el umbral, SIN importar qué tan bajo fuera ese
    # puntaje — así aparecían productos sin ninguna relación real con lo
    # pedido. Se reemplaza por un margen angosto de "casi llegó"
    # (UMBRAL_CORTESIA), y SOLO por cobertura de palabras (sin el componente
    # de similitud global de caracteres — ese es justo lo que colaba
    # "carburador weber" contra "amortiguador trasero jetta": palabras
    # totalmente distintas que comparten letras por casualidad). Esto rescata
    # matches reales que la expansión de sinónimos diluyó (agrega varias
    # palabras a la consulta y baja la cobertura aunque el match sea real —
    # ver test_sinonimo_pastilla_encuentra_balata) sin reabrir la puerta a
    # productos sin relación real, que en cobertura de palabras dan 0.
    if not exacto and not hay_vehiculo:
        puntuador_cobertura = _construir_puntuador(consulta, incluir_similitud_global=False)
        cerca = [(puntuador_cobertura(p), p) for _, p in puntuados]
        cerca = [(s, p) for s, p in cerca if s >= UMBRAL_CORTESIA]
        filtrados = sorted(cerca, key=lambda x: x[0], reverse=True)
    filtrados.sort(key=lambda x: (-x[0], -x[1].disponible))
    # Con la misma relevancia, mostrar variantes distintas antes de repetir
    # el mismo nombre por proveedor. En el catálogo real, tres bombas
    # principales de hierro tapaban la auxiliar aun cuando también había.
    # No se promociona un resultado menos relevante ni se elimina proveedor.
    diversos = []
    for _, grupo in groupby(filtrados, key=lambda item: item[0]):
        vistos = set()
        repetidos = []
        for item in grupo:
            nombre = _normalizar_cacheado(item[1].name)
            if nombre in vistos:
                repetidos.append(item)
            else:
                vistos.add(nombre)
                diversos.append(item)
        diversos.extend(repetidos)
    filtrados = diversos
    resultado = [p for _, p in filtrados[:limite]]

    # Si ya hay suficientes productos que SON la pieza pedida, los que solo la
    # nombran de refilón ("POLEA CORREA", "TENSOR CORREA" contra "correa") no
    # se le entregan al modelo. Degradarlos en el puntaje no basta: la regla de
    # "máximo tres por mensaje" vive en el prompt, y el modelo ya demostró en
    # vivo que elige mal cuáles — le ofreció al cliente un tensor y una polea
    # como si fueran opciones de correa.
    #
    # El corte es MIN_PIEZAS_CORRECTAS, no "si hay al menos una": la cabeza es
    # una heurística y en este catálogo falla a veces (las pastillas de freno
    # están cargadas como "ANTIRUIDO ... PASTILLA", cabeza "antiruido"). Con
    # pocos aciertos de cabeza puede ser la heurística fallando, no el
    # catálogo, y ahí se prefiere mostrar de más antes que esconder lo que sí
    # existe. Los sinónimos ya cubren ese caso concreto (ver NEGOCIO_SINONIMOS).
    palabras_q = _tokens(consulta)
    if palabras_q:
        correctos = [p for p in resultado if _cabeza_coincide(p.name, palabras_q)]
        if len(correctos) >= MIN_PIEZAS_CORRECTAS:
            return correctos, exacto
    return resultado, exacto


def es_marca_propia(producto: Producto) -> bool:
    """True si el campo `marca` del producto incluye la línea propia del
    negocio (ver MARCA_PROPIA). Nunca mira el nombre — solo el campo real.
    `marca` puede traer varias etiquetas separadas por coma (Odoo puede
    resolver más de un tag a la vez, ej. "GTI, IDEAL" — ver x_marca_texto),
    así que se compara por etiqueta, no por el campo completo."""
    objetivo = normalizar(MARCA_PROPIA)
    etiquetas = {normalizar(t) for t in producto.marca.split(",")}
    return objetivo in etiquetas


def buscar_marca_propia(
    backend: Backend, *, modelo: str = "", categoria: str = "",
    anio: int = 0, limite: int = MAX_RESULTADOS,
    pista_pieza: str = "", grupos_sinonimos: list[set[str]] | None = None,
) -> list[Producto]:
    """Existencias de la línea propia (marca == 'GTI') para el mismo vehículo.
    Sustituto cuando el producto exacto que pidió el cliente no tiene stock.

    Exige saber QUÉ pieza es. El filtro de vehículo por sí solo NO alcanza:
    `categoria` la llena el LLM y es opcional, así que con categoría vacía
    "balatas del Versa" sin stock devolvía CUALQUIER producto de línea propia
    para el Versa — una batería, por ejemplo. El guard de familia de pieza
    que ya protege a `buscar()` (ver Fallo 5) no llegaba hasta esta rama.

    Sin ninguna señal de pieza —ni `categoria` ni una familia reconocible en
    `pista_pieza`— devuelve vacío a propósito: ofrecer otra pieza es peor que
    decir que no hay. Arriba, `_consultar_stock` usa como pista el nombre del
    producto agotado que el cliente sí pidió, que es la señal más confiable de
    qué pieza quiere (ver ahí)."""
    familia = (
        _familia_pieza(pista_pieza, grupos_sinonimos) if grupos_sinonimos else frozenset()
    )
    hay_categoria = bool(normalizar(categoria))
    if not hay_categoria and not familia:
        return []

    candidatos = [
        p for p in productos_disponibles(backend)
        if es_marca_propia(p) and p.disponible > 0
    ]
    candidatos = _filtrar_por_vehiculo(candidatos, "", modelo, categoria, anio)

    if familia:
        if hay_categoria:
            # La categoría ya acotó la pieza: misma semántica lenient que
            # buscar() — solo se descarta el candidato cuya familia es
            # conocida Y no comparte ninguna con la pedida (un "KIT DE
            # FRENOS" sin familia detectable no se cae por esto).
            candidatos = [
                p for p in candidatos
                if not (f := _familia_pieza(p.name, grupos_sinonimos)) or (f & familia)
            ]
        else:
            # La familia es la ÚNICA señal y acá no hay puntaje léxico que
            # respalde nada: se exige que el candidato SEA de esa familia. No
            # basta con que no la contradiga, que es justo por donde se colaba
            # la batería contra una consulta de balatas.
            candidatos = [
                p for p in candidatos
                if _familia_pieza(p.name, grupos_sinonimos) & familia
            ]

    return candidatos[:limite]


def buscar_uno(backend: Backend, referencia: str) -> Producto | None:
    objetivo = normalizar(referencia)
    for producto in productos_disponibles(backend):
        if normalizar(producto.default_code) == objetivo:
            return producto
    return None


# --- herramienta -------------------------------------------------------------


class EntradaConsultarStock(BaseModel):
    consulta: str = Field(
        default="",
        description=(
            "Qué busca el cliente, en sus palabras: 'balatas del Versa', "
            "'líquido de frenos', 'BAL-NV-01'. Vacío solo si pide ver qué hay "
            "o si solo filtra por vehículo."
        ),
    )
    marca: str = Field(
        default="",
        description=(
            "NO es la marca del vehículo (Nissan, Kia, Hyundai...) — este "
            "negocio solo vende para esas marcas, filtrar por eso no sirve de "
            "nada. Es una ETIQUETA/calidad interna del producto (ej. 'IDEAL'), "
            "úsala solo si el cliente la menciona explícitamente por ese "
            "nombre EN ESTE MENSAJE. Nunca la reutilices de un turno anterior "
            "por tu cuenta: si el cliente pregunta de nuevo por el mismo "
            "repuesto sin repetir la marca, este campo va vacío, para que se "
            "muestren TODAS las referencias que existan (línea propia y "
            "cualquier otro proveedor) con stock. Para el vehículo del "
            "cliente usa 'modelo' y 'anio'."
        ),
    )
    revalidar: bool = Field(
        default=False,
        description=(
            "True cuando el cliente pide confirmar o volver a revisar el "
            "stock de algo que ya se le mostró antes en esta conversación "
            "(ej. 'revisa otra vez', 'ya llegó?', 'sigue disponible?', "
            "'confírmame stock'). Fuerza una lectura fresca del inventario "
            "en vez de usar el dato en caché, para que el número sea el de "
            "ahora mismo, no el de hace unos segundos."
        ),
    )
    modelo: str = Field(
        default="",
        description="Modelo del vehículo si el cliente lo dio: 'Soul', 'Tucson', 'Versa'.",
    )
    categoria: str = Field(
        default="",
        description="Tipo de repuesto si aplica: 'Frenos', 'Filtros', 'Suspensión'.",
    )
    anio: int = Field(
        default=0,
        description="Año del vehículo si el cliente lo dio (ej. 2016). 0 si no lo dijo.",
    )


def _consultar_stock(entrada: EntradaConsultarStock, ctx: Contexto, *, para_cliente: bool = False) -> str:
    # Revalidación: el cliente quiere el dato de ahora mismo, no el que quedó
    # en caché hace hasta 45s (ver BackendSheets._ttl) — se lee fresco antes
    # de buscar.
    if entrada.revalidar:
        ctx.backend.refrescar_cache()

    grupos = parsear_sinonimos(ctx.config.negocio_sinonimos)
    consulta = expandir_sinonimos(entrada.consulta, grupos)
    ctx.registro.emitir_de_cliente(
        TipoEvento.PRODUCTO_BUSCADO,
        ctx.cliente,
        actor="cliente",
        metadata={
            "consulta": entrada.consulta,
            "marca": entrada.marca,
            "modelo": entrada.modelo,
            "categoria": entrada.categoria,
            "anio": entrada.anio,
        },
    )
    encontrados, exacto = buscar(
        ctx.backend, consulta,
        marca=entrada.marca, modelo=entrada.modelo,
        categoria=entrada.categoria, anio=entrada.anio,
        grupos_sinonimos=grupos, consulta_original=entrada.consulta,
    )
    # Fase 5: nunca se revela cuánto hay. Si no hay existencias, el producto
    # simplemente no aparece — no se dice "AGOTADO" con el dato de que sí
    # existe la referencia pero en 0. Pero antes de descartarlos: los que SÍ
    # matchearon la consulta y están en cero dicen QUÉ pieza pidió el cliente,
    # que es la pista más confiable para sustituir (mejor que el texto crudo:
    # el mayorista pide por referencia, "BAT-AVEO-01", y esa cadena no se
    # parece en nada al nombre del equivalente de línea propia).
    agotados = [p for p in encontrados if p.disponible <= 0]
    encontrados = [p for p in encontrados if p.disponible > 0]

    # Sustitución por línea propia (Bug 1): si el cliente ya dio su vehículo y no
    # hay stock del producto exacto, se ofrece SOLO el equivalente de marca
    # propia (GTI) para ese mismo modelo/año — nunca algo de otro carro.
    # El vehículo NO alcanza como filtro: sin señal de qué pieza es, esto
    # ofrecía cualquier producto GTI de ese carro (una batería contra una
    # consulta de balatas). buscar_marca_propia exige categoría o familia de
    # pieza, y se abstiene si no tiene ninguna de las dos — ver su docstring.
    hay_vehiculo = bool(entrada.modelo) or bool(entrada.anio)
    sustituto = False
    if not encontrados and hay_vehiculo:
        encontrados = buscar_marca_propia(
            ctx.backend, modelo=entrada.modelo,
            categoria=entrada.categoria or (agotados[0].categoria if agotados else ""),
            anio=entrada.anio,
            pista_pieza=agotados[0].name if agotados else entrada.consulta,
            grupos_sinonimos=grupos,
        )
        sustituto = bool(encontrados)

    if not encontrados:
        ctx.registro.emitir_de_cliente(
            TipoEvento.PRODUCTO_SIN_RESULTADO,
            ctx.cliente,
            actor="ia",
            metadata={
                "consulta": entrada.consulta,
                "modelo": entrada.modelo,
                "anio": entrada.anio,
                # Una búsqueda sin resultado con vehículo dado es la señal más
                # valiosa del canal: demanda real que el inventario no cubre.
                "con_vehiculo": hay_vehiculo,
            },
        )
        if hay_vehiculo:
            veh = " ".join(
                t for t in (entrada.modelo, str(entrada.anio) if entrada.anio else "") if t
            )
            return (
                f"No tengo esa pieza para {veh} en este momento, ni en nuestra "
                "línea propia. ¿Quieres que revise otro modelo o año?"
            )
        return "No hay existencias de eso ahora mismo."

    ctx.registro.emitir_de_cliente(
        TipoEvento.SUSTITUCION_OFRECIDA if sustituto else TipoEvento.PRODUCTO_ENCONTRADO,
        ctx.cliente,
        actor="ia",
        metadata={
            "consulta": entrada.consulta,
            "referencias": [p.default_code for p in encontrados],
            "exacto": exacto,
        },
    )

    # La gran mayoría de productos no tiene año cargado (aplica a cualquiera:
    # anio_desde=anio_hasta=0) — pedirlo siempre por adelantado es fricción
    # de más. Solo hace falta cuando el MISMO repuesto tiene variantes reales
    # por año (rangos distintos entre los resultados): ahí sí hay que saber
    # cuál le sirve al cliente antes de ofrecerle cualquiera.
    if entrada.anio == 0 and entrada.modelo and not sustituto:
        rangos = {
            r for p in encontrados if (r := _rango_anio(p)) != (0, 0)
        }
        if len(rangos) > 1:
            opciones = ", ".join(
                str(d) if d == h else f"{d}-{h}" for d, h in sorted(rangos)
            )
            return (
                f"Para {entrada.modelo} este repuesto viene en versiones distintas según "
                f"el año ({opciones}). ¿De qué año es el vehículo?"
            )

    moneda = ctx.config.moneda
    # Precio especial: el cliente puede tener un ajuste en sus condiciones
    # comerciales. Se consulta una sola vez y se aplica al precio de lista, para
    # que el catálogo muestre lo mismo que después cobra el carrito.
    id_cliente = getattr(ctx.cliente, "id_cliente", "") or ""
    cond = ctx.backend.obtener_condiciones(id_cliente) if id_cliente else None

    lineas = []
    for p in encontrados:
        precio = precio_para(p.list_price, cond)
        linea = f"{p.name} (ref {p.default_code}): {moneda}{precio:,.0f}, disponible"
        # Cuando el mismo repuesto viene de varias marcas a la vez (línea
        # propia y otras, todas con stock), se etiqueta cuál es la propia —
        # no solo en el caso de sustitución de emergencia — para que el
        # cliente elija con esa información, no adivinando por el precio.
        if es_marca_propia(p):
            linea += " — línea propia"
        if p.imagen_url:
            linea += f" — foto: {p.imagen_url}"
        lineas.append(linea)

    # Sustituto de marca propia: hay que decirlo claro, no presentarlo como el
    # producto exacto que pidió el cliente.
    if sustituto:
        cabeza = (
            "No tengo el que pediste exacto, pero de nuestra línea propia, para "
            "ese mismo vehículo, tengo:\n"
        )
        return cabeza + "\n".join(lineas)

    # Cuando no hubo match real, avisar al modelo para que no lo presente como
    # si fuera justo lo que pidió el cliente.
    if (entrada.consulta or entrada.marca or entrada.modelo) and not exacto:
        pedido_txt = entrada.consulta or " ".join(
            t for t in (entrada.marca, entrada.modelo, entrada.categoria) if t
        )
        cabeza = (
            f"No encontré algo exacto para «{pedido_txt}». "
            "Lo más parecido que hay (dilo así, no como coincidencia segura):\n"
        )
        return cabeza + "\n".join(lineas)

    if para_cliente:
        oferta = "Tengo " + "; ".join(lineas[:3]) + "."
        if len(lineas) == 1:
            return oferta + " ¿Cuántas unidades necesita?"
        if len(lineas) > 3:
            mas = len(lineas) - 3
            return oferta + (" Hay otra opción. ¿Quiere verla?" if mas == 1
                             else f" Hay {mas} opciones más. ¿Quiere verlas?")
        return oferta + " ¿Cuál le sirve?"
    return "\n".join(lineas)


def herramientas() -> list[Herramienta]:
    return [
        Herramienta(
            nombre="consultar_stock",
            descripcion=(
                "Busca en el inventario y devuelve nombre, referencia, precio (ya con "
                "el precio especial del cliente si tiene) y la foto del producto si "
                "existe. Puedes filtrar por 'modelo', 'categoria' y/o 'anio' del "
                "vehículo cuando el cliente los mencione — 'marca' NO es la marca del "
                "vehículo, no la uses para eso (ver su descripción). Úsala siempre que "
                "pregunten por un producto, un precio o si hay existencias. Pasa lo "
                "que el cliente pidió tal cual. Cuando el mismo repuesto tiene varias "
                "referencias con stock (línea propia y de otros proveedores), la "
                "herramienta las devuelve TODAS: muéstraselas todas al cliente, nunca "
                "elijas o resumas a una sola. Marca 'revalidar' en true si el cliente "
                "pide confirmar stock de algo ya mostrado antes."
            ),
            esquema=EntradaConsultarStock,
            ejecutar=_consultar_stock,
        )
    ]
