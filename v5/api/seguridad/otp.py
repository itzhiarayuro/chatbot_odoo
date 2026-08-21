"""2FA por correo (Fase 6). Gratis: SMTP de Gmail con app-password, no un
proveedor de SMS de pago.

El código vive en el propio Pedido (dosfa_codigo/dosfa_expira_en), no en una
pestaña aparte — es un secreto de un solo uso, atado a un pedido concreto, no
un dato de negocio que valga la pena listar.

Si no hay credenciales de Gmail configuradas, no se rompe el flujo: se
registra el código en el log y se sigue. Así la demo no depende de que el
usuario haya conectado un correo real todavía.
"""

from __future__ import annotations

import logging
import random
import smtplib
from email.mime.text import MIMEText

from ..config import Config
from ..modelos import ahora
from datetime import timedelta

log = logging.getLogger(__name__)


def generar_codigo() -> str:
    return f"{random.randint(0, 999999):06d}"


def enviar_codigo(config: Config, correo: str, codigo: str, pedido_id: str) -> bool:
    """Intenta mandar el código por Gmail. Devuelve True si se envió de
    verdad; False si no había credenciales o falló (no lanza excepción: un
    correo que no sale no puede tumbar el registro del pedido)."""
    if not correo:
        return False
    if not (config.gmail_usuario and config.gmail_app_password):
        # El código es un secreto de un solo uso: nunca se escribe en el log
        # en un despliegue real (los logs de Cloud Run los ve más gente que el
        # propio cliente). Solo en modo simulado —donde no hay correo real y la
        # demo necesita el código a la vista— se registra en claro.
        if config.modo_simulado:
            log.warning(
                "MODO_SIMULADO: código 2FA para %s (pedido %s): %s",
                correo, pedido_id, codigo,
            )
        else:
            log.warning(
                "GMAIL_USUARIO/GMAIL_APP_PASSWORD no configurados — no se pudo "
                "enviar el código 2FA del pedido %s", pedido_id,
            )
        return False

    cuerpo = (
        f"Su código de verificación para el pedido {pedido_id} es: {codigo}\n\n"
        f"Vence en {config.otp_ttl_minutos} minutos. Escríbalo en el chat para "
        "que podamos despachar su pedido."
    )
    msg = MIMEText(cuerpo)
    msg["Subject"] = f"Código de verificación — pedido {pedido_id}"
    msg["From"] = config.gmail_usuario
    msg["To"] = correo

    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=10) as smtp:
            smtp.login(config.gmail_usuario, config.gmail_app_password)
            smtp.sendmail(config.gmail_usuario, [correo], msg.as_string())
        return True
    except Exception:
        log.warning("No se pudo enviar el OTP por correo a %s", correo, exc_info=True)
        return False


def expira_en(config: Config):
    return ahora() + timedelta(minutes=config.otp_ttl_minutos)
