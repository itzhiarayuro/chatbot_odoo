"""La fachada que usa `tick.py` para persistir incidentes.

Misma garantía que `eventos/registro.py::RegistroEventos`: un fallo de la
bitácora NUNCA puede tumbar el tick. Detectar y no poder guardar es malo;
que el tick reviente y dejen de correr los siguientes es mucho peor — sería
el propio Vigilante reproduciendo el bug que existe para prevenir."""

from __future__ import annotations

import logging

from .almacenes.base import AlmacenIncidentes
from .modelos import Incidente

log = logging.getLogger(__name__)


class Bitacora:
    def __init__(self, almacen: AlmacenIncidentes) -> None:
        self.almacen = almacen

    @property
    def nombre(self) -> str:
        return self.almacen.nombre

    def registrar(self, incidente: Incidente) -> Incidente | None:
        try:
            return self.almacen.upsert(incidente)
        except Exception:
            log.warning("No se pudo guardar el incidente %s", incidente.clave, exc_info=True)
            return None

    def resolver(self, incidente_id: str) -> Incidente | None:
        try:
            return self.almacen.resolver(incidente_id)
        except Exception:
            log.warning("No se pudo resolver el incidente %s", incidente_id, exc_info=True)
            return None

    def listar_abiertos(self) -> list[Incidente]:
        try:
            return self.almacen.listar_abiertos()
        except Exception:
            log.warning("No se pudieron listar los incidentes abiertos", exc_info=True)
            return []
