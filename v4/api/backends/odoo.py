"""Backend sobre Odoo por XML-RPC.

Este es el switch que se vende: el día que el cliente tenga Odoo de pago con
Ventas e Inventario, se pone `BACKEND=odoo` y sus cuatro credenciales en el
`.env`. El bot no cambia ni una línea.

Qué mapea a qué:
    productos → product.product        (necesita Ventas)
    clientes  → res.partner            (viene en todos los planes)
    pedidos   → sale.order             (necesita Ventas)
    envíos    → stock.picking          (necesita Inventario)

El carrito no existe como concepto en Odoo, así que se delega en un almacén
local (la hoja o memoria). Es la única pieza que no viaja a Odoo, y es la
correcta: un carrito a medio armar no debería ensuciar el ERP.
"""

from __future__ import annotations

import logging
import xmlrpc.client

from ..modelos import (
    Carrito,
    Cliente,
    Envio,
    EstadoEnvio,
    EstadoPedido,
    LineaPedido,
    Pedido,
    Producto,
    ahora,
)
from .base import Backend

log = logging.getLogger(__name__)

# Estados de stock.picking → nuestros estados de envío.
MAPA_PICKING = {
    "draft": EstadoEnvio.CONFIRMADO,
    "waiting": EstadoEnvio.CONFIRMADO,
    "confirmed": EstadoEnvio.PREPARANDO,
    "assigned": EstadoEnvio.EN_RUTA,
    "done": EstadoEnvio.ENTREGADO_PENDIENTE,
    "cancel": EstadoEnvio.RECIBIDO_NO,
}


