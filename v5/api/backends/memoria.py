"""Backend en memoria: la demo que corre sin una sola credencial.

Sirve para dos cosas: probar todo el sistema en local (`MODO_SIMULADO=true`) y
para que los tests no dependan de Google ni de Odoo.
"""

from __future__ import annotations

from ..modelos import (
    Carrito,
    Cliente,
    CondicionesComerciales,
    Consentimiento,
    Envio,
    EstadoCliente,
    FichaCliente,
    LineaPedido,
    PagoParcial,
    Pedido,
    PerfilCliente,
    Producto,
    TipoCliente,
    TipoDocumento,
    ahora,
)
from .base import Backend

# Catálogo semilla. Los cinco primeros son los de la hoja real; los otros dos
# existen para que la búsqueda por "balatas" o "filtros" tenga más de un
# resultado y se note que filtra de verdad.
# Catálogo semilla con los datos de vehículo (marca/modelo/categoría/año) e
# imagen que trae el catálogo mayorista real. En producción estos campos llegan
# del Excel/Odoo del cliente; acá son representativos para que la búsqueda por
# vehículo y las imágenes se puedan probar de punta a punta.
CATALOGO_DEMO: list[dict] = [
    {"default_code": "FIL-TOY-01", "name": "Filtro de aceite Toyota", "list_price": 85, "stock_real": 60,
     "marca": "Toyota", "modelo": "Corolla", "categoria": "Filtros", "anio_desde": 2014, "anio_hasta": 2020,
     "imagen_url": "https://demo.latiendadelrepuesto.co/img/FIL-TOY-01.jpg"},
    {"default_code": "DOT4-1L", "name": "Líquido frenos DOT 4 1L", "list_price": 95, "stock_real": 80,
     "categoria": "Frenos", "imagen_url": "https://demo.latiendadelrepuesto.co/img/DOT4-1L.jpg"},
    {"default_code": "BUJ-NGK-01", "name": "Bujía estándar NGK", "list_price": 45, "stock_real": 200,
     "categoria": "Encendido", "imagen_url": "https://demo.latiendadelrepuesto.co/img/BUJ-NGK-01.jpg"},
    {"default_code": "AMO-JT-TR", "name": "Amortiguador trasero Jetta", "list_price": 890, "stock_real": 12,
     "marca": "Volkswagen", "modelo": "Jetta", "categoria": "Suspensión", "anio_desde": 2011, "anio_hasta": 2018,
     "imagen_url": "https://demo.latiendadelrepuesto.co/img/AMO-JT-TR.jpg"},
    {"default_code": "BAL-NV-01", "name": "Balata delantera Nissan Versa", "list_price": 320, "stock_real": 45,
     "marca": "Nissan", "modelo": "Versa", "categoria": "Frenos", "anio_desde": 2012, "anio_hasta": 2019,
     "imagen_url": "https://demo.latiendadelrepuesto.co/img/BAL-NV-01.jpg"},
    {"default_code": "BAL-NV-02", "name": "Balata trasera Nissan Versa", "list_price": 280, "stock_real": 30,
     "marca": "Nissan", "modelo": "Versa", "categoria": "Frenos", "anio_desde": 2012, "anio_hasta": 2019,
     "imagen_url": "https://demo.latiendadelrepuesto.co/img/BAL-NV-02.jpg"},
    {"default_code": "FIL-AIR-01", "name": "Filtro de aire Chevrolet Spark", "list_price": 70, "stock_real": 25,
     "marca": "Chevrolet", "modelo": "Spark", "categoria": "Filtros", "anio_desde": 2010, "anio_hasta": 2017,
     "imagen_url": "https://demo.latiendadelrepuesto.co/img/FIL-AIR-01.jpg"},
]


