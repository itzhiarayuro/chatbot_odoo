"""Las 3 bodegas reales del negocio y a cuál le toca cada pedido.

Sin geocoding real (pagar la API de Google para convertir una dirección de
texto en coordenadas está fuera de alcance, igual que ya se documentó para el
enlace de Maps en `v4/DECISIONES.md`) la asignación es por **coincidencia de
ciudad/región en el texto**, no por distancia real en kilómetros. Es una
aproximación honesta, no una promesa de precisión geográfica — si el usuario
manda un cliente con condiciones comerciales ya cargadas, su `bodega_asignada`
en `Condiciones_Comerciales` siempre gana sobre esta heurística.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass


@dataclass
class Bodega:
    id_bodega: str
    nombre: str
    direccion: str
    telefono: str
    # Palabras que, si aparecen en la dirección/ciudad del cliente, apuntan a esta bodega.
    claves: tuple[str, ...]


BODEGAS: list[Bodega] = [
    Bodega(
        id_bodega="MED",
        nombre="Girardota (Sede Principal / Medellín)",
        direccion=(
            "Autopista Norte Kilómetro 21, Centro Logístico Industrial del "
            "Norte (CLIN), Bodega 112"
        ),
        telefono="(604) 374 00 22",
        claves=("girardota", "medellin", "antioquia", "clin"),
    ),
    Bodega(
        id_bodega="BOG",
        nombre="Bogotá (Centro de Distribución Mayorista / HUB)",
        direccion="Carrera 40 #21-23, Sector Corferias",
        telefono="(601) 744 07 00",
        claves=("bogota", "corferias", "cundinamarca", "bta"),
    ),
    Bodega(
        id_bodega="CAL",
        nombre="Cali",
        direccion="Carrera 17 #22–34, Local 105",
        telefono="",
        claves=("cali", "valle del cauca", "valle"),
    ),
]

BODEGA_POR_DEFECTO = BODEGAS[1]  # Bogotá: la más central para el resto del país


def _normalizar(texto: str) -> str:
    limpio = unicodedata.normalize("NFD", str(texto or "").lower())
    return "".join(c for c in limpio if unicodedata.category(c) != "Mn")


def resolver_bodega(direccion_o_ciudad: str) -> Bodega:
    """Heurística por texto — ver el docstring del módulo para las limitaciones."""
    texto = _normalizar(direccion_o_ciudad)
    if not texto:
        return BODEGA_POR_DEFECTO
    for bodega in BODEGAS:
        if any(clave in texto for clave in bodega.claves):
            return bodega
    return BODEGA_POR_DEFECTO


def obtener_bodega(id_bodega: str) -> Bodega | None:
    return next((b for b in BODEGAS if b.id_bodega == id_bodega), None)
