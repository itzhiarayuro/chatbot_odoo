"""Seguimiento de envíos y confirmación de recibido.

Todo filtra por el teléfono que puso el sistema en el contexto, nunca por uno
que proponga el modelo: un cliente no puede consultar el envío de otro.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from ..logistica import simulador
from ..modelos import ESTADOS_ENVIO_CERRADOS, Mensaje
from .registro import Contexto, Herramienta


class EntradaConsultarEnvio(BaseModel):
    pedido_id: str = Field(
        default="",
        description="Número de pedido concreto. Vacío para ver los envíos en curso.",
    )


def _consultar_envio(entrada: EntradaConsultarEnvio, ctx: Contexto) -> str:
    falta = ctx.exige_telefono()
    if falta:
        return falta

    envios = ctx.backend.listar_envios(ctx.telefono)
    if entrada.pedido_id:
        envios = [e for e in envios if e.pedido_id == entrada.pedido_id.strip()]

    if not envios:
        return "Este cliente no tiene envíos registrados."

    abiertos = [e for e in envios if not e.cerrado]
    mostrar = abiertos or envios[-2:]
    return "\n\n".join(simulador.describir(e, ctx.config) for e in mostrar)


class EntradaConfirmarEntrega(BaseModel):
    recibido: bool = Field(
        description="True si el cliente dice que sí le llegó, False si dice que no."
    )
    pedido_id: str = Field(
        default="", description="Pedido concreto. Vacío para el envío pendiente."
    )
    nota: str = Field(
        default="", description="Lo que dijo el cliente si algo salió mal."
    )


def _confirmar_entrega(entrada: EntradaConfirmarEntrega, ctx: Contexto):
    falta = ctx.exige_telefono()
    if falta:
        return falta

    envios = ctx.backend.listar_envios(ctx.telefono)
    if entrada.pedido_id:
        candidatos = [e for e in envios if e.pedido_id == entrada.pedido_id.strip()]
    else:
        candidatos = [e for e in envios if e.estado not in ESTADOS_ENVIO_CERRADOS]

    if not candidatos:
        return "No hay ningún envío pendiente de confirmar para este cliente."

    if len(candidatos) > 1 and not entrada.pedido_id:
        # Sin pedido_id, tomar el último de la lista confirmaba el envío
        # equivocado cuando el cliente tenía más de un pedido en tránsito a
        # la vez ("sí me llegó" sin aclarar cuál) — se pide el número en vez
        # de adivinar.
        numeros = ", ".join(e.pedido_id for e in candidatos)
        return (
            f"Tiene más de un pedido en tránsito ({numeros}). "
            "¿Cuál de estos le llegó?"
        )

    envio = candidatos[-1]
    simulador.confirmar_recibido(envio, entrada.recibido, entrada.nota)
    ctx.backend.guardar_envio(envio)

    avisos = []
    if not entrada.recibido and ctx.config.vendedor_destino:
        avisos.append(
            Mensaje(
                canal=ctx.config.vendedor_canal or ctx.canal,
                destino=ctx.config.vendedor_destino,
                tipo="texto",
                texto=(
                    f"⚠️ El cliente {ctx.telefono} dice que NO recibió el pedido "
                    f"{envio.pedido_id}. Nota: {entrada.nota or 'sin detalle'}."
                ),
            )
        )

    if entrada.recibido:
        return (
            f"Entrega del pedido {envio.pedido_id} confirmada. Agradécele en corto "
            "y ofrécele ayuda para la próxima.",
            avisos,
        )
    return (
        f"Quedó registrado que el pedido {envio.pedido_id} NO llegó. Discúlpate, "
        "dile que un asesor lo contacta ya, y no prometas plazos.",
        avisos,
    )


def herramientas() -> list[Herramienta]:
    return [
        Herramienta(
            nombre="consultar_envio",
            descripcion=(
                "Dice dónde va el pedido del cliente, cuánto falta y el enlace con "
                "la ubicación. Úsala cuando pregunte por su envío, su guía o cuándo llega."
            ),
            esquema=EntradaConsultarEnvio,
            ejecutar=_consultar_envio,
        ),
        Herramienta(
            nombre="confirmar_entrega",
            descripcion=(
                "Registra si el cliente recibió o no el pedido. Úsala cuando responda "
                "a la pregunta de confirmación de entrega."
            ),
            esquema=EntradaConfirmarEntrega,
            ejecutar=_confirmar_entrega,
        ),
    ]
