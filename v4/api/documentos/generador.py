"""Los tres documentos del ciclo de venta, sobre el mismo motor de PDF."""

from __future__ import annotations

from ..config import Config
from ..modelos import LineaPedido, Pedido, ahora
from .pdf import DatosDocumento, LineaDocumento, generar


def _lineas(lineas: list[LineaPedido]) -> list[LineaDocumento]:
    return [
        LineaDocumento(
            referencia=l.default_code,
            descripcion=l.name,
            cantidad=l.qty,
            precio=l.precio_unitario,
            subtotal=l.subtotal,
        )
        for l in lineas
    ]


def _base(config: Config, titulo: str, numero: str, cliente: str,
          contacto: str, lineas: list[LineaPedido]) -> DatosDocumento:
    return DatosDocumento(
        titulo=titulo,
        numero=numero,
        fecha=ahora().strftime("%Y-%m-%d %H:%M"),
        negocio=config.negocio_nombre,
        negocio_nit=config.negocio_nit,
        negocio_direccion=config.negocio_direccion,
        cliente=cliente or "Cliente",
        contacto=contacto,
        lineas=_lineas(lineas),
        moneda=config.moneda,
    )


def cotizacion(config: Config, numero: str, cliente: str, contacto: str,
               lineas: list[LineaPedido]) -> tuple[bytes, str]:
    datos = _base(config, "COTIZACIÓN", numero, cliente, contacto, lineas)
    datos.notas = ["Cotización válida por 8 días."]
    datos.pie = "Precios sujetos a disponibilidad de inventario."
    return generar(datos), f"{numero}.pdf"


def comprobante_pedido(config: Config, pedido: Pedido) -> tuple[bytes, str]:
    datos = _base(
        config, "COMPROBANTE DE PEDIDO", pedido.pedido_id,
        pedido.cliente, pedido.telefono, pedido.lineas,
    )
    datos.direccion_entrega = pedido.direccion_entrega
    datos.notas = [
        "Estado: PENDIENTE DE PAGO.",
        f"Para pagar: {config.datos_pago}",
        "Cuando pague, envíe la foto del comprobante por este mismo chat.",
    ]
    datos.pie = "Este documento no es una factura. La factura se emite al confirmar el pago."
    return generar(datos), f"{pedido.pedido_id}.pdf"


def factura(config: Config, pedido: Pedido, numero: str) -> tuple[bytes, str]:
    datos = _base(
        config, "FACTURA", numero, pedido.cliente, pedido.telefono, pedido.lineas
    )
    datos.direccion_entrega = pedido.direccion_entrega
    datos.iva_pct = config.iva_pct
    datos.notas = [
        f"Pedido: {pedido.pedido_id}",
        "Estado: PAGADO.",
    ]
    if pedido.pago_referencia:
        datos.notas.append(f"Referencia de pago: {pedido.pago_referencia}")
    datos.pie = config.factura_leyenda
    return generar(datos), f"{numero}.pdf"
