"""Empuja mensajes desde la API hacia n8n.

n8n es quien sabe hablar con Telegram y WhatsApp; nosotros le mandamos
qué enviar y a quién, en el formato que espera su webhook de entrada.
"""

from __future__ import annotations

import logging

import httpx

from ..modelos import Mensaje

log = logging.getLogger(__name__)

# Máximo de reintentos antes de rendirse (no bloquear el ciclo del pedido)
_REINTENTOS = 2


from .formato_chat import para_canal


def ajustar_para_canal(msg: Mensaje) -> dict:
    """Convierte un Mensaje al formato que el flujo n8n espera recibir.

    El flujo 02-enviar-mensaje.json hace el switch Telegram/WhatsApp basado
    en el campo "canal". Este contrato es el único punto de acoplamiento —
    por eso el escapado para el canal se hace acá y no en cada herramienta:
    así lo heredan los links de pago, los pies de foto de los PDFs y los
    avisos al vendedor sin excepción (ver canales/formato_chat.py).
    """
    base = {
        "canal": msg.canal,
        "destino": msg.destino,
        "tipo": msg.tipo,
        "texto": para_canal(msg.texto or "", msg.canal),
    }
    if msg.tipo == "documento":
        base["archivo_b64"] = msg.archivo_b64 or ""
        base["archivo_nombre"] = msg.archivo_nombre or "documento.pdf"
    if msg.tipo == "plantilla":
        base["plantilla_nombre"] = msg.plantilla_nombre or ""
        base["plantilla_variables"] = msg.plantilla_variables or []
    return base


class Notificador:
    """Envía mensajes a n8n de forma asíncrona.

    Un solo cliente HTTP reutilizable por instancia; ciérralo con `aclose()`
    cuando el proceso termine (o usa como context manager).
    """

    def __init__(self, webhook_url: str, timeout: float = 10.0, token: str = ""):
        self._url = webhook_url
        # N8N_NOTIFICAR_TOKEN existía en Config desde hace rato y NADIE lo
        # usaba: el POST salía sin autenticar. Y el payload lleva el teléfono
        # del cliente y `archivo_b64` con comprobantes y facturas en PDF —
        # cualquiera que dé con la URL del webhook puede mandarle mensajes al
        # cliente en nombre del comercio, o leer lo que se le manda.
        self._cabeceras = {"x-api-key": token} if token else {}
        self._cliente = httpx.AsyncClient(timeout=timeout)

    async def enviar(self, msg: Mensaje) -> bool:
        """Envía el mensaje a n8n. Devuelve True si n8n lo aceptó."""
        carga = ajustar_para_canal(msg)
        for intento in range(1, _REINTENTOS + 2):
            try:
                resp = await self._cliente.post(
                    self._url, json=carga, headers=self._cabeceras
                )
                if resp.status_code < 400:
                    return True
                log.warning(
                    "n8n rechazó mensaje (intento %d/%d): %d %s",
                    intento, _REINTENTOS + 1,
                    resp.status_code, resp.text[:120],
                )
            except httpx.RequestError as exc:
                log.warning(
                    "Error de red enviando a n8n (intento %d/%d): %s",
                    intento, _REINTENTOS + 1, exc,
                )
        log.error("No se pudo entregar mensaje a n8n tras %d intentos", _REINTENTOS + 1)
        return False

    async def enviar_todos(self, mensajes: list[Mensaje]) -> int:
        """Envía una lista en orden. Devuelve cuántos fueron aceptados."""
        ok = 0
        for msg in mensajes:
            if await self.enviar(msg):
                ok += 1
        return ok

    async def aclose(self) -> None:
        await self._cliente.aclose()

    async def __aenter__(self) -> "Notificador":
        return self

    async def __aexit__(self, *_) -> None:
        await self.aclose()
