"""Eventos en una lista del proceso. Tests, MODO_SIMULADO y demo local.

No persiste nada: al reiniciar se pierde todo, igual que `BackendMemoria`.
"""

from __future__ import annotations

from datetime import datetime

from ..modelos import Atribucion, Evento, TipoEvento
from .base import AlmacenEventos


class AlmacenMemoria(AlmacenEventos):
    nombre = "memoria"

    def __init__(self) -> None:
        self._eventos: list[Evento] = []
        self._atribuciones: list[Atribucion] = []

    def registrar(self, evento: Evento) -> None:
        self._eventos.append(evento)

    def guardar_atribucion(self, atribucion: Atribucion) -> None:
        self._atribuciones.append(atribucion)

    def listar_por_conversacion(self, conversacion_id: str) -> list[Evento]:
        if not conversacion_id:
            return []
        return [e for e in self._eventos if e.conversacion_id == conversacion_id]

    def listar_por_pedido(self, pedido_id: str) -> list[Evento]:
        if not pedido_id:
            return []
        return [e for e in self._eventos if e.pedido_id == pedido_id]

    def consultar(
        self,
        *,
        desde: datetime | None = None,
        hasta: datetime | None = None,
        tipos: list[TipoEvento] | None = None,
        cliente_id: str = "",
        telefono: str = "",
        limite: int = 1000,
    ) -> list[Evento]:
        salida = self._eventos
        if desde:
            salida = [e for e in salida if e.ocurrido_en >= desde]
        if hasta:
            salida = [e for e in salida if e.ocurrido_en <= hasta]
        if tipos:
            permitidos = set(tipos)
            salida = [e for e in salida if e.tipo in permitidos]
        if cliente_id:
            salida = [e for e in salida if e.cliente_id == cliente_id]
        if telefono:
            salida = [e for e in salida if e.telefono == telefono]
        return salida[:limite]

    def listar_atribuciones(
        self,
        *,
        desde: datetime | None = None,
        hasta: datetime | None = None,
        limite: int = 1000,
    ) -> list[Atribucion]:
        salida = self._atribuciones
        if desde:
            salida = [a for a in salida if a.creada_en >= desde]
        if hasta:
            salida = [a for a in salida if a.creada_en <= hasta]
        return salida[:limite]

    def listar_atribuciones_por_pedido(self, pedido_id: str) -> list[Atribucion]:
        if not pedido_id:
            return []
        return [a for a in self._atribuciones if a.pedido_id == pedido_id]
