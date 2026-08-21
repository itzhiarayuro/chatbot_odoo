"""Salida hacia n8n. n8n es quien conoce Telegram y WhatsApp; acá solo se dice
qué enviar y a quién."""

from .notificador import Notificador, ajustar_para_canal

__all__ = ["Notificador", "ajustar_para_canal"]
