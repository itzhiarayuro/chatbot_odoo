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
from .registro import Contexto, Herramienta

# Por debajo de esto no es un resultado, es ruido.
UMBRAL = 0.34
MAX_RESULTADOS = 5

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


def buscar(backend: Backend, consulta: str,
           limite: int = MAX_RESULTADOS) -> tuple[list[Producto], bool]:
    """Devuelve (productos, exacto). `exacto=False` cuando nada superó el
    umbral y se está devolviendo lo más parecido como cortesía — el bot debe
    decirlo con honestidad en vez de presentarlo como coincidencia segura."""
    candidatos = productos_disponibles(backend)
    puntuados = [(puntuar(consulta, p), p) for p in candidatos]
    filtrados = [(s, p) for s, p in puntuados if s >= UMBRAL]
    exacto = bool(filtrados)
    # Sin coincidencias claras se devuelve lo mejor que haya, no el catálogo entero.
    if not filtrados:
        filtrados = sorted(puntuados, key=lambda x: x[0], reverse=True)[:3]
    filtrados.sort(key=lambda x: (-x[0], -x[1].disponible))
    return [p for _, p in filtrados[:limite]], exacto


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
            "'líquido de frenos', 'BAL-NV-01'. Vacío solo si pide ver qué hay."
        ),
    )


def _consultar_stock(entrada: EntradaConsultarStock, ctx: Contexto) -> str:
    grupos = parsear_sinonimos(ctx.config.negocio_sinonimos)
    consulta = expandir_sinonimos(entrada.consulta, grupos)
    encontrados, exacto = buscar(ctx.backend, consulta)
    if not encontrados:
        return "No hay nada en el inventario que se parezca a eso."

    moneda = ctx.config.moneda
    lineas = []
    for p in encontrados:
        estado = f"{p.disponible} disponibles" if p.disponible > 0 else "AGOTADO"
        lineas.append(f"{p.name} (ref {p.default_code}): {moneda}{p.list_price:g}, {estado}")

    # Cuando no hubo match real, avisar al modelo para que no lo presente como
    # si fuera justo lo que pidió el cliente.
    if entrada.consulta and not exacto:
        cabeza = (
            f"No encontré algo exacto para «{entrada.consulta}». "
            "Lo más parecido que hay (dilo así, no como coincidencia segura):\n"
        )
        return cabeza + "\n".join(lineas)

    total = len(productos_disponibles(ctx.backend))
    cola = ""
    if entrada.consulta and total > len(encontrados):
        cola = f"\n(Hay {total} referencias en total; estas son las que coinciden.)"
    return "\n".join(lineas) + cola


def herramientas() -> list[Herramienta]:
    return [
        Herramienta(
            nombre="consultar_stock",
            descripcion=(
                "Busca en el inventario y devuelve nombre, referencia, precio y "
                "unidades disponibles. Úsala siempre que pregunten por un producto, "
                "un precio o si hay existencias. Pasa lo que el cliente pidió tal cual."
            ),
            esquema=EntradaConsultarStock,
            ejecutar=_consultar_stock,
        )
    ]