class BackendOdoo(Backend):
    nombre = "odoo"

    def __init__(self, url: str, db: str, usuario: str, password: str,
                 almacen_carritos: Backend) -> None:
        if not all([url, db, usuario, password]):
            raise ValueError(
                "Faltan credenciales de Odoo: ODOO_URL, ODOO_DB, ODOO_USUARIO, ODOO_PASSWORD"
            )
        self.url = url.rstrip("/")
        self.db = db
        self.usuario = usuario
        self.password = password
        # Carritos y (si se quiere) clientes siguen viviendo fuera de Odoo.
        self.almacen = almacen_carritos
        self._uid: int | None = None
        self._modelos = None

    # --- plomería -------------------------------------------------------------
    def _conectar(self):
        if self._modelos is not None and self._uid:
            return self._uid, self._modelos
        common = xmlrpc.client.ServerProxy(f"{self.url}/xmlrpc/2/common")
        uid = common.authenticate(self.db, self.usuario, self.password, {})
        if not uid:
            raise RuntimeError("Odoo rechazó las credenciales")
        self._uid = uid
        self._modelos = xmlrpc.client.ServerProxy(f"{self.url}/xmlrpc/2/object")
        return self._uid, self._modelos

    def _llamar(self, modelo: str, metodo: str, args: list, kwargs: dict | None = None):
        uid, api = self._conectar()
        return api.execute_kw(self.db, uid, self.password, modelo, metodo, args, kwargs or {})

    # --- catálogo -------------------------------------------------------------
    def listar_productos(self) -> list[Producto]:
        filas = self._llamar(
            "product.product",
            "search_read",
            [[["sale_ok", "=", True], ["default_code", "!=", False]]],
            {"fields": ["default_code", "name", "list_price", "qty_available"], "limit": 500},
        )
        return [
            Producto(
                default_code=str(f.get("default_code") or "").strip(),
                name=str(f.get("name") or "").strip(),
                list_price=float(f.get("list_price") or 0),
                stock_real=int(f.get("qty_available") or 0),
            )
            for f in filas
            if f.get("default_code")
        ]

    def reemplazar_productos(self, productos: list[Producto]) -> int:
        # Con Odoo activo, Odoo es la fuente de verdad. El webhook de sync deja
        # de tener sentido y no se escribe nada hacia atrás.
        log.info("BACKEND=odoo: se ignora el sync de stock, Odoo manda")
        return 0

    # --- clientes -------------------------------------------------------------
    def listar_clientes(self) -> list[Cliente]:
        filas = self._llamar(
            "res.partner",
            "search_read",
            [[["phone", "!=", False]]],
            {"fields": ["name", "phone", "mobile", "street", "comment"], "limit": 500},
        )
        salida = []
        for f in filas:
            telefono = str(f.get("mobile") or f.get("phone") or "").strip()
            if not telefono:
                continue
            salida.append(
                Cliente(
                    telefono=telefono,
                    nombre=str(f.get("name") or "").strip(),
                    direccion=str(f.get("street") or "").strip(),
                    # El chat_id se guarda en las notas del contacto: es el único
                    # campo libre que existe sin instalar un módulo a medida.
                    chat_id=str(f.get("comment") or "").strip(),
                )
            )
        return salida

    def guardar_cliente(self, cliente: Cliente) -> None:
        existentes = self._llamar(
            "res.partner", "search", [[["phone", "=", cliente.telefono]]], {"limit": 1}
        )
        valores = {
            "name": cliente.nombre or cliente.telefono,
            "phone": cliente.telefono,
            "comment": cliente.chat_id,
        }
        if cliente.direccion:
            valores["street"] = cliente.direccion
        if existentes:
            self._llamar("res.partner", "write", [existentes, valores])
        else:
            self._llamar("res.partner", "create", [valores])

    def _id_partner(self, telefono: str) -> int | None:
        encontrados = self._llamar(
            "res.partner", "search", [[["phone", "=", telefono]]], {"limit": 1}
        )
        return encontrados[0] if encontrados else None

    # --- carrito (fuera de Odoo, a propósito) ---------------------------------
    def leer_carrito(self, telefono: str) -> Carrito:
        return self.almacen.leer_carrito(telefono)

    def escribir_carrito(self, carrito: Carrito) -> None:
        self.almacen.escribir_carrito(carrito)

    # --- pedidos --------------------------------------------------------------
    def listar_pedidos(self, telefono: str | None = None) -> list[Pedido]:
        dominio: list = []
        if telefono:
            dominio.append(["partner_id.phone", "=", telefono])
        filas = self._llamar(
            "sale.order",
            "search_read",
            [dominio],
            {"fields": ["name", "partner_id", "state", "amount_total", "create_date"],
             "limit": 200},
        )
        salida = []
        for f in filas:
            estado = (
                EstadoPedido.FACTURADO
                if f.get("state") == "sale"
                else EstadoPedido.CANCELADO
                if f.get("state") == "cancel"
                else EstadoPedido.PENDIENTE_PAGO
            )
            partner = f.get("partner_id") or [0, ""]
            salida.append(
                Pedido(
                    pedido_id=str(f.get("name") or ""),
                    telefono=telefono or "",
                    cliente=str(partner[1] if len(partner) > 1 else ""),
                    estado=estado,
                    creado_en=ahora(),
                )
            )
        return salida

    def guardar_pedido(self, pedido: Pedido) -> None:
        partner_id = self._id_partner(pedido.telefono)
        if not partner_id:
            partner_id = self._llamar(
                "res.partner",
                "create",
                [{"name": pedido.cliente or pedido.telefono, "phone": pedido.telefono}],
            )

        existentes = self._llamar(
            "sale.order", "search", [[["client_order_ref", "=", pedido.pedido_id]]],
            {"limit": 1},
        )
        if existentes:
            if pedido.estado == EstadoPedido.FACTURADO:
                self._llamar("sale.order", "action_confirm", [existentes])
            return

        lineas = []
        for l in pedido.lineas:
            productos = self._llamar(
                "product.product", "search", [[["default_code", "=", l.default_code]]],
                {"limit": 1},
            )
            if not productos:
                continue
            lineas.append((0, 0, {
                "product_id": productos[0],
                "product_uom_qty": l.qty,
                "price_unit": l.precio_unitario,
            }))

        self._llamar("sale.order", "create", [{
            "partner_id": partner_id,
            "client_order_ref": pedido.pedido_id,
            "order_line": lineas,
        }])

    # --- envíos ---------------------------------------------------------------
    def listar_envios(self, telefono: str | None = None) -> list[Envio]:
        dominio: list = [["picking_type_code", "=", "outgoing"]]
        if telefono:
            dominio.append(["partner_id.phone", "=", telefono])
        filas = self._llamar(
            "stock.picking",
            "search_read",
            [dominio],
            {"fields": ["name", "origin", "state", "carrier_tracking_ref",
                        "scheduled_date", "partner_id"], "limit": 200},
        )
        salida = []
        for f in filas:
            salida.append(
                Envio(
                    pedido_id=str(f.get("origin") or f.get("name") or ""),
                    telefono=telefono or "",
                    estado=MAPA_PICKING.get(str(f.get("state")), EstadoEnvio.CONFIRMADO),
                    numero_guia=str(f.get("carrier_tracking_ref") or ""),
                    creado_en=ahora(),
                )
            )
        return salida

    def guardar_envio(self, envio: Envio) -> None:
        # Con Inventario activo, el picking lo crea Odoo al confirmar la venta.
        # Acá solo se refleja la guía si la tenemos.
        if not envio.numero_guia:
            return
        pickings = self._llamar(
            "stock.picking", "search", [[["origin", "=", envio.pedido_id]]], {"limit": 1}
        )
        if pickings:
            self._llamar(
                "stock.picking", "write",
                [pickings, {"carrier_tracking_ref": envio.numero_guia}],
            )
