"""Precio especial por cliente y cálculo de flete — en un solo lugar.

El precio que ve y paga un cliente puede no ser el de lista: sus
`CondicionesComerciales` traen un `ajuste_precio_pct` (negativo = descuento,
positivo = recargo). Y al total de productos se le suma el flete, que depende
de la bodega que despacha. Centralizar ambos cálculos evita que el catálogo
muestre un precio y el carrito cobre otro.
"""

from __future__ import annotations

from .config import Config
from .logistica.bodegas import Bodega
from .modelos import CondicionesComerciales, redondear


def precio_para(list_price: float, condiciones: CondicionesComerciales | None) -> float:
    """Precio de lista ajustado por las condiciones del cliente.

    Sin condiciones (o ajuste 0) devuelve el precio de lista tal cual. Nunca
    baja de 0, por si alguien carga un descuento absurdo."""
    if not condiciones or not condiciones.ajuste_precio_pct:
        return redondear(list_price)
    ajustado = list_price * (1 + condiciones.ajuste_precio_pct / 100)
    return redondear(max(0.0, ajustado))


def calcular_flete(subtotal: float, config: Config, bodega: Bodega | None = None) -> float:
    """Flete sobre el subtotal de productos.

    Hoy es un porcentaje plano (`FLETE_PCT`), un placeholder honesto mientras
    no exista la integración real con Odoo, que es quien calcula el flete final
    según condiciones comerciales y transportadora. El parámetro `bodega` ya
    entra en la firma para cuando el flete dependa del origen del despacho sin
    tener que tocar a todos los llamadores.
    """
    if subtotal <= 0:
        return 0.0
    return redondear(subtotal * config.flete_pct / 100)
