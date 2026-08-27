"""Catálogo: existencias reales y búsqueda que de verdad busca.

En v2 esta herramienta recibía una consulta y devolvía el catálogo completo,
ignorándola. Por eso el bot contestaba "no tengo más balatas" justo después de
recibir una lista con filtros y bujías: el modelo tenía que filtrar de cabeza y
se equivocaba. Acá se filtra donde se debe filtrar.
"""

from __future__ import annotations

import unicodedata
from difflib import SequenceMatcher

from pydantic import BaseModel, Field

from ..backends.base import Backend
from ..modelos import ESTADOS_QUE_RESERVAN, Producto
from ..precios import precio_para
from .registro import Contexto, Herramienta

# Por debajo de esto no es un resultado, es ruido.
UMBRAL = 0.34
MAX_RESULTADOS = 5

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


def puntuar(consulta: str, producto: Producto) -> float:
    """0 a 1. Premia la referencia exacta y la cobertura de palabras."""
    q = normalizar(consulta)
    if not q:
        return 0.5  # sin consulta, todo vale lo mismo

    codigo = normalizar(producto.default_code)
    nombre = normalizar(producto.name)

    if q == codigo:
        return 1.0
    if q in codigo or codigo in q:
        return 0.95

    palabras_q = _tokens(consulta)
    if not palabras_q:
        return 0.5

    palabras_n = set(_tokens(producto.name)) | set(_tokens(producto.default_code))

    aciertos = 0.0
    for palabra in palabras_q:
        if palabra in palabras_n:
            aciertos += 1.0
            continue
        # "balatas" contra "balata", "frenos" contra "freno".
        mejor = max(
            (SequenceMatcher(None, palabra, otra).ratio() for otra in palabras_n),
            default=0.0,
        )
        if mejor >= 0.8:
            aciertos += mejor

    cobertura = aciertos / len(palabras_q)
    global_ = SequenceMatcher(None, q, nombre).ratio()
    return max(cobertura, global_ * 0.7)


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
    (si el producto no lo tiene cargado, no puede afirmarse que coincide)."""
    f = normalizar(filtro)
    if not f:
        return True
    v = normalizar(valor_producto)
    if not v:
        return False
    return f in v or v in f


def _filtrar_por_vehiculo(
    productos: list[Producto], marca: str, modelo: str, categoria: str, anio: int
) -> list[Producto]:
    return [
        p for p in productos
        if _coincide_campo(p.marca, marca)
        and _coincide_campo(p.modelo, modelo)
        and _coincide_campo(p.categoria, categoria)
        and p.aplica_para_anio(anio)
    ]


def buscar(backend: Backend, consulta: str,
           limite: int = MAX_RESULTADOS, *,
           marca: str = "", modelo: str = "", categoria: str = "",
           anio: int = 0) -> tuple[list[Producto], bool]:
    """Devuelve (productos, exacto). `exacto=False` cuando nada superó el
    umbral y se está devolviendo lo más parecido como cortesía — el bot debe
    decirlo con honestidad en vez de presentarlo como coincidencia segura.

    Los filtros de vehículo (marca/modelo/categoría/año) son keyword opcionales
    y se aplican ANTES de puntuar, sobre todo el catálogo — no sobre el top-N —
    para que con 50.000 referencias un filtro por marca no se pierda porque el
    producto correcto no cayó en los primeros resultados de la búsqueda de texto."""
    candidatos = productos_disponibles(backend)
    candidatos = _filtrar_por_vehiculo(candidatos, marca, modelo, categoria, anio)
    puntuados = [(puntuar(consulta, p), p) for p in candidatos]
    filtrados = [(s, p) for s, p in puntuados if s >= UMBRAL]
    exacto = bool(filtrados)
    # El fallback "lo más parecido" es cortesía SOLO en búsqueda por texto sin
    # vehículo. Si el cliente ya dio su carro (modelo/año), no se le ofrece algo
    # de otro vehículo: o está lo suyo, o arriba se resuelve con la línea propia
    # (GTI) o se le pide otro modelo/año. Ese cross-model era el bug reportado.
    hay_vehiculo = bool(normalizar(modelo)) or bool(anio)
    if not filtrados and not hay_vehiculo:
        filtrados = sorted(puntuados, key=lambda x: x[0], reverse=True)[:3]
    filtrados.sort(key=lambda x: (-x[0], -x[1].disponible))
    return [p for _, p in filtrados[:limite]], exacto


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
) -> list[Producto]:
    """Existencias de la línea propia (marca == 'GTI') para el mismo vehículo.
    Sustituto cuando el producto exacto que pidió el cliente no tiene stock."""
    candidatos = [
        p for p in productos_disponibles(backend)
        if es_marca_propia(p) and p.disponible > 0
    ]
    candidatos = _filtrar_por_vehiculo(candidatos, "", modelo, categoria, anio)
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
            "nombre. Para el vehículo del cliente usa 'modelo' y 'anio'."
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


def _consultar_stock(entrada: EntradaConsultarStock, ctx: Contexto) -> str:
    grupos = parsear_sinonimos(ctx.config.negocio_sinonimos)
    consulta = expandir_sinonimos(entrada.consulta, grupos)
    encontrados, exacto = buscar(
        ctx.backend, consulta,
        marca=entrada.marca, modelo=entrada.modelo,
        categoria=entrada.categoria, anio=entrada.anio,
    )
    # Fase 5: nunca se revela cuánto hay. Si no hay existencias, el producto
    # simplemente no aparece — no se dice "AGOTADO" con el dato de que sí
    # existe la referencia pero en 0.
    encontrados = [p for p in encontrados if p.disponible > 0]

    # Sustitución por línea propia (Bug 1): si el cliente ya dio su vehículo y no
    # hay stock del producto exacto, se ofrece SOLO el equivalente de marca
    # propia (GTI) para ese mismo modelo/año — nunca algo de otro carro.
    hay_vehiculo = bool(entrada.modelo) or bool(entrada.anio)
    sustituto = False
    if not encontrados and hay_vehiculo:
        encontrados = buscar_marca_propia(
            ctx.backend, modelo=entrada.modelo,
            categoria=entrada.categoria, anio=entrada.anio,
        )
        sustituto = bool(encontrados)

    if not encontrados:
        if hay_vehiculo:
            veh = " ".join(
                t for t in (entrada.modelo, str(entrada.anio) if entrada.anio else "") if t
            )
            return (
                f"No tengo esa pieza para {veh} en este momento, ni en nuestra "
                "línea propia. ¿Quieres que revise otro modelo o año?"
            )
        return "No hay existencias de eso ahora mismo."

    # La gran mayoría de productos no tiene año cargado (aplica a cualquiera:
    # anio_desde=anio_hasta=0) — pedirlo siempre por adelantado es fricción
    # de más. Solo hace falta cuando el MISMO repuesto tiene variantes reales
    # por año (rangos distintos entre los resultados): ahí sí hay que saber
    # cuál le sirve al cliente antes de ofrecerle cualquiera.
    if entrada.anio == 0 and entrada.modelo and not sustituto:
        rangos = {
            (p.anio_desde, p.anio_hasta) for p in encontrados
            if p.anio_desde or p.anio_hasta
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
        linea = f"{p.name} (ref {p.default_code}): {moneda}{precio:g}, disponible"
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
                "que el cliente pidió tal cual."
            ),
            esquema=EntradaConsultarStock,
            ejecutar=_consultar_stock,
        )
    ]
