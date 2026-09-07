"""El orquestador del tick: lee, detecta, persiste y, en modo "auto",
remedia lo que está en la whitelist (Capa 2 — ver `remediacion.py`).

`VIGILANTE_MODO`:
  apagado -> no lee ni escribe nada (el default; nunca "auto" por defecto).
  observa -> corre las reglas y guarda incidentes. No ejecuta ninguna acción.
  auto    -> además, alerta al vendedor de inmediato en la PRIMERA detección
             de cada incidente de severidad alta (nunca en los ticks
             siguientes mientras siga abierto — eso sería spam, no aviso).
             Circuit breaker: `CircuitoRemediacion` tapa la avalancha si
             varias cosas se caen a la vez.

Pensado para llamarse desde `POST /vigilante/tick` (Cloud Scheduler, cada
minuto — mismo patrón que `/logistica/tick` y `/reservas/tick`), y también
desde `--simular` (Fase 4) contra un rango de eventos ya leído, sin red."""

from __future__ import annotations

import logging
from datetime import timedelta

from ..canales.notificador import Notificador
from ..config import Config
from ..eventos.almacenes.base import AlmacenEventos
from ..modelos import ahora as _ahora
from .bitacora import Bitacora
from .circuito import CircuitoRemediacion
from .deteccion import detectar
from .modelos import Incidente
from .reglas import UMBRAL_MENSAJE_SIN_RESPUESTA_S, VENTANA_LECTURA_MINUTOS
from .remediacion import elegible, remediar

log = logging.getLogger(__name__)


async def ejecutar_tick(
    modo: str,
    almacen_eventos: AlmacenEventos,
    bitacora: Bitacora,
    estado_salud: dict[str, dict] | None = None,
    config: Config | None = None,
    notificador: Notificador | None = None,
    circuito: CircuitoRemediacion | None = None,
) -> list[Incidente]:
    if modo not in ("observa", "auto"):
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

    candidatos = detectar(
        eventos, estado_salud or {}, ahora, UMBRAL_MENSAJE_SIN_RESPUESTA_S,
    )
    guardados = []
    for candidato in candidatos:
        guardado = bitacora.registrar(candidato)
        if not guardado:
            continue
        guardados.append(guardado)

        # ¿Es la primera vez que se ve esta clave? `upsert` devuelve el
        # objeto NUEVO solo cuando de verdad creó uno — si ya existía uno
        # abierto, devuelve ESE (con otro incidente_id). Sin esta distinción
        # se alertaría al vendedor en cada tick mientras el incidente sigue
        # abierto, y eso es spam, no un aviso útil.
        es_nuevo = guardado.incidente_id == candidato.incidente_id
        if modo != "auto" or not es_nuevo or not elegible(guardado):
            continue
        if circuito and not circuito.permitir():
            log.warning(
                "Circuito de remediación abierto — no se alerta por %s "
                "(máximo de remediaciones/hora alcanzado)", guardado.clave,
            )
            continue
        if config is None:
            continue
        remediado = await remediar(guardado, config, notificador)
        if remediado and circuito:
            circuito.registrar()

    return guardados
