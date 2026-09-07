"""El orquestador del tick: lee, detecta, persiste. Nada más — Fase 1 es
solo observación.

`VIGILANTE_MODO`:
  apagado -> no lee ni escribe nada (el default; nunca "auto" por defecto).
  observa -> corre las reglas y guarda incidentes. No ejecuta ninguna acción.

Pensado para llamarse desde `POST /vigilante/tick` (Cloud Scheduler, cada
minuto — mismo patrón que `/logistica/tick` y `/reservas/tick`), y también
desde `--simular` (Fase 4) contra un rango de eventos ya leído, sin red."""

from __future__ import annotations

import logging
from datetime import timedelta

from ..eventos.almacenes.base import AlmacenEventos
from ..modelos import ahora as _ahora
from .bitacora import Bitacora
from .deteccion import detectar
from .modelos import Incidente
from .reglas import UMBRAL_MENSAJE_SIN_RESPUESTA_S, VENTANA_LECTURA_MINUTOS

log = logging.getLogger(__name__)


def ejecutar_tick(
    modo: str,
    almacen_eventos: AlmacenEventos,
    bitacora: Bitacora,
    estado_salud: dict[str, dict] | None = None,
) -> list[Incidente]:
    if modo != "observa":
        return []

    ahora = _ahora()
    try:
        eventos = almacen_eventos.consultar(
            desde=ahora - timedelta(minutes=VENTANA_LECTURA_MINUTOS),
            limite=5000,
        )
    except Exception:
        # Un tick roto no puede tumbar el Cloud Scheduler job ni el proceso
        # — mismo criterio que RegistroEventos._registrar_seguro. Sin
        # eventos no hay nada que detectar en este tick; el siguiente
        # reintenta solo.
        log.warning("El Vigilante no pudo leer eventos en este tick", exc_info=True)
        return []

    incidentes = detectar(
        eventos, estado_salud or {}, ahora, UMBRAL_MENSAJE_SIN_RESPUESTA_S,
    )
    guardados = []
    for incidente in incidentes:
        guardado = bitacora.registrar(incidente)
        if guardado:
            guardados.append(guardado)
    return guardados
