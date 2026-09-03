"""Verificación del código de 2FA (Fase 6).

Separado de `pedidos.py` porque no crea nada: solo valida un código contra
el que ya se generó al registrar el pedido, y si el pago ya estaba
confirmado, libera el despacho que quedó en espera.
"""

from __future__ import annotations

import hmac
import secrets

from pydantic import BaseModel, Field

from ..ciclo import facturar_y_notificar, iniciar_despacho
from ..eventos.modelos import TipoEvento
from ..modelos import EstadoPedido, Mensaje, ahora
from ..seguridad.otp import enviar_codigo, expira_en, generar_codigo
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


class EntradaReenviarOTP(BaseModel):
    pedido_id: str = Field(
        default="",
        description="Si el cliente lo menciona. Si no, se usa su pedido más reciente.",
    )


def _pedido_objetivo_reenvio(ctx: Contexto, pedido_id: str):
    """A diferencia de _pedido_objetivo (que solo mira pedidos con un código
    pendiente de verificar), acá hace falta encontrar el pedido AUNQUE ya
    esté verificado (para poder decir 'ya estaba verificado' en vez de 'no
    tengo pedido') o aunque nunca se haya generado código todavía (para
    poder decir 'no tengo correo registrado')."""
    pedidos = ctx.backend.listar_pedidos(ctx.telefono)
    if pedido_id:
        return next((p for p in pedidos if p.pedido_id == pedido_id), None)
    if not pedidos:
        return None
    pendientes = [p for p in pedidos if not p.dosfa_verificado]
    candidatos = pendientes or pedidos
    candidatos.sort(key=lambda p: p.creado_en, reverse=True)
    return candidatos[0]


def _reenviar(entrada: EntradaReenviarOTP, ctx: Contexto):
    pedido = _pedido_objetivo_reenvio(ctx, entrada.pedido_id.strip())
    if not pedido:
        return "No tengo un pedido suyo esperando código de verificación."
    if pedido.dosfa_verificado:
        return "Ese pedido ya estaba verificado, no hace falta otro código."
    if not ctx.cliente.correo:
        return (
            "No tengo un correo registrado para este cliente, así que no puedo "
            "mandarle un código nuevo. Pídele el correo antes de seguir."
        )

    # Tope de códigos NUEVOS por pedido (Fase 6+): reenviar_codigo_2fa antes
    # reiniciaba dosfa_intentos sin límite — equivocarse o dejar vencer un
    # código no costaba nada, bastaba pedir otro, con otros
    # OTP_MAX_INTENTOS de adivinanza cada vez. Reportado en vivo: un cliente
    # pidió códigos nuevos repetidamente sin ningún tope.
    if pedido.dosfa_reenvios >= ctx.config.otp_max_reenvios:
        ctx.registro.emitir_de_cliente(
            TipoEvento.ESCALAMIENTO_HUMANO,
            ctx.cliente,
            actor="sistema",
            pedido_id=pedido.pedido_id,
            metadata={"motivo": "codigos_2fa_agotados", "reenvios": pedido.dosfa_reenvios},
        )
        mensajes = []
        if ctx.config.vendedor_destino:
            mensajes.append(
                Mensaje(
                    canal=ctx.config.vendedor_canal or ctx.canal,
                    destino=ctx.config.vendedor_destino,
                    tipo="texto",
                    texto=(
                        f"⚠️ Pedido {pedido.pedido_id} ({ctx.telefono}) agotó "
                        f"los {ctx.config.otp_max_reenvios} códigos de "
                        "verificación disponibles. Contáctalo para verificarlo "
                        "por otro medio."
                    ),
                )
            )
        return (
            "Ya se generaron todos los códigos de verificación disponibles "
            "para este pedido. Dile al cliente que un asesor humano lo va a "
            "contactar para verificarlo por otro medio — no le ofrezcas otro "
            "código ni llames de nuevo a esta herramienta para este pedido.",
            mensajes,
        )

    codigo = generar_codigo()
    pedido.dosfa_codigo = codigo
    pedido.dosfa_expira_en = expira_en(ctx.config)
    pedido.dosfa_intentos = 0
    pedido.dosfa_reenvios += 1
    ctx.backend.guardar_pedido(pedido)

    # enviar_codigo devuelve False si de verdad no salió (sin credenciales de
    # Gmail, SMTP caído, etc.) — el código quedó guardado igual, pero NUNCA
    # se le puede decir al cliente "se lo envié" si no salió: eso es la
    # alucinación exacta que este tool existe para evitar (ver verificar_codigo_2fa).
    enviado = enviar_codigo(ctx.config, ctx.cliente.correo, codigo, pedido.pedido_id)
    if not enviado:
        return (
            "Generé un código nuevo pero el envío por correo falló ahora mismo. "
            "No le digas al cliente que se lo mandaste — avísale que hubo un "
            "problema técnico y que un asesor humano lo va a contactar."
        )
    return (
        f"Código nuevo generado y enviado al correo {ctx.cliente.correo}. "
        "Dile al cliente que lo revise y te lo escriba aquí."
    )


