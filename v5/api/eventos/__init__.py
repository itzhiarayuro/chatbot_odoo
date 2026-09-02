"""Trazabilidad del canal comercial: qué pasó, cuándo, con quién y por qué.

Acá se materializa el switch `EVENTOS` (memoria|firestore), igual que
`BACKEND` en `backends/__init__.py`.

Si el almacén configurado no se puede construir (falta el proyecto de GCP, la
librería no está instalada), se cae a memoria y se sigue: quedarse sin
analítica es un problema, quedarse sin bot es otro mucho peor.
"""

from __future__ import annotations

import logging

from ..config import Config, obtener_config
from .almacenes.base import AlmacenEventos
from .almacenes.memoria import AlmacenMemoria
from .modelos import Atribucion, Evento, TipoAtribucion, TipoEvento
from .registro import RegistroEventos, recortar

log = logging.getLogger(__name__)

_instancia: RegistroEventos | None = None


def construir_almacen_eventos(config: Config | None = None) -> AlmacenEventos:
    config = config or obtener_config()

    if config.eventos in ("memoria", "simulado") or config.modo_simulado:
        return AlmacenMemoria()

    if config.eventos == "firestore":
        try:
            from .almacenes.firestore import AlmacenFirestore

            return AlmacenFirestore(proyecto=config.google_cloud_project)
        except Exception:
            log.error(
                "No se pudo construir el almacén de eventos en Firestore; "
                "se sigue en memoria (no habrá trazabilidad persistente)",
                exc_info=True,
            )
            return AlmacenMemoria()

    log.error("EVENTOS desconocido: %s — se sigue en memoria", config.eventos)
    return AlmacenMemoria()


def obtener_registro_eventos(recargar: bool = False) -> RegistroEventos:
    global _instancia
    if _instancia is None or recargar:
        _instancia = RegistroEventos(construir_almacen_eventos())
        log.info("Almacén de eventos activo: %s", _instancia.nombre)
    return _instancia


def fijar_registro_eventos(registro: RegistroEventos | None) -> None:
    """Inyección para tests y demo local."""
    global _instancia
    _instancia = registro


__all__ = [
    "Atribucion",
    "Evento",
    "TipoAtribucion",
    "TipoEvento",
    "RegistroEventos",
    "AlmacenEventos",
    "AlmacenMemoria",
    "construir_almacen_eventos",
    "obtener_registro_eventos",
    "fijar_registro_eventos",
    "recortar",
]
