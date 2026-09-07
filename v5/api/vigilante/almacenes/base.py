"""El contrato que cualquier almacén de incidentes debe cumplir.

Mismo patrón que `eventos/almacenes/base.py`. Sheets NO es una opción acá por
la misma razón que ahí: escritura frecuente desde un tick, sin nada que
Sheets sepa hacer bien para esto."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .. import modelos as m


class AlmacenIncidentes(ABC):
    nombre: str = "base"

    @abstractmethod
    def upsert(self, incidente: m.Incidente) -> m.Incidente:
        """Crea el incidente si `clave` es nueva; si ya existe uno ABIERTO
        con esa clave, le actualiza `visto_por_ultima_vez` y `metadata` en
        vez de duplicarlo. Devuelve el incidente tal como quedó guardado."""

    @abstractmethod
    def resolver(self, incidente_id: str) -> m.Incidente | None: ...

    @abstractmethod
    def listar_abiertos(self) -> list[m.Incidente]: ...

    @abstractmethod
    def obtener(self, incidente_id: str) -> m.Incidente | None: ...
