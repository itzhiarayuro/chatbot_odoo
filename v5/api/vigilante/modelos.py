"""Qué es un incidente y de qué regla salió.

Mismo criterio que `eventos/modelos.py`: un incidente es un hecho detectado
por código determinista sobre datos ya persistidos, nunca una opinión del
LLM. La Capa 1 (`deteccion.py`) solo lee — no decide qué hacer con lo que
encuentra; eso es Capa 2 (remediación) y Capa 3 (diagnóstico), que todavía no
existen. Ver `docs/adr/` para cuando se agreguen.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from uuid import uuid4

from pydantic import BaseModel, Field

from ..modelos import ahora


class Severidad(str, Enum):
    ALTA = "alta"
    MEDIA = "media"
    BAJA = "baja"


class EstadoIncidente(str, Enum):
    ABIERTO = "abierto"
    RESUELTO = "resuelto"


class Regla(str, Enum):
    MENSAJE_SIN_RESPUESTA = "mensaje_sin_respuesta"
    ENTREGA_FALLIDA_N8N = "entrega_fallida_n8n"
    NOTIFICADOR_NO_CONFIGURADO = "notificador_no_configurado"
    IA_DEGRADADA = "ia_degradada"
    PROVEEDORES_IA_CAIDOS = "proveedores_ia_caidos"


def _nuevo_id() -> str:
    return uuid4().hex


class Incidente(BaseModel):
    """Lo que detectó una regla, sobre una conversación o el sistema en general.

    `clave` identifica de qué incidente se trata para no duplicarlo en cada
    tick — normalmente `f"{regla}:{conversacion_id}"`. Un tick que vuelve a
    encontrar la misma clave abierta actualiza `visto_por_ultima_vez` en vez
    de crear una fila nueva (ver `bitacora.py`)."""

    incidente_id: str = Field(default_factory=_nuevo_id)
    clave: str
    regla: Regla
    severidad: Severidad
    estado: EstadoIncidente = EstadoIncidente.ABIERTO
    conversacion_id: str = ""
    cliente_id: str = ""
    telefono: str = ""
    detalle: str = ""
    detectado_en: datetime = Field(default_factory=ahora)
    visto_por_ultima_vez: datetime = Field(default_factory=ahora)
    resuelto_en: datetime | None = None
    metadata: dict = Field(default_factory=dict)
