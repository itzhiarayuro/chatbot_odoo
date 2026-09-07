"""Reglas de detección — funciones puras.

Reciben datos ya leídos (eventos, salud de proveedores) y devuelven
incidentes. Sin red, sin reloj propio (`ahora` se pasa como parámetro), sin
efectos secundarios. Es lo que hace posible `--simular` (Fase 4 del plan):
correr las reglas contra un rango de eventos reales sin ejecutar nada.

Por qué estas cinco reglas y no las diez del plan original: son las que hoy
se pueden verificar con datos que YA se emiten en `api/main.py` y
`api/ia/rotador.py`, sin tocar ningún archivo existente. Las reglas que
necesitan leer carrito/pedido del `Backend` (carrito quieto, pago sin
aprobar, reserva vencida) quedan para una segunda pasada — están descritas
en el plan pero no en este módulo, para no mezclar "detectar sobre eventos"
con "detectar sobre el backend de negocio" en el primer corte.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from ..eventos.lecturas import agrupar_por_conversacion
from ..eventos.modelos import Evento, TipoEvento
from .modelos import Incidente, Regla, Severidad

# Motivo (metadata.motivo) de ESCALAMIENTO_HUMANO -> (Regla, Severidad).
# Estos tres motivos YA se emiten hoy — ver api/main.py::_entregar_avisos y
# _vigilar_degradacion. El Vigilante no inventa la detección, la escucha.
_MOTIVO_A_REGLA: dict[str, tuple[Regla, Severidad]] = {
    "entrega_fallida_n8n": (Regla.ENTREGA_FALLIDA_N8N, Severidad.ALTA),
    "notificador_no_configurado": (Regla.NOTIFICADOR_NO_CONFIGURADO, Severidad.ALTA),
    "ia_degradada": (Regla.IA_DEGRADADA, Severidad.ALTA),
}


def detectar_mensajes_sin_respuesta(
    eventos: list[Evento], ahora: datetime, umbral_segundos: float,
) -> list[Incidente]:
    """El caso que motivó este módulo: `/chat` es síncrono, así que un
    MENSAJE_RECIBIDO sin su RESPUESTA_ENVIADA correlativa después de un
    margen amplio significa que el turno reventó antes de responder —
    excepción no capturada, proceso reciclado a mitad de request. El margen
    por defecto (ver Regla.MENSAJE_SIN_RESPUESTA en reglas.py) es holgado a
    propósito: con Config.ia_presupuesto_total_s de por medio, un turno sano
    nunca debería tardar cerca de ese margen."""
    incidentes = []
    for conv_id, turnos in agrupar_por_conversacion(eventos).items():
        if not conv_id:
            continue
        ultimo_mensaje = None
        for e in turnos:
            if e.tipo == TipoEvento.MENSAJE_RECIBIDO:
                ultimo_mensaje = e
            elif e.tipo == TipoEvento.RESPUESTA_ENVIADA and ultimo_mensaje:
                if e.ocurrido_en >= ultimo_mensaje.ocurrido_en:
                    ultimo_mensaje = None
        if ultimo_mensaje is None:
            continue
        edad = (ahora - ultimo_mensaje.ocurrido_en).total_seconds()
        if edad < umbral_segundos:
            continue
        incidentes.append(Incidente(
            clave=f"{Regla.MENSAJE_SIN_RESPUESTA.value}:{conv_id}",
            regla=Regla.MENSAJE_SIN_RESPUESTA,
            severidad=Severidad.ALTA,
            conversacion_id=conv_id,
            cliente_id=ultimo_mensaje.cliente_id,
            telefono=ultimo_mensaje.telefono,
            detalle=(
                f"Sin respuesta {int(edad)}s después del último mensaje del cliente."
            ),
            metadata={"edad_segundos": edad},
        ))
    return incidentes


def detectar_escalamientos(eventos: list[Evento]) -> list[Incidente]:
    """Traduce ESCALAMIENTO_HUMANO ya emitidos a incidentes del Vigilante.

    No re-detecta nada: `_entregar_avisos` y `_vigilar_degradacion` en
    `main.py` ya hicieron el trabajo de decidir que algo salió mal. Esto solo
    lo persiste como incidente consultable, en vez de que se pierda en el
    log de eventos general."""
    incidentes = []
    for e in eventos:
        if e.tipo != TipoEvento.ESCALAMIENTO_HUMANO:
            continue
        motivo = (e.metadata or {}).get("motivo", "")
        mapeo = _MOTIVO_A_REGLA.get(motivo)
        if not mapeo:
            continue
        regla, severidad = mapeo
        clave = f"{regla.value}:{e.conversacion_id or e.evento_id}"
        incidentes.append(Incidente(
            clave=clave,
            regla=regla,
            severidad=severidad,
            conversacion_id=e.conversacion_id,
            cliente_id=e.cliente_id,
            telefono=e.telefono,
            detalle=f"ESCALAMIENTO_HUMANO motivo={motivo}",
            detectado_en=e.ocurrido_en,
            visto_por_ultima_vez=e.ocurrido_en,
            metadata=dict(e.metadata or {}),
        ))
    return incidentes


def detectar_proveedores_caidos(estado_salud: dict[str, dict], ahora: datetime) -> list[Incidente]:
    """`estado_salud` es lo que devuelve `Rotador.estado_salud()`. Si TODOS
    los proveedores configurados están en castigo a la vez, el próximo
    cliente que escriba se va derecho a la frase de emergencia — vale la
    pena que alguien lo sepa antes de que lo reporte un cliente."""
    if not estado_salud:
        return []
    if any(s.get("disponible") for s in estado_salud.values()):
        return []
    return [Incidente(
        clave=Regla.PROVEEDORES_IA_CAIDOS.value,
        regla=Regla.PROVEEDORES_IA_CAIDOS,
        severidad=Severidad.ALTA,
        detalle=f"Los {len(estado_salud)} proveedores de IA configurados están en castigo.",
        detectado_en=ahora,
        visto_por_ultima_vez=ahora,
        metadata={"estado_salud": estado_salud},
    )]


def detectar(
    eventos: list[Evento], estado_salud: dict[str, dict], ahora: datetime,
    umbral_mensaje_sin_respuesta_s: float,
) -> list[Incidente]:
    return [
        *detectar_mensajes_sin_respuesta(eventos, ahora, umbral_mensaje_sin_respuesta_s),
        *detectar_escalamientos(eventos),
        *detectar_proveedores_caidos(estado_salud, ahora),
    ]
