"""Backend en memoria: la demo que corre sin una sola credencial.

Sirve para dos cosas: probar todo el sistema en local (`MODO_SIMULADO=true`) y
para que los tests no dependan de Google ni de Odoo.
"""

from __future__ import annotations

from ..modelos import Carrito, Cliente, Envio, LineaPedido, Pedido, Producto, ahora
from .base import Backend

# Catálogo semilla. Los cinco primeros son los de la hoja real; los otros dos
# existen para que la búsqueda por "balatas" o "filtros" tenga más de un
# resultado y se note que filtra de verdad.
CATALOGO_DEMO: list[dict] = [
    {"default_code": "FIL-TOY-01", "name": "Filtro de aceite Toyota", "list_price": 85, "stock_real": 60},
    {"default_code": "DOT4-1L", "name": "Líquido frenos DOT 4 1L", "list_price": 95, "stock_real": 80},
    {"default_code": "BUJ-NGK-01", "name": "Bujía estándar NGK", "list_price": 45, "stock_real": 200},
    {"default_code": "AMO-JT-TR", "name": "Amortiguador trasero Jetta", "list_price": 890, "stock_real": 12},
    {"default_code": "BAL-NV-01", "name": "Balata delantera Nissan Versa", "list_price": 320, "stock_real": 45},
    {"default_code": "BAL-NV-02", "name": "Balata trasera Nissan Versa", "list_price": 280, "stock_real": 30},
    {"default_code": "FIL-AIR-01", "name": "Filtro de aire Chevrolet Spark", "list_price": 70, "stock_real": 25},
]


class BackendMemoria(Backend):
    nombre = "memoria"

    def __init__(self, productos: list[Producto] | None = None) -> None:
        self._productos: list[Producto] = productos or [
            Producto(**p) for p in CATALOGO_DEMO
        ]
        self._clientes: dict[str, Cliente] = {}
        self._carritos: dict[str, list[LineaPedido]] = {}
        self._carritos_fecha: dict[str, object] = {}
        self._pedidos: dict[str, Pedido] = {}
        self._envios: dict[str, Envio] = {}

    # --- catálogo -------------------------------------------------------------
    def listar_productos(self) -> list[Producto]:
        return [p.model_copy(deep=True) for p in self._productos]

    def reemplazar_productos(self, productos: list[Producto]) -> int:
        self._productos = [p.model_copy(deep=True) for p in productos]
        return len(self._productos)

    # --- clientes -------------------------------------------------------------
    def listar_clientes(self) -> list[Cliente]:
        return [c.model_copy(deep=True) for c in self._clientes.values()]

    def guardar_cliente(self, cliente: Cliente) -> None:
        # La clave es la identidad, así el cliente anónimo también persiste.
        self._clientes[cliente.identidad] = cliente.model_copy(deep=True)

    # --- carrito --------------------------------------------------------------
    def leer_carrito(self, telefono: str) -> Carrito:
        lineas = [l.model_copy(deep=True) for l in self._carritos.get(telefono, [])]
        return Carrito(
            telefono=telefono,
            lineas=[l for l in lineas if l.qty > 0],
            actualizado_en=self._carritos_fecha.get(telefono),  # type: ignore[arg-type]
        )

    def escribir_carrito(self, carrito: Carrito) -> None:
        self._carritos[carrito.telefono] = [
            l.model_copy(deep=True) for l in carrito.lineas if l.qty > 0
        ]
        self._carritos_fecha[carrito.telefono] = carrito.actualizado_en or ahora()

    # --- pedidos --------------------------------------------------------------
    def listar_pedidos(self, telefono: str | None = None) -> list[Pedido]:
        salida = [p.model_copy(deep=True) for p in self._pedidos.values()]
        if telefono:
            salida = [p for p in salida if p.telefono == telefono]
        return sorted(salida, key=lambda p: p.creado_en)

    def guardar_pedido(self, pedido: Pedido) -> None:
        self._pedidos[pedido.pedido_id] = pedido.model_copy(deep=True)

    # --- envíos ---------------------------------------------------------------
    def listar_envios(self, telefono: str | None = None) -> list[Envio]:
        salida = [e.model_copy(deep=True) for e in self._envios.values()]
        if telefono:
            salida = [e for e in salida if e.telefono == telefono]
        return sorted(salida, key=lambda e: e.creado_en)

    def guardar_envio(self, envio: Envio) -> None:
        self._envios[envio.pedido_id] = envio.model_copy(deep=True)
