"""Carrito persistente.

El cliente cierra el chat, vuelve al otro día, y su pedido sigue armado. Es lo
que convierte una conversación perdida en una venta.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from ..modelos import Carrito, LineaPedido, ahora
from .catalogo import buscar, buscar_uno
from .registro import Contexto, Herramienta


def resumir(carrito: Carrito, moneda: str) -> str:
    if carrito.vacio:
        return "El carrito está vacío."
    lineas = [
        f"{l.qty} x {l.name} ({l.default_code}) = {moneda}{l.subtotal:g}"
        for l in carrito.lineas
    ]
    return "\n".join(lineas) + f"\nTotal: {moneda}{carrito.total:g}"


class EntradaCarrito(BaseModel):
    accion: Literal["ver", "agregar", "quitar", "vaciar"] = Field(
        description="Qué hacer con el carrito."
    )
    default_code: str = Field(
        default="",
        description="Referencia exacta del inventario. Obligatoria para agregar o quitar.",
    )
    qty: int = Field(
        default=0,
        description=(
            "Cantidad TOTAL que debe quedar de ese producto, no un incremento. "
            "Si el cliente ya tenía 2 y pide una más, manda 3."
        ),
    )


def _carrito(entrada: EntradaCarrito, ctx: Contexto) -> str:
    falta = ctx.exige_telefono()
    if falta:
        return falta

    moneda = ctx.config.moneda
    carrito = ctx.backend.leer_carrito(ctx.telefono)

    if entrada.accion == "ver":
        return resumir(carrito, moneda)

    if entrada.accion == "vaciar":
        carrito.lineas = []
        carrito.actualizado_en = ahora()
        ctx.backend.escribir_carrito(carrito)
        return "Carrito vaciado."

    codigo = (entrada.default_code or "").strip()
    if not codigo:
        return "Falta la referencia (default_code) del producto."

    producto = buscar_uno(ctx.backend, codigo)
    if not producto:
        sugeridos, _ = buscar(ctx.backend, codigo, limite=3)
        pista = ""
        if sugeridos:
            pista = " ¿Alguna de estas? " + ", ".join(
                f"{p.name} ({p.default_code})" for p in sugeridos
            )
        return f"No existe la referencia {codigo}.{pista}"

    otras = [l for l in carrito.lineas if l.default_code != producto.default_code]

    if entrada.accion == "quitar" or entrada.qty <= 0:
        carrito.lineas = otras
        carrito.actualizado_en = ahora()
        ctx.backend.escribir_carrito(carrito)
        return f"Quité {producto.name} del carrito.\n{resumir(carrito, moneda)}"

    # No se deja apartar más de lo que hay. Se avisa con el número real.
    if entrada.qty > producto.disponible:
        return (
            f"Solo hay {producto.disponible} de {producto.name} "
            f"({producto.default_code}). Ofrece esa cantidad o una alternativa."
        )

    otras.append(
        LineaPedido(
            default_code=producto.default_code,
            name=producto.name,
            qty=entrada.qty,
            precio_unitario=producto.list_price,
        )
    )
    carrito.lineas = otras
    carrito.actualizado_en = ahora()
    ctx.backend.escribir_carrito(carrito)
    return f"Listo, quedaron {entrada.qty} de {producto.name}.\n{resumir(carrito, moneda)}"


def herramientas() -> list[Herramienta]:
    return [
        Herramienta(
            nombre="carrito",
            descripcion=(
                "Guarda el pedido en curso del cliente para que no se pierda. "
                "Úsala apenas el cliente diga que quiere algo, sin esperar a que "
                "confirme todo. 'ver' para revisarlo, 'agregar' con la cantidad "
                "total deseada, 'quitar' o 'vaciar'."
            ),
            esquema=EntradaCarrito,
            ejecutar=_carrito,
        )
    ]