async def _verificar(entrada: EntradaVerificarOTP, ctx: Contexto):
    pedido = _pedido_objetivo(ctx, entrada.pedido_id.strip())
    if not pedido:
        return "No tengo un pedido suyo esperando código de verificación."
    if pedido.dosfa_verificado:
        return "Ese pedido ya estaba verificado."

    # Bloqueo REAL, antes de comparar nada. El contador existía desde siempre
    # pero solo cambiaba el texto de la respuesta: la comparación de abajo se
    # ejecutaba igual, así que un código correcto se aceptaba después de
    # cualquier cantidad de fallos. Con 6 dígitos y sin tope, adivinarlo es
    # cuestión de insistir — y este es el factor que autoriza despachar un
    # pedido ya pagado.
    if pedido.dosfa_intentos >= ctx.config.otp_max_intentos:
        return (
            "Este pedido agotó los intentos de verificación y está bloqueado. "
            "Dile que un asesor humano lo va a contactar para verificarlo por "
            "otro medio — no le pidas el código otra vez."
        )

    if pedido.dosfa_expira_en and pedido.dosfa_expira_en < ahora():
        return (
            "Ese código venció. Si el cliente confirma que sigue con el pedido, "
            "usa la herramienta reenviar_codigo_2fa para mandarle uno nuevo — "
            "no le digas que se lo enviaste sin haber llamado esa herramienta."
        )

    codigo_dado = "".join(c for c in entrada.codigo if c.isdigit())
    # Comparación en tiempo constante: no filtrar el código por diferencias de
    # tiempo de respuesta, igual que _verificar_token en main.py.
    if not (pedido.dosfa_codigo and hmac.compare_digest(codigo_dado, pedido.dosfa_codigo)):
        pedido.dosfa_intentos += 1
        if pedido.dosfa_intentos >= ctx.config.otp_max_intentos:
            # Se quema el código: aunque el cliente lo acierte después, ya no
            # sirve. Para seguir hace falta uno nuevo (con su propio tope de
            # reenvíos) o un humano.
            #
            # OJO con dejarlo en "": `Pedido.requiere_2fa` es `bool(dosfa_codigo)`,
            # así que vaciarlo apagaría el requisito de 2FA del pedido entero y
            # `ciclo.procesar_pago` lo despacharía sin verificar — justo lo
            # contrario de bloquear. Por eso se reemplaza por un centinela
            # imposible: el código que escribe el cliente se filtra a dígitos,
            # y esto lleva letras, así que nunca puede coincidir.
            pedido.dosfa_codigo = f"bloqueado-{secrets.token_hex(8)}"
            ctx.backend.guardar_pedido(pedido)
            ctx.registro.emitir_de_cliente(
                TipoEvento.ESCALAMIENTO_HUMANO,
                ctx.cliente,
                actor="sistema",
                pedido_id=pedido.pedido_id,
                metadata={"motivo": "intentos_2fa_agotados",
                          "intentos": pedido.dosfa_intentos},
            )
            return (
                "Demasiados intentos fallidos. Dile que un asesor humano lo va "
                "a contactar para verificarlo por otro medio."
            )
        ctx.backend.guardar_pedido(pedido)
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
        ),
        Herramienta(
            nombre="reenviar_codigo_2fa",
            descripcion=(
                "Genera un código de verificación NUEVO y lo reenvía por correo, "
                "para cuando el código anterior venció o el cliente dice que "
                "nunca le llegó. NUNCA le digas al cliente que le reenviaste el "
                "código sin haber llamado esta herramienta primero — el mensaje "
                "que devuelve te dice si el envío salió de verdad o falló."
            ),
            esquema=EntradaReenviarOTP,
            ejecutar=_reenviar,
        ),
    ]
