"""Todas las herramientas que la IA puede usar, en un solo sitio."""

from __future__ import annotations

from . import carrito, catalogo, envios, pedidos, recomendaciones
from .registro import Contexto, Herramienta


def todas() -> list[Herramienta]:
    return [
        *catalogo.herramientas(),
        *carrito.herramientas(),
        *recomendaciones.herramientas(),
        *pedidos.herramientas(),
        *envios.herramientas(),
    ]


__all__ = ["Contexto", "Herramienta", "todas"]
