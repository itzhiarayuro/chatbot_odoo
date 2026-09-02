"""Carrito persistente.

El cliente cierra el chat, vuelve al otro día, y su pedido sigue armado. Es lo
que convierte una conversación perdida en una venta.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from ..eventos.modelos import TipoEvento
from ..modelos import Carrito, LineaPedido, ahora, redondear
from ..precios import precio_para
from .catalogo import buscar, buscar_uno
from .registro import Contexto, Herramienta


def resumir(carrito: Carrito, moneda: str) -> str:
    if carrito.vacio:
        return "El carrito está vacío."
    lineas = [
        f"{l.qty} x {l.name} ({l.default_code}) = {moneda}{l.subtotal:,.0f}"
        for l in carrito.lineas
    ]
    return "\n".join(lineas) + f"\nTotal: {moneda}{carrito.total:,.0f}"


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

    if entrada.accion == "quitar":
        carrito.lineas = otras
        carrito.actualizado_en = ahora()
        ctx.backend.escribir_carrito(carrito)
        return f"Quité {producto.name} del carrito.\n{resumir(carrito, moneda)}"

    # Bug reportado: "dame 10" terminaba registrado como 1 unidad. Una causa
    # era acá — si el modelo llamaba "agregar" sin pasar qty (o con qty=0),
    # esto se interpretaba como "quitar" y la cantidad real del cliente se
    # perdía en silencio. Ahora "agregar" con qty inválida NUNCA borra la
    # línea: se pide la cantidad explícitamente en vez de adivinar 1 o 0.
    if entrada.qty <= 0:
        return f"¿Cuántas unidades de {producto.name} necesita?"

    # No se deja apartar más de lo que hay. Se avisa con el número real.
    if entrada.qty > producto.disponible:
        return (
            f"Solo hay {producto.disponible} de {producto.name} "
            f"({producto.default_code}). Ofrece esa cantidad o una alternativa."
        )

    # Precio especial del cliente (si tiene condiciones comerciales); si no,
    # es el de lista. Así el carrito cobra lo mismo que verá en el pedido.
    cond = ctx.backend.obtener_condiciones(ctx.cliente.id_cliente)
    otras.append(
        LineaPedido(
            default_code=producto.default_code,
            name=producto.name,
            qty=entrada.qty,
            precio_unitario=precio_para(producto.list_price, cond),
        )
    )
    total_antes = carrito.total
    carrito.lineas = otras
    carrito.actualizado_en = ahora()
    ctx.backend.escribir_carrito(carrito)
    ctx.registro.emitir_de_cliente(
        TipoEvento.CARRITO_ACTUALIZADO,
        ctx.cliente,
        actor="cliente",
        metadata={
            "accion": "agregar",
            "referencia": producto.default_code,
            "qty": entrada.qty,
            "total_antes": total_antes,
            "total_despues": carrito.total,
            # El delta es lo que permite medir cuánto sumó de verdad una
            # sugerencia aceptada, en vez de acreditarle el pedido entero.
            "delta": redondear(carrito.total - total_antes),
        },
    )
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
