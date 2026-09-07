"""Inferencia ligera de modelo y año del vehículo desde el NOMBRE del producto.

El Odoo del cliente (plan gratuito) no tiene campos de modelo ni de año, así que
se extraen del texto del nombre con reglas simples: una lista de modelos
conocidos y una búsqueda de años de 4 dígitos. **Sin IA, sin costo por
producto** — corre una vez al sincronizar cada referencia, no en cada búsqueda.
Lo que no se pueda inferir queda vacío y el filtro por vehículo simplemente no
aplica para ese producto (no se inventa un dato que no está).

MODELOS_VEHICULO se armó analizando el catálogo real (15.712 referencias): el
negocio NO es solo Hyundai/Kia — vende repuestos multimarca, y un primer corte
que solo cubría Hyundai/Kia dejaba sin modelo inferido a dos tercios del
catálogo (Aveo, Sandero, Spark, camiones NPR... nunca calzaban), lo que hacía
fallar cualquier búsqueda por vehículo para esas referencias aunque sí hubiera
stock. Ver /admin/modelos-candidatos para volver a auditar la cobertura si el
catálogo cambia de proveedor/marca."""

from __future__ import annotations

import re
import unicodedata


def _norm(texto: str) -> str:
    limpio = unicodedata.normalize("NFD", str(texto or "").lower())
    limpio = "".join(c for c in limpio if unicodedata.category(c) != "Mn")
    limpio = re.sub(r"[-‐‑–—/]", " ", limpio)
    return " ".join(limpio.split())


def normalizar_modelo_cliente(texto: str) -> str:
    """Variantes de escritura comprobadas contra nombres del catálogo."""
    n = _norm(texto)
    n = re.sub(r"\bk\s*(2\.7|3\.0)\b", r"k \1", n)
    return re.sub(r"\bwingo\b", "twingo", n)


# Modelos de vehículo conocidos, multimarca. Se comparan normalizados; los de
# varias palabras se detectan primero para que "GRAND I10" gane sobre "I10" y
# "SANTA FE" no se pierda. Ampliable a mano (o auditar de nuevo con
# /admin/modelos-candidatos si cambia el catálogo).
MODELOS_VEHICULO: tuple[str, ...] = (
    # Hyundai
    "grand i10", "santa fe", "santafe", "grand starex", "new accent",
    "accent", "atos", "eon", "i10", "i25", "i30", "verna", "elantra",
    "sonata", "tucson", "creta", "venue", "kona", "starex", "h1", "h100",
    "hd65", "hd78", "county", "galloper", "terracan", "getz", "matrix",
    "veloster", "azera", "porter", "excel", "sportage", "veracruz",
    # Kia
    "picanto", "morning", "new rio", "rio", "stonic", "cerato", "forte",
    "soul", "sorento", "carens", "carnival", "sedona", "k2500", "k2700",
    "k3", "k5", "pregio", "frontier", "mohave", "niro", "seltos", "spectra",
    "shuma", "besta", "soluto", "k 2.7", "k 3.0",
    # Chevrolet (y Daewoo, mismo linaje de modelos en Colombia)
    "grand vitara", "aveo", "spark", "optra", "corsa", "luv", "sail",
    "onix", "matiz", "cobalt", "sonic", "cruze", "tracker", "captiva",
    "trooper", "lanos", "cielo", "joy", "n300", "n200",
    # Camiones Chevrolet/Isuzu (misma nomenclatura NPR/NKR/NQR/NHR/FRR/NNR)
    "npr", "nkr", "nqr", "nhr", "frr", "nnr", "d max",
    # Renault
    "sandero", "logan", "duster", "oroch", "clio", "megane", "symbol",
    "twingo", "koleos", "kangoo", "stepway", "scenic", "trafic", "captur",
    "master", "kwid",
    # Suzuki
    "vitara", "swift", "esteem", "alto", "tico",
    # Nissan
    "pulsar", "versa", "qashqai", "sentra", "tiida", "march", "np300",
    "pathfinder",
    # Toyota
    "hilux", "prado", "vigo",
    # Mazda
    "m323", "m626", "cx5",
    # Ford
    "fiesta",
    # Camiones Hino
    "hino", "dutro",
)

# Se ordenan por longitud (en palabras) descendente: los nombres compuestos
# tienen prioridad sobre los que serían un prefijo suyo.
_MODELOS_ORDENADOS = sorted(MODELOS_VEHICULO, key=lambda m: -len(m))

_ANIO_RE = re.compile(r"\b(19|20)\d{2}\b")


def inferir_modelo(nombre: str) -> str:
    """Devuelve el modelo reconocido en el nombre (en mayúsculas) o ''."""
    n = f" {normalizar_modelo_cliente(nombre)} "
    for modelo in _MODELOS_ORDENADOS:
        if f" {modelo} " in n or re.search(rf"\b{re.escape(modelo)}\b", n):
            return modelo.upper().replace("K ", "K-")
    return ""


def inferir_anios(nombre: str) -> tuple[int, int]:
    """Devuelve (anio_desde, anio_hasta). Si hay un solo año, desde==hasta.
    Si no hay ninguno, (0, 0). Solo cuenta 19xx/20xx para no confundir con
    números de parte."""
    anios = [int(m.group()) for m in _ANIO_RE.finditer(nombre or "")]
    if not anios:
        return (0, 0)
    return (min(anios), max(anios))


def inferir_vehiculo(nombre: str) -> tuple[str, int, int]:
    """(modelo, anio_desde, anio_hasta) inferidos del nombre del producto."""
    modelo = inferir_modelo(nombre)
    desde, hasta = inferir_anios(nombre)
    return (modelo, desde, hasta)
