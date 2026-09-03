"""Qué se registra de cada cosa que pasa en el canal comercial.

Un evento es un hecho, no una opinión: lo emite el código determinista cuando
algo YA ocurrió (se buscó un producto, se creó un pedido, Wompi confirmó un
pago). El LLM nunca emite eventos — si pudiera, la atribución sería tan
inventable como los pagos que hubo que corregir a mano en `main.py`.

Sobre estos hechos se deriva después la atribución (`atribucion.py`): de dónde
vino cada venta y qué parte de ella fue incremental.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from uuid import uuid4

from pydantic import BaseModel, Field

from ..modelos import ahora


class TipoEvento(str, Enum):
    # --- conversación ---------------------------------------------------------
    CONVERSACION_INICIADA = "CONVERSACION_INICIADA"
    MENSAJE_RECIBIDO = "MENSAJE_RECIBIDO"
    RESPUESTA_ENVIADA = "RESPUESTA_ENVIADA"

    # --- gates de flujo -------------------------------------------------------
    CONSENTIMIENTO_ACEPTADO = "CONSENTIMIENTO_ACEPTADO"
    CONSENTIMIENTO_RECHAZADO = "CONSENTIMIENTO_RECHAZADO"
    CLIENTE_IDENTIFICADO = "CLIENTE_IDENTIFICADO"
    KYC_SUPERADO = "KYC_SUPERADO"
    KYC_FALLIDO = "KYC_FALLIDO"

    # --- catálogo -------------------------------------------------------------
    PRODUCTO_BUSCADO = "PRODUCTO_BUSCADO"
    PRODUCTO_ENCONTRADO = "PRODUCTO_ENCONTRADO"
    PRODUCTO_SIN_RESULTADO = "PRODUCTO_SIN_RESULTADO"
    SUSTITUCION_OFRECIDA = "SUSTITUCION_OFRECIDA"

    # --- venta cruzada y carrito ----------------------------------------------
    CROSS_SELL_OFRECIDO = "CROSS_SELL_OFRECIDO"
    CARRITO_ACTUALIZADO = "CARRITO_ACTUALIZADO"

    # --- pedido ---------------------------------------------------------------
    COTIZACION_GENERADA = "COTIZACION_GENERADA"
    PEDIDO_CREADO = "PEDIDO_CREADO"
    PEDIDO_RECHAZADO_POR_CUPO = "PEDIDO_RECHAZADO_POR_CUPO"
    PEDIDO_RECHAZADO_POR_STOCK = "PEDIDO_RECHAZADO_POR_STOCK"

    # --- pago -----------------------------------------------------------------
    PAGO_LINK_GENERADO = "PAGO_LINK_GENERADO"
    PAGO_CONFIRMADO = "PAGO_CONFIRMADO"
    PAGO_PARCIAL = "PAGO_PARCIAL"
    PAGO_RECHAZADO = "PAGO_RECHAZADO"
    # Aprobación a mano desde el panel estando en modo wompi: salta el webhook
    # firmado del banco, así que tiene que quedar rastro de quién y cuándo.
    PAGO_APROBADO_MANUAL = "PAGO_APROBADO_MANUAL"
    SOBREPAGO_DETECTADO = "SOBREPAGO_DETECTADO"

    # --- venta ----------------------------------------------------------------
    VENTA_CONFIRMADA = "VENTA_CONFIRMADA"
    FACTURA_EMITIDA = "FACTURA_EMITIDA"
    DESPACHO_LIBERADO = "DESPACHO_LIBERADO"
    RESERVA_EXPIRADA = "RESERVA_EXPIRADA"

    # Único traspaso a humano que existe hoy: se agotaron los códigos 2FA
    # (ver herramientas/seguridad.py). Cualquier otro caso de "esto lo tiene
    # que ver una persona" que se agregue después emite este mismo evento.
    ESCALAMIENTO_HUMANO = "ESCALAMIENTO_HUMANO"


class TipoAtribucion(str, Enum):
    VENTA_DIRECTA_IA = "VENTA_DIRECTA_IA"
    CROSS_SELL_IA = "CROSS_SELL_IA"
    RECOMPRA_IA = "RECOMPRA_IA"
    RECUPERACION_IA = "RECUPERACION_IA"
    CAMPANA_IA = "CAMPANA_IA"
    IA_CERRADA_POR_HUMANO = "IA_CERRADA_POR_HUMANO"
    HUMANO_CERRADA_POR_IA = "HUMANO_CERRADA_POR_IA"
    ORGANICA = "ORGANICA"
    DESCONOCIDA = "DESCONOCIDA"


def _nuevo_id() -> str:
    return uuid4().hex


class Evento(BaseModel):
    """Un hecho del canal comercial, con todo lo necesario para reconstruirlo.

    `conversacion_id` es el hilo que une conversación → pedido → venta;
    `pedido_id` aparece en cuanto el hecho ya tiene un pedido asociado (es la
    misma referencia que se le manda a Wompi, así que sirve de llave natural
    entre el chat y el pago).
    """

    evento_id: str = Field(default_factory=_nuevo_id)
    tipo: TipoEvento
    ocurrido_en: datetime = Field(default_factory=ahora)
    conversacion_id: str = ""
    cliente_id: str = ""
    telefono: str = ""
    canal: str = ""
    # quién provocó el hecho: cliente | ia | sistema | humano
    actor: str = "sistema"
    pedido_id: str = ""
    metadata: dict = Field(default_factory=dict)


class Atribucion(BaseModel):
    """A qué se le acredita una venta (o una parte de ella).

    Una venta puede repartirse en varias atribuciones: lo que el cliente venía
    a comprar es VENTA_DIRECTA_IA y lo que aceptó de más por una sugerencia es
    CROSS_SELL_IA. Por eso el monto va por atribución y no una sola etiqueta
    por venta — sin esto, "venta incremental" no se puede calcular honestamente.
    """

    atribucion_id: str = Field(default_factory=_nuevo_id)
    pedido_id: str
    conversacion_id: str = ""
    cliente_id: str = ""
    telefono: str = ""
    canal: str = ""
    tipo: TipoAtribucion
    monto: float = 0.0
    # Por qué se clasificó así, en texto legible para el panel.
    motivo: str = ""
    creada_en: datetime = Field(default_factory=ahora)
