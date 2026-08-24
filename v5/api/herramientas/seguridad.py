"""Verificación del código de 2FA (Fase 6).

Separado de `pedidos.py` porque no crea nada: solo valida un código contra
el que ya se generó al registrar el pedido, y si el pago ya estaba
confirmado, libera el despacho que quedó en espera.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from ..ciclo import facturar_y_notificar, iniciar_despacho
from ..modelos import EstadoPedido, ahora
from .registro import Contexto, Herramienta


class EntradaVerificarOTP(BaseModel):
    codigo: str = Field(description="El código de 6 dígitos que el cliente escribió.")
    pedido_id: str = Field(
        default="",
        description="Si el cliente lo menciona. Si no, se usa su pedido más reciente.",
    )


def _pedido_objetivo(ctx: Contexto, pedido_id: str):
    pedidos = ctx.backend.listar_pedidos(ctx.telefono)
    if pedido_id:
        return next((p for p in pedidos if p.pedido_id == pedido_id), None)
    candidatos = [p for p in pedidos if p.dosfa_codigo and not p.dosfa_verificado]
    candidatos.sort(key=lambda p: p.creado_en, reverse=True)
    return candidatos[0] if candidatos else None


async def _verificar(entrada: EntradaVerificarOTP, ctx: Contexto):
    pedido = _pedido_objetivo(ctx, entrada.pedido_id.strip())
    if not pedido:
        return "No tengo un pedido suyo esperando código de verificación."
    if pedido.dosfa_verificado:
        return "Ese pedido ya estaba verificado."

    if pedido.dosfa_expira_en and pedido.dosfa_expira_en < ahora():
        return (
            "Ese código venció. Pídele al cliente que confirme si sigue con el "
            "pedido para mandarle uno nuevo."
        )

    codigo_dado = "".join(c for c in entrada.codigo if c.isdigit())
    if codigo_dado != pedido.dosfa_codigo:
        pedido.dosfa_intentos += 1
        ctx.backend.guardar_pedido(pedido)
        if pedido.dosfa_intentos >= ctx.config.otp_max_intentos:
            return (
                "Demasiados intentos fallidos. Dile que un asesor humano lo va "
                "a contactar para verificarlo por otro medio."
            )
        return "Ese código no es correcto. Que lo revise y lo escriba de nuevo."

    pedido.dosfa_verificado = True
    ctx.backend.guardar_pedido(pedido)

    # El código certifica que es la persona de contacto ANTES de entregarle
    # la factura, no solo antes de despachar: si ya pagó pero factura_numero
    # sigue vacío, procesar_pago se quedó esperando este código.
    if pedido.estado == EstadoPedido.PAGADO and not pedido.factura_numero:
        mensajes = await facturar_y_notificar(ctx.config, ctx.backend, pedido)
        return (
            "Código verificado, ya se le generó la factura y el pedido va en "
            "despacho. Avísale al cliente en corto.",
            mensajes,
        )

    if pedido.estado in (EstadoPedido.PAGADO, EstadoPedido.FACTURADO) and not pedido.despachado:
        mensajes = iniciar_despacho(ctx.config, ctx.backend, pedido)
        return (
            "Código verificado, el pedido ya está en despacho. Avísale al "
            "cliente en corto.",
            mensajes,
        )

    return "Código verificado. Cuando el pago quede confirmado, despachamos de una."


def herramientas() -> list[Herramienta]:
    return [
        Herramienta(
            nombre="verificar_codigo_2fa",
            descripcion=(
                "Valida el código de verificación de 6 dígitos que le llegó al "
                "cliente por correo. Úsala en cuanto el cliente te dé un número "
                "de 6 dígitos después de haber registrado un pedido."
            ),
            esquema=EntradaVerificarOTP,
            ejecutar=_verificar,
        )
    ]