# Semilla Fase 1 — 2 crédito (1 activo, 1 bloqueado) + 3 contado.
# Correos placeholder: el usuario debe reemplazarlos por Gmail reales (Fase 6).
FICHAS_SEMILLA: list[dict] = [
    {
        "id_cliente": "CLI-000001",
        "nombre": "Carlos Mendoza",
        "celular": "3105551001",
        "nit": "900123456",
        "tipo_documento": TipoDocumento.NIT,
        "tipo": TipoCliente.CREDITO,
        "estado": EstadoCliente.ACTIVO,
        "saldo_deuda": 0,
        "correo": "carlos.mendoza.demo@gmail.com",
        "direccion": "Cra 15 #85-20, Bogotá",
        "ciudad": "Bogotá",
        "placa": "ABC123",
        "ref_ultimo_pedido": "PED-000088",
        "cupo_credito": 5_000_000,
    },
    {
        "id_cliente": "CLI-000002",
        "nombre": "Lucía Restrepo",
        "celular": "3105551002",
        "nit": "901987654",
        "tipo_documento": TipoDocumento.NIT,
        "tipo": TipoCliente.CREDITO,
        "estado": EstadoCliente.BLOQUEADO,
        "saldo_deuda": 2_800_000,
        "correo": "lucia.restrepo.demo@gmail.com",
        "direccion": "Cl 10 #43-12, Medellín",
        "ciudad": "Medellín",
        "placa": "XYZ789",
        "ref_ultimo_pedido": "PED-000041",
        "cupo_credito": 3_000_000,
    },
    {
        "id_cliente": "CLI-000003",
        "nombre": "Andrés Quintero",
        "celular": "3105551003",
        "nit": "800111222",
        "tipo_documento": TipoDocumento.NIT,
        "tipo": TipoCliente.CONTADO,
        "estado": EstadoCliente.ACTIVO,
        "saldo_deuda": 0,
        "correo": "andres.quintero.demo@gmail.com",
        "direccion": "Av 6N #23-40, Cali",
        "ciudad": "Cali",
        "placa": "CAL456",
        "ref_ultimo_pedido": "PED-000012",
        "cupo_credito": 0,
    },
    {
        "id_cliente": "CLI-000004",
        "nombre": "María Fernanda Hoyos",
        "celular": "3105551004",
        "nit": "521234567",
        "tipo_documento": TipoDocumento.CEDULA,
        "tipo": TipoCliente.CONTADO,
        "estado": EstadoCliente.ACTIVO,
        "saldo_deuda": 0,
        "correo": "maria.hoyos.demo@gmail.com",
        "direccion": "Cra 50 #72-18, Barranquilla",
        "ciudad": "Barranquilla",
        "placa": "BAQ221",
        "ref_ultimo_pedido": "",
        "cupo_credito": 0,
    },
    {
        "id_cliente": "CLI-000005",
        "nombre": "Jorge Eliecer Páez",
        "celular": "3105551005",
        "nit": "791112223",
        "tipo_documento": TipoDocumento.CEDULA,
        "tipo": TipoCliente.CONTADO,
        "estado": EstadoCliente.ACTIVO,
        "saldo_deuda": 0,
        "correo": "jorge.paez.demo@gmail.com",
        "direccion": "Cl 5 #12-08, Bucaramanga",
        "ciudad": "Bucaramanga",
        "placa": "BGA330",
        "ref_ultimo_pedido": "PED-000003",
        "cupo_credito": 0,
    },
]


# Condiciones comerciales semilla: precio especial + bodega asignada por
# cliente. En producción las ajusta un administrador; acá muestran el efecto.
# - Carlos (crédito, Bogotá): 8% de descuento, despacha desde Bogotá.
# - Lucía (crédito, Medellín): precio de lista, despacha desde Girardota/Medellín.
# El resto no tiene fila → precio de lista + bodega por heurística de dirección.
CONDICIONES_SEMILLA: list[dict] = [
    {"id_cliente": "CLI-000001", "bodega_asignada": "BOG", "ajuste_precio_pct": -8.0},
    {"id_cliente": "CLI-000002", "bodega_asignada": "MED", "ajuste_precio_pct": 0.0},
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
        self._fichas: dict[str, FichaCliente] = {
            f["id_cliente"]: FichaCliente(**f) for f in FICHAS_SEMILLA
        }
        self._consentimientos: dict[str, Consentimiento] = {}
        self._perfiles: dict[str, PerfilCliente] = {}
        self._pagos_parciales: list[PagoParcial] = []
        self._condiciones: dict[str, CondicionesComerciales] = {
            c["id_cliente"]: CondicionesComerciales(**c) for c in CONDICIONES_SEMILLA
        }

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

    # --- fichas / consentimiento / perfil ------------------------------------
    def listar_fichas(self) -> list[FichaCliente]:
        return [f.model_copy(deep=True) for f in self._fichas.values()]

    def guardar_ficha(self, ficha: FichaCliente) -> None:
        if not ficha.id_cliente:
            ficha.id_cliente = self.siguiente_id_cliente()
        self._fichas[ficha.id_cliente] = ficha.model_copy(deep=True)

    def listar_consentimientos(self) -> list[Consentimiento]:
        return [c.model_copy(deep=True) for c in self._consentimientos.values()]

    def guardar_consentimiento(self, registro: Consentimiento) -> None:
        clave = f"{registro.canal}:{registro.destino}"
        self._consentimientos[clave] = registro.model_copy(deep=True)

    def listar_perfiles(self) -> list[PerfilCliente]:
        return [p.model_copy(deep=True) for p in self._perfiles.values()]

    def guardar_perfil(self, perfil: PerfilCliente) -> None:
        self._perfiles[perfil.id_cliente] = perfil.model_copy(deep=True)

    def listar_condiciones(self) -> list[CondicionesComerciales]:
        return [c.model_copy(deep=True) for c in self._condiciones.values()]

    def listar_pagos_parciales(self, pedido_id: str) -> list[PagoParcial]:
        return [p.model_copy(deep=True) for p in self._pagos_parciales if p.pedido_id == pedido_id]

    def guardar_pago_parcial(self, registro: PagoParcial) -> None:
        # Idempotencia: un evento_id repetido (reintento de webhook) no se suma dos veces.
        if registro.evento_id and any(
            p.evento_id == registro.evento_id for p in self._pagos_parciales
        ):
            return
        self._pagos_parciales.append(registro.model_copy(deep=True))
