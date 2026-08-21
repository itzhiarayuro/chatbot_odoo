"""La interfaz que hace posible el switch a Odoo.

Todo el negocio habla contra `Backend`. Hoy detrás hay una hoja de Google;
mañana, con `BACKEND=odoo`, hay un Odoo de pago. Ningún otro archivo cambia.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from ..modelos import Carrito, Cliente, Envio, Pedido, Producto


class Backend(ABC):
    """Contrato mínimo que cualquier almacén debe cumplir."""

    nombre: str = "base"

    # --- catálogo -------------------------------------------------------------
    @abstractmethod
    def listar_productos(self) -> list[Producto]: ...

    @abstractmethod
    def reemplazar_productos(self, productos: list[Producto]) -> int:
        """Sustituye el catálogo completo. Lo usa el sync de stock desde Odoo."""

    def refrescar_cache(self) -> None:
        """Mantenimiento opcional: releer del almacén lo que valga la pena tener
        caliente en memoria (el catálogo). Los backends con lectura lenta
        (Sheets) la implementan; los de memoria no la necesitan — no-op."""

    # --- clientes -------------------------------------------------------------
    @abstractmethod
    def listar_clientes(self) -> list[Cliente]: ...

    @abstractmethod
    def guardar_cliente(self, cliente: Cliente) -> None: ...

    def obtener_cliente_por_telefono(self, telefono: str) -> Cliente | None:
        telefono = (telefono or "").strip()
        if not telefono:
            return None
        for c in self.listar_clientes():
            if c.telefono == telefono:
                return c
        return None

    def obtener_cliente_por_chat(self, canal: str, chat_id: str) -> Cliente | None:
        chat_id = str(chat_id or "").strip()
        if not chat_id:
            return None
        for c in self.listar_clientes():
            if c.chat_id == chat_id and c.canal == canal:
                return c
        return None

    # --- carrito --------------------------------------------------------------
    @abstractmethod
    def leer_carrito(self, telefono: str) -> Carrito: ...

    @abstractmethod
    def escribir_carrito(self, carrito: Carrito) -> None:
        """Guarda el carrito completo del cliente (reemplaza lo que hubiera)."""

    # --- pedidos --------------------------------------------------------------
    @abstractmethod
    def listar_pedidos(self, telefono: str | None = None) -> list[Pedido]: ...

    @abstractmethod
    def guardar_pedido(self, pedido: Pedido) -> None:
        """Crea o actualiza según exista `pedido_id`."""

    def obtener_pedido(self, pedido_id: str) -> Pedido | None:
        for p in self.listar_pedidos():
            if p.pedido_id == pedido_id:
                return p
        return None

    # --- envíos ---------------------------------------------------------------
    @abstractmethod
    def listar_envios(self, telefono: str | None = None) -> list[Envio]: ...

    @abstractmethod
    def guardar_envio(self, envio: Envio) -> None: ...

    def obtener_envio(self, pedido_id: str) -> Envio | None:
        for e in self.listar_envios():
            if e.pedido_id == pedido_id:
                return e
        return None

    # --- utilidades comunes ---------------------------------------------------
    def siguiente_consecutivo(self, prefijo: str, existentes: list[str]) -> str:
        """Numeración legible y continua: PED-000001, FAC-000001…"""
        mayor = 0
        for valor in existentes:
            texto = str(valor or "")
            if not texto.startswith(prefijo):
                continue
            cola = texto[len(prefijo) :].lstrip("-")
            if cola.isdigit():
                mayor = max(mayor, int(cola))
        return f"{prefijo}-{mayor + 1:06d}"
