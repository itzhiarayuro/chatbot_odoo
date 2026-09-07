"""Capa 2: remediación automática — whitelist cerrada, todo reversible.

Hoy la única acción de la whitelist es "alertar al vendedor de inmediato".
No es un accidente que sea la única: el evento que dispara un incidente
guarda texto recortado (ver `eventos/registro.py::TOPE_TEXTO`), no el
`Mensaje` completo — no hay con qué reconstruir un reenvío fiel de un PDF o
de un mensaje perdido sin arriesgar mandarle al cliente algo distinto de lo
que se perdió. Reenviar con datos incompletos es peor que no reenviar. El
resto de acciones del plan original (reenviar PDF, re-disparar webhook de
n8n) quedan documentadas ahí para cuando el evento guarde el `Mensaje`
completo, no antes.

PROHIBIDO por estructura, no solo por disciplina: este módulo no importa
nada de `api.ciclo` ni los métodos de escritura de pedidos/pagos del
`Backend`. No puede aprobar un pago, tocar stock, emitir factura, ni
escribir en Odoo/Siigo aunque alguien se lo pida — no tiene la referencia.
"""

from __future__ import annotations

import logging

import httpx

from ..canales.notificador import Notificador
from ..config import Config
from ..modelos import Mensaje
from .modelos import Incidente, Severidad

log = logging.getLogger(__name__)

_TIMEOUT_TELEGRAM_S = 10.0

# Motivo -> frase para el vendedor. Solo severidad alta remedia automático;
# media/baja se quedan en la bitácora para revisión, no despiertan a nadie.
_PLANTILLA = {
    "mensaje_sin_respuesta": (
        "⚠️ Un cliente escribió y el bot no le respondió "
        "(lleva {edad}s en silencio). Escríbele tú — conversación {conv}."
    ),
    "entrega_fallida_n8n": (
        "⚠️ El bot compuso una respuesta pero no le llegó al cliente "
        "(falló la entrega por n8n). Conversación {conv}."
    ),
    "notificador_no_configurado": (
        "⚠️ El notificador de n8n no está configurado — nada le está "
        "llegando a los clientes por fuera de la respuesta directa."
    ),
    "ia_degradada": (
        "⚠️ La IA lleva varios turnos caída con un cliente. Conversación {conv}."
    ),
    "proveedores_ia_caidos": (
        "⚠️ Todos los proveedores de IA están en castigo — el bot va a "
        "responder en modo degradado hasta que alguno se recupere."
    ),
}


def _texto_alerta(incidente: Incidente) -> str:
    plantilla = _PLANTILLA.get(incidente.regla.value)
    if not plantilla:
        return f"⚠️ Incidente {incidente.regla.value}: {incidente.detalle}"
    return plantilla.format(
        edad=int(incidente.metadata.get("edad_segundos", 0)),
        conv=incidente.conversacion_id or "(sin conversación asociada)",
    )


def elegible(incidente: Incidente) -> bool:
    """Solo remedia automático lo de severidad alta — media/baja quedan para
    revisión humana en el panel, no despiertan a nadie a las 2am por un
    carrito quieto."""
    return incidente.severidad == Severidad.ALTA


async def _alertar_por_telegram_directo(config: Config, texto: str) -> bool:
    """Llama la API de Telegram directo, sin pasar por n8n — ver el porqué
    en el comentario de `Config.vigilante_alerta_telegram_token`."""
    url = f"https://api.telegram.org/bot{config.vigilante_alerta_telegram_token}/sendMessage"
    async with httpx.AsyncClient(timeout=_TIMEOUT_TELEGRAM_S) as cliente:
        respuesta = await cliente.post(url, json={
            "chat_id": config.vigilante_alerta_telegram_chat_id,
            "text": texto,
        })
    if respuesta.status_code >= 400:
        log.warning("Telegram rechazó la alerta del Vigilante (%s): %s",
                    respuesta.status_code, respuesta.text[:200])
        return False
    return True


async def remediar(incidente: Incidente, config: Config,
                   notificador: Notificador | None) -> bool:
    """Ejecuta la única acción de la whitelist. Devuelve si se pudo avisar.

    Nunca lanza: un fallo acá no puede tumbar el tick, mismo criterio que
    `RegistroEventos` y `Bitacora`.

    Dos caminos, en orden — el directo primero porque no depende de n8n:
    1. Bot de Telegram dedicado a alertas (VIGILANTE_ALERTA_TELEGRAM_*).
    2. El `Notificador`/`VENDEDOR_DESTINO` de siempre, como respaldo."""
    texto = _texto_alerta(incidente)

    if config.vigilante_alerta_telegram_token and config.vigilante_alerta_telegram_chat_id:
        try:
            if await _alertar_por_telegram_directo(config, texto):
                return True
        except Exception:
            log.warning("No se pudo alertar por Telegram directo (incidente %s), "
                        "se intenta el respaldo", incidente.clave, exc_info=True)

    if not notificador or not config.vendedor_destino:
        log.warning(
            "Incidente %s elegible para remediar pero no hay a dónde avisar "
            "(ni VIGILANTE_ALERTA_TELEGRAM_* ni VENDEDOR_DESTINO) — se queda "
            "solo en la bitácora.", incidente.clave,
        )
        return False
    try:
        mensaje = Mensaje(
            canal=config.vendedor_canal or "telegram",
            destino=config.vendedor_destino,
            tipo="texto",
            texto=texto,
        )
        enviados = await notificador.enviar_todos([mensaje])
        return enviados > 0
    except Exception:
        log.warning("No se pudo alertar al vendedor del incidente %s",
                    incidente.clave, exc_info=True)
        return False
