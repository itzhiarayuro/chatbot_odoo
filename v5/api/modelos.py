"""Modelos de dominio.

Un solo lugar donde vive la forma de los datos. Los backends (Sheets, Odoo,
memoria) traducen desde y hacia estos modelos, así que el resto del sistema
nunca sabe de dónde salieron.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum

from pydantic import BaseModel, Field


def ahora() -> datetime:
    return datetime.now(timezone.utc)


def redondear(valor: float) -> float:
    return round(float(valor) + 0.0, 2)


class Producto(BaseModel):
    default_code: str
    name: str
    list_price: float = 0.0
    stock_real: int = 0
    # `disponible` lo calcula el catálogo restando lo ya comprometido; no se
    # guarda, para que nunca quede desactualizado en la hoja.
    disponible: int = 0


class LineaPedido(BaseModel):
    default_code: str
    name: str = ""
    qty: int = 0
    precio_unitario: float = 0.0

    @property
    def subtotal(self) -> float:
        return redondear(self.qty * self.precio_unitario)


class Carrito(BaseModel):
    telefono: str
    lineas: list[LineaPedido] = Field(default_factory=list)
    actualizado_en: datetime | None = None

    @property
    def vacio(self) -> bool:
        return not self.lineas

    @property
    def total(self) -> float:
        return redondear(sum(l.subtotal for l in self.lineas))

    @property
    def horas_quieto(self) -> float:
        if not self.actualizado_en:
            return 0.0
        return (ahora() - self.actualizado_en).total_seconds() / 3600


class Cliente(BaseModel):
    telefono: str = ""
    chat_id: str = ""
    nombre: str = ""
    canal: str = "telegram"
    direccion: str = ""
    creado_en: datetime | None = None
    ultimo_contacto: datetime | None = None

    @property
    def identificado(self) -> bool:
        return bool(self.telefono)

    @property
    def identidad(self) -> str:
        """Clave de sesión. Ancla en el teléfono para que la conversación
        sobreviva a un cambio de canal."""
        return self.telefono or f"{self.canal}:{self.chat_id}"


class EstadoPedido(str, Enum):
    PENDIENTE_PAGO = "PENDIENTE_PAGO"
    PAGO_EN_REVISION = "PAGO_EN_REVISION"
    PAGADO = "PAGADO"
    FACTURADO = "FACTURADO"
    CANCELADO = "CANCELADO"


# Un pedido en estos estados ya comprometió inventario.
ESTADOS_QUE_RESERVAN = {
    EstadoPedido.PENDIENTE_PAGO,
    EstadoPedido.PAGO_EN_REVISION,
    EstadoPedido.PAGADO,
    EstadoPedido.FACTURADO,
}


class Pedido(BaseModel):
    pedido_id: str
    telefono: str
    cliente: str = ""
    canal: str = "telegram"
    destino: str = ""
    direccion_entrega: str = ""
    lineas: list[LineaPedido] = Field(default_factory=list)
    estado: EstadoPedido = EstadoPedido.PENDIENTE_PAGO
    creado_en: datetime = Field(default_factory=ahora)
    pago_referencia: str = ""
    pago_validado_en: datetime | None = None
    factura_numero: str = ""
    facturado_en: datetime | None = None

    @property
    def subtotal(self) -> float:
        return redondear(sum(l.subtotal for l in self.lineas))

    def total_con_iva(self, iva_pct: float) -> float:
        return redondear(self.subtotal * (1 + iva_pct / 100))

    @property
    def total(self) -> float:
        return self.subtotal


class EstadoEnvio(str, Enum):
    CONFIRMADO = "CONFIRMADO"
    PREPARANDO = "PREPARANDO"
    EN_RUTA = "EN_RUTA"
    CERCA = "CERCA"
    ENTREGADO_PENDIENTE = "ENTREGADO_PENDIENTE"
    RECIBIDO_OK = "RECIBIDO_OK"
    RECIBIDO_NO = "RECIBIDO_NO"


# Estados terminales: el simulador deja de tocarlos.
ESTADOS_ENVIO_CERRADOS = {EstadoEnvio.RECIBIDO_OK, EstadoEnvio.RECIBIDO_NO}


class Envio(BaseModel):
    pedido_id: str
    telefono: str
    canal: str = "telegram"
    destino: str = ""
    estado: EstadoEnvio = EstadoEnvio.CONFIRMADO
    direccion_destino: str = ""
    transportadora: str = ""
    numero_guia: str = ""
    creado_en: datetime = Field(default_factory=ahora)
    eta_at: datetime | None = None
    # Se guarda para que el tick sea idempotente: solo se avisa de un estado una vez.
    estado_notificado: str = ""
    confirmado_en: datetime | None = None
    nota: str = ""

    @property
    def cerrado(self) -> bool:
        return self.estado in ESTADOS_ENVIO_CERRADOS


class Mensaje(BaseModel):
    """Lo que la API le pide a n8n que envíe. n8n no decide nada más que el canal."""

    canal: str = "telegram"
    destino: str
    tipo: str = "texto"  # texto | documento | pedir_contacto | plantilla
    texto: str = ""
    archivo_b64: str = ""
    archivo_nombre: str = ""
    plantilla: str = ""
    plantilla_params: list[str] = Field(default_factory=list)


class RespuestaChat(BaseModel):
    mensajes: list[Mensaje] = Field(default_factory=list)
    telefono: str = ""
    identidad: str = ""
    proveedor_ia: str = ""
    degradado: bool = False
