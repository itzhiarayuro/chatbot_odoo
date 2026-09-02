"""Recomendaciones sobre historial real, no sobre lo que se le ocurra al modelo.

Dos señales:
  recompra  — lo que este cliente ya compró antes y puede volver a necesitar.
  afinidad  — lo que otros clientes compraron en el mismo pedido junto a lo que
              este compró.

Todo se cruza contra existencias: no se sugiere lo que no hay.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from ..eventos.modelos import TipoEvento
from ..modelos import ESTADOS_QUE_RESERVAN
from .catalogo import productos_disponibles
from .registro import Contexto, Herramienta


class EntradaRecomendaciones(BaseModel):
    limite: int = Field(default=3, description="Cuántas sugerencias devolver (1 a 5).")


def _recomendar(entrada: EntradaRecomendaciones, ctx: Contexto) -> str:
    if not ctx.cliente.identificado:
        return "Sin teléfono no hay historial. Sugiere lo más vendido si hace falta."

    pedidos = [
        p for p in ctx.backend.listar_pedidos() if p.estado in ESTADOS_QUE_RESERVAN
    ]
    mios = {
        l.default_code
        for p in pedidos
        if p.telefono == ctx.telefono
        for l in p.lineas
    }

    if not mios:
        return "Este cliente no tiene compras previas. No inventes historial."

    # Afinidad: qué acompañó a lo que este cliente ya compró, en pedidos de otros.
    afines: dict[str, int] = {}
    for pedido in pedidos:
        if pedido.telefono == ctx.telefono:
            continue
        codigos = {l.default_code for l in pedido.lineas}
        if not (codigos & mios):
            continue
        for codigo in codigos - mios:
            afines[codigo] = afines.get(codigo, 0) + 1

    catalogo = {p.default_code: p for p in productos_disponibles(ctx.backend)}
    limite = max(1, min(5, entrada.limite))
    sugerencias: list[str] = []
    # Qué se ofreció y por qué. Es lo que después permite saber si una venta
    # fue cruzada (afinidad: algo que el cliente no pidió) o recompra — sin
    # esto, "venta incremental" sería una cifra sin respaldo.
    ofrecidos: list[dict] = []

    for codigo in sorted(afines, key=lambda c: -afines[c]):
        producto = catalogo.get(codigo)
        if producto and producto.disponible > 0:
            sugerencias.append(
                f"{producto.name} ({codigo}) a {ctx.config.moneda}{producto.list_price:,.0f} "
                f"— otros clientes lo llevan junto con lo que él compra"
            )
            ofrecidos.append({"referencia": codigo, "motivo": "afinidad"})
        if len(sugerencias) >= limite:
            break

    for codigo in mios:
        if len(sugerencias) >= limite:
            break
        producto = catalogo.get(codigo)
        if producto and producto.disponible > 0:
            sugerencias.append(
                f"{producto.name} ({codigo}) a {ctx.config.moneda}{producto.list_price:,.0f} "
                f"— ya lo había comprado antes"
            )
            ofrecidos.append({"referencia": codigo, "motivo": "recompra"})

    if not sugerencias:
        return "No hay nada relevante que sugerir con existencias hoy."

    ctx.registro.emitir_de_cliente(
        TipoEvento.CROSS_SELL_OFRECIDO,
        ctx.cliente,
        actor="ia",
        metadata={"ofrecidos": ofrecidos},
    )
    return "\n".join(sugerencias) + "\nMenciona máximo dos, en la conversación, sin lista."


def herramientas() -> list[Herramienta]:
    return [
        Herramienta(
            nombre="recomendaciones",
            descripcion=(
                "Sugerencias basadas en lo que este cliente ya compró y en lo que "
                "otros clientes llevan junto con eso. Úsala al saludar a un cliente "
                "conocido o cuando pida consejo."
            ),
            esquema=EntradaRecomendaciones,
            ejecutar=_recomendar,
        )
    ]
