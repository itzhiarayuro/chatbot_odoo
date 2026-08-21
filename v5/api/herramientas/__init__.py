"""Todas las herramientas que la IA puede usar, en un solo sitio."""

from __future__ import annotations

from . import carrito, catalogo, clientes, envios, pedidos, perfil, recomendaciones, seguridad
from .registro import Contexto, Herramienta


def todas() -> list[Herramienta]:
    return [
        *clientes.herramientas(),
        *catalogo.herramientas(),
        *carrito.herramientas(),
        *recomendaciones.herramientas(),
        *pedidos.herramientas(),
        *envios.herramientas(),
        *perfil.herramientas(),
        *seguridad.herramientas(),
    ]


__all__ = ["Contexto", "Herramienta", "todas"]
