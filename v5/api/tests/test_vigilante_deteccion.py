"""Fase 1 del Vigilante: reglas de detección, puras — sin red, sin backend."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ..eventos.modelos import Evento, TipoEvento
from ..vigilante.deteccion import (
    detectar,
    detectar_escalamientos,
    detectar_mensajes_sin_respuesta,
    detectar_proveedores_caidos,
)
from ..vigilante.modelos import Regla, Severidad


def _t(minutos_atras: float) -> datetime:
    return datetime.now(timezone.utc) - timedelta(minutes=minutos_atras)


def _mensaje(conv_id: str, hace_minutos: float, **extra) -> Evento:
    return Evento(
        tipo=TipoEvento.MENSAJE_RECIBIDO, conversacion_id=conv_id,
        ocurrido_en=_t(hace_minutos), telefono="3001112233", **extra,
    )


def _respuesta(conv_id: str, hace_minutos: float, **extra) -> Evento:
    return Evento(
        tipo=TipoEvento.RESPUESTA_ENVIADA, conversacion_id=conv_id,
        ocurrido_en=_t(hace_minutos), **extra,
    )


def test_mensaje_sin_respuesta_abre_incidente():
    """El caso real que motivó el módulo: /chat es síncrono — si no hay
    RESPUESTA_ENVIADA tras el último MENSAJE_RECIBIDO pasado el umbral, el
    turno reventó antes de responder."""
    eventos = [_mensaje("c1", hace_minutos=10)]
    incidentes = detectar_mensajes_sin_respuesta(eventos, datetime.now(timezone.utc), umbral_segundos=120)
    assert len(incidentes) == 1
    assert incidentes[0].regla == Regla.MENSAJE_SIN_RESPUESTA
    assert incidentes[0].severidad == Severidad.ALTA
    assert incidentes[0].conversacion_id == "c1"


def test_mensaje_con_respuesta_no_abre_incidente():
    eventos = [_mensaje("c1", hace_minutos=10), _respuesta("c1", hace_minutos=9.5)]
    incidentes = detectar_mensajes_sin_respuesta(eventos, datetime.now(timezone.utc), umbral_segundos=120)
    assert incidentes == []


def test_mensaje_sin_respuesta_dentro_del_umbral_no_abre_incidente():
    """El presupuesto de la rotación de IA (Config.ia_presupuesto_total_s)
    puede tardar hasta ~40s en un turno degradado — el umbral tiene que ser
    más holgado que eso o el Vigilante se dispara con turnos sanos."""
    eventos = [_mensaje("c1", hace_minutos=0.2)]  # 12s atrás
    incidentes = detectar_mensajes_sin_respuesta(eventos, datetime.now(timezone.utc), umbral_segundos=120)
    assert incidentes == []


def test_respuesta_anterior_al_mensaje_no_cuenta():
    """Una RESPUESTA_ENVIADA de un turno viejo no puede tapar que el turno
    NUEVO se quedó sin responder."""
    eventos = [
        _respuesta("c1", hace_minutos=20),
        _mensaje("c1", hace_minutos=10),
    ]
    incidentes = detectar_mensajes_sin_respuesta(eventos, datetime.now(timezone.utc), umbral_segundos=120)
    assert len(incidentes) == 1


def test_conversaciones_distintas_no_se_mezclan():
    eventos = [
        _mensaje("c1", hace_minutos=10),
        _mensaje("c2", hace_minutos=10),
        _respuesta("c2", hace_minutos=9.9),
    ]
    incidentes = detectar_mensajes_sin_respuesta(eventos, datetime.now(timezone.utc), umbral_segundos=120)
    assert [i.conversacion_id for i in incidentes] == ["c1"]


def test_escalamiento_entrega_fallida_n8n_se_traduce_a_incidente():
    """No re-detecta nada: main.py::_entregar_avisos ya decidió que la
    entrega falló. El Vigilante solo lo persiste como incidente."""
    eventos = [Evento(
        tipo=TipoEvento.ESCALAMIENTO_HUMANO, conversacion_id="c1",
        metadata={"motivo": "entrega_fallida_n8n"},
    )]
    incidentes = detectar_escalamientos(eventos)
    assert len(incidentes) == 1
    assert incidentes[0].regla == Regla.ENTREGA_FALLIDA_N8N
    assert incidentes[0].severidad == Severidad.ALTA


def test_escalamiento_con_motivo_desconocido_se_ignora():
    """Un motivo fuera del mapeo (ej. dirección faltante — ver
    herramientas/pedidos.py::_escalar_a_asesor) no es un incidente técnico
    del Vigilante: ya lo maneja el flujo normal del negocio."""
    eventos = [Evento(
        tipo=TipoEvento.ESCALAMIENTO_HUMANO, conversacion_id="c1",
        metadata={"motivo": "sin_direccion"},
    )]
    assert detectar_escalamientos(eventos) == []


def test_proveedores_todos_caidos_abre_incidente():
    estado_salud = {
        "groq": {"disponible": False},
        "nvidia": {"disponible": False},
    }
    incidentes = detectar_proveedores_caidos(estado_salud, datetime.now(timezone.utc))
    assert len(incidentes) == 1
    assert incidentes[0].regla == Regla.PROVEEDORES_IA_CAIDOS


def test_proveedores_con_uno_sano_no_abre_incidente():
    estado_salud = {"groq": {"disponible": False}, "nvidia": {"disponible": True}}
    assert detectar_proveedores_caidos(estado_salud, datetime.now(timezone.utc)) == []


def test_sin_proveedores_configurados_no_abre_incidente():
    assert detectar_proveedores_caidos({}, datetime.now(timezone.utc)) == []


def test_detectar_combina_las_tres_reglas():
    eventos = [
        _mensaje("c1", hace_minutos=10),
        Evento(tipo=TipoEvento.ESCALAMIENTO_HUMANO, conversacion_id="c2",
               metadata={"motivo": "ia_degradada"}),
    ]
    estado_salud = {"groq": {"disponible": False}}
    incidentes = detectar(eventos, estado_salud, datetime.now(timezone.utc), umbral_mensaje_sin_respuesta_s=120)
    reglas = {i.regla for i in incidentes}
    assert reglas == {Regla.MENSAJE_SIN_RESPUESTA, Regla.IA_DEGRADADA, Regla.PROVEEDORES_IA_CAIDOS}
