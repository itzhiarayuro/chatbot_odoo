"""Almacén en memoria: tests y demo local. Se pierde en cada reinicio, igual
que `eventos/almacenes/memoria.py` — por diseño, no es el destino de
producción."""

from __future__ import annotations

from ..modelos import EstadoIncidente, Incidente
from .base import AlmacenIncidentes


class AlmacenIncidentesMemoria(AlmacenIncidentes):
    nombre = "memoria"

    def __init__(self) -> None:
        self._por_clave: dict[str, Incidente] = {}
        self._por_id: dict[str, Incidente] = {}

    def upsert(self, incidente: Incidente) -> Incidente:
        existente = self._por_clave.get(incidente.clave)
        if existente and existente.estado == EstadoIncidente.ABIERTO:
            existente.visto_por_ultima_vez = incidente.visto_por_ultima_vez
            existente.metadata = incidente.metadata
            existente.detalle = incidente.detalle
            return existente
        self._por_clave[incidente.clave] = incidente
        self._por_id[incidente.incidente_id] = incidente
        return incidente

    def resolver(self, incidente_id: str) -> Incidente | None:
        incidente = self._por_id.get(incidente_id)
        if not incidente:
            return None
        incidente.estado = EstadoIncidente.RESUELTO
        return incidente

    def listar_abiertos(self) -> list[Incidente]:
        return [i for i in self._por_id.values() if i.estado == EstadoIncidente.ABIERTO]

    def obtener(self, incidente_id: str) -> Incidente | None:
        return self._por_id.get(incidente_id)
