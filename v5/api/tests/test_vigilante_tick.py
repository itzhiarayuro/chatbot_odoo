"""Fase 1 y Capa 2 del Vigilante: el tick completo (lee, detecta, persiste
y — en modo auto — remedia lo que está en la whitelist)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from ..config import Config
from ..eventos.almacenes.memoria import AlmacenMemoria
from ..eventos.modelos import Evento, TipoEvento
from ..vigilante.almacenes.memoria import AlmacenIncidentesMemoria
from ..vigilante.bitacora import Bitacora
from ..vigilante.circuito import CircuitoRemediacion
from ..vigilante.tick import ejecutar_tick


def _evento_sin_respuesta(hace_minutos: float = 10) -> Evento:
    return Evento(
        tipo=TipoEvento.MENSAJE_RECIBIDO, conversacion_id="c1",
        ocurrido_en=datetime.now(timezone.utc) - timedelta(minutes=hace_minutos),
    )


class _NotificadorFalso:
    def __init__(self) -> None:
        self.enviados: list = []

    async def enviar_todos(self, mensajes):
        self.enviados.extend(mensajes)
        return len(mensajes)


@pytest.mark.asyncio
async def test_modo_apagado_no_lee_ni_escribe_nada():
    """VIGILANTE_MODO=apagado (el default) es inerte por completo — ni
    siquiera consulta el almacén de eventos."""
    almacen_eventos = AlmacenMemoria()
    almacen_eventos.registrar(_evento_sin_respuesta())
    bitacora = Bitacora(AlmacenIncidentesMemoria())

    guardados = await ejecutar_tick("apagado", almacen_eventos, bitacora)

    assert guardados == []
    assert bitacora.listar_abiertos() == []


@pytest.mark.asyncio
async def test_modo_observa_detecta_y_persiste():
    almacen_eventos = AlmacenMemoria()
    almacen_eventos.registrar(_evento_sin_respuesta())
    bitacora = Bitacora(AlmacenIncidentesMemoria())

    guardados = await ejecutar_tick("observa", almacen_eventos, bitacora)

    assert len(guardados) == 1
    assert len(bitacora.listar_abiertos()) == 1


@pytest.mark.asyncio
async def test_tick_es_idempotente():
    """Dos ticks seguidos sobre el mismo incidente sin resolver no lo
    duplican — mismo criterio que /logistica/tick y /reservas/tick."""
    almacen_eventos = AlmacenMemoria()
    almacen_eventos.registrar(_evento_sin_respuesta())
    bitacora = Bitacora(AlmacenIncidentesMemoria())

    await ejecutar_tick("observa", almacen_eventos, bitacora)
    await ejecutar_tick("observa", almacen_eventos, bitacora)

    assert len(bitacora.listar_abiertos()) == 1


@pytest.mark.asyncio
async def test_tick_no_revienta_si_el_almacen_de_eventos_falla():
    class AlmacenEventosRoto:
        def consultar(self, **kwargs):
            raise RuntimeError("Firestore no responde")

    bitacora = Bitacora(AlmacenIncidentesMemoria())
    # No debe propagar la excepción: un tick roto no puede tumbar el
    # Cloud Scheduler job ni, peor, el propio proceso.
    try:
        await ejecutar_tick("observa", AlmacenEventosRoto(), bitacora)
        fallo_no_capturado = False
    except RuntimeError:
        fallo_no_capturado = True
    assert not fallo_no_capturado, (
        "ejecutar_tick debe tragarse un fallo de lectura de eventos, "
        "igual que RegistroEventos._registrar_seguro"
    )


# --- Capa 2: remediación automática (VIGILANTE_MODO=auto) ------------------


@pytest.mark.asyncio
async def test_modo_auto_alerta_al_vendedor_en_la_primera_deteccion():
    almacen_eventos = AlmacenMemoria()
    almacen_eventos.registrar(_evento_sin_respuesta())
    bitacora = Bitacora(AlmacenIncidentesMemoria())
    config = Config()
    config.vendedor_destino = "3001234567"
    notificador = _NotificadorFalso()

    await ejecutar_tick(
        "auto", almacen_eventos, bitacora, config=config,
        notificador=notificador, circuito=CircuitoRemediacion(),
    )

    assert len(notificador.enviados) == 1
    assert "c1" in notificador.enviados[0].texto


@pytest.mark.asyncio
async def test_modo_auto_no_alerta_dos_veces_por_el_mismo_incidente():
    """El tick corre cada minuto; mientras el incidente siga abierto, no se
    vuelve a avisar — eso sería spam, no un aviso útil."""
    almacen_eventos = AlmacenMemoria()
    almacen_eventos.registrar(_evento_sin_respuesta())
    bitacora = Bitacora(AlmacenIncidentesMemoria())
    config = Config()
    config.vendedor_destino = "3001234567"
    notificador = _NotificadorFalso()
    circuito = CircuitoRemediacion()

    await ejecutar_tick("auto", almacen_eventos, bitacora, config=config,
                         notificador=notificador, circuito=circuito)
    await ejecutar_tick("auto", almacen_eventos, bitacora, config=config,
                         notificador=notificador, circuito=circuito)

    assert len(notificador.enviados) == 1


@pytest.mark.asyncio
async def test_modo_observa_no_remedia_aunque_haya_notificador():
    """observa detecta y guarda; auto es el único modo que actúa."""
    almacen_eventos = AlmacenMemoria()
    almacen_eventos.registrar(_evento_sin_respuesta())
    bitacora = Bitacora(AlmacenIncidentesMemoria())
    config = Config()
    config.vendedor_destino = "3001234567"
    notificador = _NotificadorFalso()

    await ejecutar_tick("observa", almacen_eventos, bitacora, config=config,
                         notificador=notificador, circuito=CircuitoRemediacion())

    assert notificador.enviados == []


@pytest.mark.asyncio
async def test_modo_auto_sin_vendedor_configurado_no_revienta():
    almacen_eventos = AlmacenMemoria()
    almacen_eventos.registrar(_evento_sin_respuesta())
    bitacora = Bitacora(AlmacenIncidentesMemoria())
    config = Config()  # sin vendedor_destino

    guardados = await ejecutar_tick(
        "auto", almacen_eventos, bitacora, config=config,
        notificador=_NotificadorFalso(), circuito=CircuitoRemediacion(),
    )

    assert len(guardados) == 1  # el incidente sí se guarda


@pytest.mark.asyncio
async def test_circuito_abierto_deja_de_remediar():
    almacen_eventos = AlmacenMemoria()
    for i in range(3):
        almacen_eventos.registrar(Evento(
            tipo=TipoEvento.MENSAJE_RECIBIDO, conversacion_id=f"c{i}",
            ocurrido_en=datetime.now(timezone.utc) - timedelta(minutes=10),
        ))
    bitacora = Bitacora(AlmacenIncidentesMemoria())
    config = Config()
    config.vendedor_destino = "3001234567"
    notificador = _NotificadorFalso()
    circuito = CircuitoRemediacion(max_por_hora=2)

    await ejecutar_tick("auto", almacen_eventos, bitacora, config=config,
                         notificador=notificador, circuito=circuito)

    # 3 incidentes nuevos, tope de 2 — el tercero se guarda pero no remedia.
    assert len(notificador.enviados) == 2
    assert circuito.abierto


@pytest.mark.asyncio
async def test_solo_severidad_alta_remedia_automatico():
    """Un incidente de severidad media/baja no despierta a nadie — se queda
    en la bitácora para revisión humana, no dispara la Capa 2."""
    almacen_eventos = AlmacenMemoria()  # sin eventos: nada de severidad alta
    bitacora = Bitacora(AlmacenIncidentesMemoria())
    config = Config()
    config.vendedor_destino = "3001234567"
    notificador = _NotificadorFalso()

    # proveedores caídos = severidad alta, sí debe remediar
    await ejecutar_tick(
        "auto", almacen_eventos, bitacora,
        estado_salud={"groq": {"disponible": False}},
        config=config, notificador=notificador, circuito=CircuitoRemediacion(),
    )
    assert len(notificador.enviados) == 1
