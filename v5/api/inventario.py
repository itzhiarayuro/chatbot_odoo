"""Inferencia ligera de modelo y año del vehículo desde el NOMBRE del producto.

El Odoo del cliente (plan gratuito) no tiene campos de modelo ni de año, así que
se extraen del texto del nombre con reglas simples: una lista de modelos
conocidos Hyundai/Kia y una búsqueda de años de 4 dígitos. **Sin IA, sin costo
por producto** — corre una vez al sincronizar cada referencia, no en cada
búsqueda. Lo que no se pueda inferir queda vacío y el filtro por vehículo
simplemente no aplica para ese producto (no se inventa un dato que no está).
"""

from __future__ import annotations

import re
import unicodedata


def _norm(texto: str) -> str:
    limpio = unicodedata.normalize("NFD", str(texto or "").lower())
    limpio = "".join(c for c in limpio if unicodedata.category(c) != "Mn")
    return " ".join(limpio.replace("-", " ").replace("/", " ").split())


# Modelos de vehículo conocidos (Hyundai/Kia, que es lo que vende el cliente).
# Se comparan normalizados; los de varias palabras se detectan primero para que
# "GRAND I10" gane sobre "I10" y "SANTA FE" no se pierda. Ampliable a mano.
MODELOS_VEHICULO: tuple[str, ...] = (
    # Hyundai
    "grand i10", "santa fe", "grand starex", "new accent", "accent",
    "atos", "eon", "i10", "i25", "i30", "verna", "elantra", "sonata",
    "tucson", "creta", "venue", "kona", "starex", "h1", "h100", "hd65",
    "hd78", "county", "galloper", "terracan", "getz", "matrix", "veloster",
    "azera", "porter", "excel", "sportage",
    # Kia
    "picanto", "morning", "new rio", "rio", "stonic", "cerato", "forte",
    "soul", "sorento", "carens", "carnival", "sedona", "k2500", "k2700",
    "k3", "k5", "pregio", "frontier", "mohave", "niro", "seltos", "spectra",
    "shuma", "besta",
)

# Se ordenan por longitud (en palabras) descendente: los nombres compuestos
# tienen prioridad sobre los que serían un prefijo suyo.
_MODELOS_ORDENADOS = sorted(MODELOS_VEHICULO, key=lambda m: -len(m))

_ANIO_RE = re.compile(r"\b(19|20)\d{2}\b")


def inferir_modelo(nombre: str) -> str:
    """Devuelve el modelo reconocido en el nombre (en mayúsculas) o ''."""
    n = f" {_norm(nombre)} "
    for modelo in _MODELOS_ORDENADOS:
        if f" {modelo} " in n or re.search(rf"\b{re.escape(modelo)}\b", n):
            return modelo.upper()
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
