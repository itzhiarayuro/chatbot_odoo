"""Ventana de 24 h de WhatsApp Business (Fase 8).

Meta solo permite texto libre dentro de las 24 h desde el último mensaje del
cliente; fuera de esa ventana, únicamente plantillas pre-aprobadas. Esto es
independiente del canal real (hoy Telegram, mañana WhatsApp): se calcula acá
para que la decisión ya esté lista cuando se conecte Meta Cloud API.

Lo que falta para que esto hable con WhatsApp de verdad — deliberadamente
fuera de este archivo, porque depende de credenciales que solo el usuario
puede dar (verificación de negocio en Meta, `phone_number_id`, access token,
plantillas registradas y aprobadas) — está documentado en `PLAN_V5.md` §Fase 8.
"""

from __future__ import annotations

from datetime import timedelta

from ..modelos import Cliente, Mensaje, ahora

VENTANA_HORAS = 24


def dentro_de_ventana_24h(cliente: Cliente) -> bool:
    """True si se le puede escribir texto libre; False si hace falta plantilla."""
    if not cliente.ultimo_contacto:
        return False
    return (ahora() - cliente.ultimo_contacto) < timedelta(hours=VENTANA_HORAS)


def armar_mensaje_saliente(
    cliente: Cliente, canal: str, destino: str, texto: str,
    plantilla: str = "", plantilla_params: list[str] | None = None,
) -> Mensaje:
    """Decide texto libre vs plantilla según la ventana. Si toca usar
    plantilla pero no se dio ninguna, se manda igual como texto — es
    responsabilidad de quien llama tener una plantilla lista antes de migrar
    a WhatsApp; en Telegram esta distinción no aplica (no hay ventana)."""
    if canal == "whatsapp" and not dentro_de_ventana_24h(cliente) and plantilla:
        return Mensaje(
            canal=canal, destino=destino, tipo="plantilla",
            plantilla=plantilla, plantilla_params=plantilla_params or [],
            texto=texto,
        )
    return Mensaje(canal=canal, destino=destino, tipo="texto", texto=texto)
