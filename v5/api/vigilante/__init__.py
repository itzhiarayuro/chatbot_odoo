"""El Vigilante: detecta incidentes en modo `observa`, sin actuar sobre nada.

Fase 1 del plan (`docs/adr/` cuando se registre la decisión). Reusa
`Config.eventos` para elegir dónde persiste sus incidentes — mismo criterio
que `AlmacenEventos`, para no sumar un segundo interruptor de infraestructura
que nadie va a configurar por separado.

`VIGILANTE_MODO` (Config.vigilante_modo) empieza en "apagado" y NUNCA por
defecto en "auto" — ver `Config` para el porqué. En "apagado" el tick no lee
ni escribe nada; en "observa" detecta y guarda incidentes, sin ejecutar
ninguna acción (la Capa 2 de remediación todavía no existe)."""

from __future__ import annotations

import logging

from ..config import Config, obtener_config
from .almacenes.base import AlmacenIncidentes
from .almacenes.memoria import AlmacenIncidentesMemoria
from .bitacora import Bitacora
from .modelos import EstadoIncidente, Incidente, Regla, Severidad

log = logging.getLogger(__name__)

_instancia: Bitacora | None = None


def construir_almacen_incidentes(config: Config | None = None) -> AlmacenIncidentes:
    config = config or obtener_config()

    if config.eventos in ("memoria", "simulado") or config.modo_simulado:
        return AlmacenIncidentesMemoria()

    if config.eventos == "firestore":
        try:
            from .almacenes.firestore import AlmacenIncidentesFirestore

            return AlmacenIncidentesFirestore(proyecto=config.google_cloud_project)
        except Exception:
            log.error(
                "No se pudo construir el almacén de incidentes en Firestore; "
                "se sigue en memoria (los incidentes no sobreviven un reinicio)",
                exc_info=True,
            )
            return AlmacenIncidentesMemoria()

    log.error("EVENTOS desconocido: %s — bitácora del Vigilante en memoria", config.eventos)
    return AlmacenIncidentesMemoria()


def obtener_bitacora(recargar: bool = False) -> Bitacora:
    global _instancia
    if _instancia is None or recargar:
        _instancia = Bitacora(construir_almacen_incidentes())
        log.info("Bitácora del Vigilante activa: %s", _instancia.nombre)
    return _instancia


def fijar_bitacora(bitacora: Bitacora | None) -> None:
    """Inyección para tests."""
    global _instancia
    _instancia = bitacora


__all__ = [
    "Incidente",
    "Regla",
    "Severidad",
    "EstadoIncidente",
    "Bitacora",
    "AlmacenIncidentes",
    "AlmacenIncidentesMemoria",
    "construir_almacen_incidentes",
    "obtener_bitacora",
    "fijar_bitacora",
]
