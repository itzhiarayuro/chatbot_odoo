"""Cómo se declara una herramienta y qué recibe cuando se ejecuta."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable

from pydantic import BaseModel

from ..backends.base import Backend
from ..config import Config
from ..modelos import Cliente, Mensaje

if TYPE_CHECKING:
    from ..eventos.registro import RegistroEventos


def _registro_por_defecto() -> "RegistroEventos":
    # Import diferido: `eventos/__init__.py` importa config y modelos, y este
    # módulo lo cargan las herramientas — resolverlo acá evita el ciclo.
    from ..eventos import obtener_registro_eventos

    return obtener_registro_eventos()


@dataclass
class Contexto:
    """Todo lo que una herramienta puede necesitar.

    El teléfono sale de acá, NUNCA de los argumentos que propone el modelo. Esa
    es la garantía de que un cliente no puede ver el carrito de otro ni por
    error ni a propósito.
    """

    config: Config
    backend: Backend
    cliente: Cliente
    # Mensajes para el vendedor u otros destinatarios que las herramientas generan.
    avisos: list[Mensaje] = field(default_factory=list)
    # Trazabilidad: las herramientas registran acá lo que de verdad hicieron
    # (se buscó, se ofreció, se creó el pedido). Emitir un evento nunca puede
    # romper la herramienta — ver `eventos/registro.py`. En tests se puede
    # inyectar uno aislado para no compartir el singleton entre casos.
    registro: "RegistroEventos" = field(
        default_factory=lambda: _registro_por_defecto()
    )
    # True si el texto CRUDO del cliente en este turno fue un "sí" determinista
    # (ver flujo.interpretar_si_no) — lo fija main.py antes de correr el
    # agente. registrar_pedido lo exige para pasar de "aquí está el resumen"
    # a "pedido creado": una pregunta como "¿cuánto es?" no cuenta.
    ultima_entrada_afirmativa: bool = False
    # Texto que DEBE ser la respuesta del turno, tal cual, en vez de lo que
    # escriba el modelo. Lo usa el resumen de confirmación del pedido: es
    # estado crítico (cantidades, total, dirección y la pregunta de cierre) y
    # no puede quedar a merced de lo que el modelo decida decir encima.
    # Reportado en vivo: el resumen salía bien y el modelo, en el MISMO turno,
    # agregaba "quedamos a la espera de su confirmación de pago" — el cliente
    # leía que el pedido ya estaba hecho, se quedaba esperando un link que
    # nunca llegó (el pedido ni siquiera existía todavía) y la venta se moría.
    respuesta_obligatoria: str = ""

    @property
    def telefono(self) -> str:
        return self.cliente.telefono

    @property
    def canal(self) -> str:
        return self.cliente.canal

    @property
    def destino(self) -> str:
        return self.cliente.chat_id or self.cliente.telefono

    def exige_telefono(self) -> str | None:
        """Devuelve el texto a responder si falta el teléfono, o None si hay."""
        if self.cliente.identificado:
            return None
        return (
            "Para esto necesito el teléfono del cliente y todavía no lo tenemos. "
            "Responde empezando con [PEDIR_TELEFONO] y pídeselo en una frase corta."
        )


# Una herramienta recibe su entrada validada y el contexto, y devuelve o bien
# un texto para la IA, o bien (texto, [mensajes que hay que enviar]).
Ejecutor = Callable[[BaseModel, Contexto], Any]


@dataclass
class Herramienta:
    nombre: str
    descripcion: str
    esquema: type[BaseModel]
    ejecutar: Ejecutor

    def como_esquema_openai(self) -> dict:
        esquema = self.esquema.model_json_schema()
        esquema.pop("title", None)
        for propiedad in (esquema.get("properties") or {}).values():
            propiedad.pop("title", None)
        return {
            "type": "function",
            "function": {
                "name": self.nombre,
                "description": self.descripcion,
                "parameters": esquema,
            },
        }
