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
import secrets
import smtplib
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from ..config import Config
from ..modelos import ahora
from datetime import timedelta

log = logging.getLogger(__name__)


def generar_codigo() -> str:
    """Código de 6 dígitos con el generador CRIPTOGRÁFICO, no con `random`.

    `random` es un Mersenne Twister: observando suficientes salidas se puede
    reconstruir su estado y predecir las siguientes. Este es el segundo factor
    que autoriza despachar un pedido ya pagado — no puede salir de un PRNG
    reproducible."""
    return f"{secrets.randbelow(1_000_000):06d}"


def _enviar_smtp(config: Config, destinatario: str, asunto: str, cuerpo: str,
                  adjunto: bytes | None = None, adjunto_nombre: str = "") -> bool:
    """Envío SMTP genérico por Gmail (con o sin adjunto). No lanza excepción:
    un correo que no sale no puede tumbar el flujo que lo dispara."""
    if not (config.gmail_usuario and config.gmail_app_password):
        return False

    if adjunto is not None:
        msg = MIMEMultipart()
        msg.attach(MIMEText(cuerpo))
        parte = MIMEApplication(adjunto, Name=adjunto_nombre)
        parte["Content-Disposition"] = f'attachment; filename="{adjunto_nombre}"'
        msg.attach(parte)
    else:
        msg = MIMEText(cuerpo)
    msg["Subject"] = asunto
    msg["From"] = config.gmail_usuario
    msg["To"] = destinatario

    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=10) as smtp:
            smtp.login(config.gmail_usuario, config.gmail_app_password)
            smtp.sendmail(config.gmail_usuario, [destinatario], msg.as_string())
        return True
    except Exception:
        log.warning("No se pudo enviar el correo a %s", destinatario, exc_info=True)
        return False


def enviar_codigo(config: Config, correo: str, codigo: str, pedido_id: str) -> bool:
    """Intenta mandar el código por Gmail. Devuelve True si se envió de
    verdad; False si no había credenciales o falló."""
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
    return _enviar_smtp(config, correo, f"Código de verificación — pedido {pedido_id}", cuerpo)


def enviar_factura(config: Config, correo: str, pedido_id: str, numero_factura: str,
                    total: float, pdf: bytes, nombre_pdf: str) -> bool:
    """Manda la factura en PDF por correo al cliente, tras confirmarse el
    pago. Devuelve False sin lanzar si no hay correo o credenciales — el
    chat sigue entregando la factura igual (canal principal), esto es un
    canal adicional."""
    if not correo:
        return False
    if not (config.gmail_usuario and config.gmail_app_password):
        log.warning(
            "GMAIL_USUARIO/GMAIL_APP_PASSWORD no configurados — no se pudo "
            "enviar la factura %s del pedido %s por correo", numero_factura, pedido_id,
        )
        return False

    cuerpo = (
        f"Gracias por su compra. Adjuntamos la factura {numero_factura} del "
        f"pedido {pedido_id} por {config.moneda}{total:,.0f}."
    )
    return _enviar_smtp(
        config, correo, f"Factura {numero_factura} — pedido {pedido_id}", cuerpo,
        adjunto=pdf, adjunto_nombre=nombre_pdf,
    )


def expira_en(config: Config):
    return ahora() + timedelta(minutes=config.otp_ttl_minutos)
