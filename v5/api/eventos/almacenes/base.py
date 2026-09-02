"""El contrato que cualquier almacén de eventos debe cumplir.

Mismo patrón que `backends/base.py`: el negocio habla contra esta interfaz y
detrás puede haber una lista en memoria (tests) o Firestore (producción).

Sheets NO es una opción acá a propósito: ya obligó a debounce, locking y
`--max-instances 1` para el catálogo, y un log append-only reventaría su cuota
de 60 peticiones/minuto además de no poder agregar nada para el panel.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime

from ..modelos import Atribucion, Evento, TipoEvento


class AlmacenEventos(ABC):
    nombre: str = "base"

    # --- escritura ------------------------------------------------------------
    @abstractmethod
    def registrar(self, evento: Evento) -> None:
        """Guarda un evento. Puede fallar: quien llama (RegistroEventos) se
        encarga de que ese fallo nunca rompa el turno del cliente."""

    @abstractmethod
    def guardar_atribucion(self, atribucion: Atribucion) -> None: ...

    # --- lectura --------------------------------------------------------------
    @abstractmethod
    def listar_por_conversacion(self, conversacion_id: str) -> list[Evento]:
        """Todos los eventos de una conversación, del más viejo al más nuevo."""

    @abstractmethod
    def listar_por_pedido(self, pedido_id: str) -> list[Evento]: ...

    @abstractmethod
    def consultar(
        self,
        *,
        desde: datetime | None = None,
        hasta: datetime | None = None,
        tipos: list[TipoEvento] | None = None,
        cliente_id: str = "",
        telefono: str = "",
        limite: int = 1000,
    ) -> list[Evento]: ...

    @abstractmethod
    def listar_atribuciones(
        self,
        *,
        desde: datetime | None = None,
        hasta: datetime | None = None,
        limite: int = 1000,
    ) -> list[Atribucion]: ...

    @abstractmethod
    def listar_atribuciones_por_pedido(self, pedido_id: str) -> list[Atribucion]: ...
