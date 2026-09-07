"""Fase 1 del Vigilante: el tick completo (lee eventos, detecta, persiste)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ..eventos.almacenes.memoria import AlmacenMemoria
from ..eventos.modelos import Evento, TipoEvento
from ..vigilante.almacenes.memoria import AlmacenIncidentesMemoria
from ..vigilante.bitacora import Bitacora
from ..vigilante.tick import ejecutar_tick


def test_modo_apagado_no_lee_ni_escribe_nada():
    """VIGILANTE_MODO=apagado (el default) es inerte por completo — ni
    siquiera consulta el almacén de eventos."""
    almacen_eventos = AlmacenMemoria()
    almacen_eventos.registrar(Evento(
        tipo=TipoEvento.MENSAJE_RECIBIDO, conversacion_id="c1",
        ocurrido_en=datetime.now(timezone.utc) - timedelta(minutes=10),
    ))
    bitacora = Bitacora(AlmacenIncidentesMemoria())

    guardados = ejecutar_tick("apagado", almacen_eventos, bitacora)

    assert guardados == []
    assert bitacora.listar_abiertos() == []


def test_modo_observa_detecta_y_persiste():
    almacen_eventos = AlmacenMemoria()
    almacen_eventos.registrar(Evento(
        tipo=TipoEvento.MENSAJE_RECIBIDO, conversacion_id="c1",
        ocurrido_en=datetime.now(timezone.utc) - timedelta(minutes=10),
    ))
    bitacora = Bitacora(AlmacenIncidentesMemoria())

    guardados = ejecutar_tick("observa", almacen_eventos, bitacora)

    assert len(guardados) == 1
    assert len(bitacora.listar_abiertos()) == 1


def test_tick_es_idempotente():
    """Dos ticks seguidos sobre el mismo incidente sin resolver no lo
    duplican — mismo criterio que /logistica/tick y /reservas/tick."""
    almacen_eventos = AlmacenMemoria()
    almacen_eventos.registrar(Evento(
        tipo=TipoEvento.MENSAJE_RECIBIDO, conversacion_id="c1",
        ocurrido_en=datetime.now(timezone.utc) - timedelta(minutes=10),
    ))
    bitacora = Bitacora(AlmacenIncidentesMemoria())

    ejecutar_tick("observa", almacen_eventos, bitacora)
    ejecutar_tick("observa", almacen_eventos, bitacora)

    assert len(bitacora.listar_abiertos()) == 1


def test_tick_no_revienta_si_el_almacen_de_eventos_falla():
    class AlmacenEventosRoto:
        def consultar(self, **kwargs):
            raise RuntimeError("Firestore no responde")

    bitacora = Bitacora(AlmacenIncidentesMemoria())
    # No debe propagar la excepción: un tick roto no puede tumbar el
    # Cloud Scheduler job ni, peor, el propio proceso.
    try:
        ejecutar_tick("observa", AlmacenEventosRoto(), bitacora)
        fallo_no_capturado = False
    except RuntimeError:
        fallo_no_capturado = True
    assert not fallo_no_capturado, (
        "ejecutar_tick debe tragarse un fallo de lectura de eventos, "
        "igual que RegistroEventos._registrar_seguro"
    )
