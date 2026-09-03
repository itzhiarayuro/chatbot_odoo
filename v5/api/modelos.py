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
    # Enlace a la foto del producto en Odoo (columna nueva del catálogo).
    # Vacío hasta que el cliente suba el inventario con imágenes.
    imagen_url: str = ""
    # --- v5: búsqueda por vehículo (marca/modelo/categoría/año) ---------------
    # Columnas del catálogo mayorista (50.000 referencias). Todas opcionales:
    # el catálogo viejo sin estos datos sigue funcionando con la búsqueda por
    # texto de siempre. `anio_desde`/`anio_hasta` = 0 significa "cualquier año".
    marca: str = ""
    modelo: str = ""
    categoria: str = ""
    anio_desde: int = 0
    anio_hasta: int = 0
    # Código de barras (EAN): opcional, pero si viene se puede buscar por él —
    # útil cuando el cliente manda el código impreso en la caja del repuesto.
    codigo_barras: str = ""

    def aplica_para_anio(self, anio: int) -> bool:
        """True si el producto sirve para ese año (o si no declara rango)."""
        if not anio:
            return True
        desde = self.anio_desde or 0
        hasta = self.anio_hasta or 9999
        if not self.anio_desde and not self.anio_hasta:
            return True
        return desde <= anio <= hasta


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


class TipoCliente(str, Enum):
    CREDITO = "credito"
    CONTADO = "contado"


class EstadoCliente(str, Enum):
    ACTIVO = "activo"
    BLOQUEADO = "bloqueado"


class TipoDocumento(str, Enum):
    """Cédula y NIT son números independientes: en Colombia el NIT de una
    persona natural suele ser su propia cédula + dígito de verificación, así
    que el mismo número de dígitos puede pertenecer a dos clientes distintos
    (uno registrado por cédula, otro por NIT). El número solo identifica a un
    cliente junto con este tipo — nunca solo."""

    CEDULA = "cedula"
    NIT = "nit"


class EtapaFlujo(str, Enum):
    """Máquina de estados del cliente (PLAN_V5 §3). Fase 1 cubre 0 y 1."""

    CONSENTIMIENTO = "CONSENTIMIENTO"
    IDENTIFICACION = "IDENTIFICACION"
    TIPO = "TIPO"
    REGISTRO = "REGISTRO"
    KYC = "KYC"
    ASESORIA = "ASESORIA"


class FichaCliente(BaseModel):
    """Fila de Clientes_Seguridad: la base semilla / KYC."""

    id_cliente: str = ""
    nombre: str = ""
    celular: str = ""
    nit: str = ""
    tipo_documento: TipoDocumento = TipoDocumento.CEDULA
    tipo: TipoCliente = TipoCliente.CONTADO
    estado: EstadoCliente = EstadoCliente.ACTIVO
    saldo_deuda: float = 0.0
    correo: str = ""
    direccion: str = ""
    ciudad: str = ""
    placa: str = ""
    ref_ultimo_pedido: str = ""
    cupo_credito: float = 0.0


class Consentimiento(BaseModel):
    """Ley 1581 + opt-in de WhatsApp. Una fila por (id_cliente, canal)."""

    id_cliente: str = ""
    canal: str = "telegram"
    destino: str = ""  # chat_id o teléfono, para hallarlo antes de tener ficha
    aceptado: bool = False
    fecha: datetime | None = None


class PerfilCliente(BaseModel):
    """Memoria dinámica (Fase 4). Fase 1 solo crea la pestaña/estructura."""

    id_cliente: str = ""
    nombre_preferido: str = ""
    vehiculos: str = ""
    notas: str = ""
    preferencias: str = ""
    ultima_interaccion: datetime | None = None


class CondicionesComerciales(BaseModel):
    """Fila de Condiciones_Comerciales: precio especial y bodega asignada por
    cliente. Vive aparte de FichaCliente porque es un dato comercial que un
    administrador ajusta a mano, no algo que salga del flujo conversacional."""

    id_cliente: str = ""
    bodega_asignada: str = ""  # id_bodega ("MED"/"BOG"/"CAL"); vacío = heurística por dirección
    ajuste_precio_pct: float = 0.0  # + encarece, - descuenta; 0 = precio de lista


class PagoParcial(BaseModel):
    """Un abono confirmado contra un pedido (Fase 7). `evento_id` es la clave
    de idempotencia: un webhook reintentado con el mismo id no se vuelve a
    sumar."""

    pedido_id: str = ""
    referencia: str = ""
    monto: float = 0.0
    fuente: str = "wompi"
    evento_id: str = ""
    fecha: datetime | None = None


class Cliente(BaseModel):
    telefono: str = ""
    chat_id: str = ""
    nombre: str = ""
    canal: str = "telegram"
    direccion: str = ""
    creado_en: datetime | None = None
    ultimo_contacto: datetime | None = None
    # --- v5: Habeas Data + ficha ---------------------------------------------
    id_cliente: str = ""
    nit: str = ""
    # None es una bandera transitoria: "todavía no se resolvió el tipo desde
    # la ficha" (mientras se valida el número de identificación). No es lo
    # mismo que CONTADO — colapsarlo saltaría la validación.
    tipo: TipoCliente | None = TipoCliente.CONTADO
    estado_cliente: EstadoCliente = EstadoCliente.ACTIVO
    saldo_deuda: float = 0.0
    correo: str = ""
    ciudad: str = ""
    placa: str = ""
    ref_ultimo_pedido: str = ""
    cupo_credito: float = 0.0
    consentimiento_aceptado: bool = False
    # Tras un rechazo, se le ofrece reenviar la autorización en vez de exigir
    # que escriba "Acepto" de la nada. Esta bandera distingue "le estoy
    # preguntando si quiere que se la reenvíe" (sí/no genérico) de "le estoy
    # mostrando el Habeas Data real y espero Acepto/No acepto".
    oferta_reenvio_habeas: bool = False
    etapa: EtapaFlujo = EtapaFlujo.CONSENTIMIENTO
    # --- v5 Fase 2: distingue "esperando crédito/contado" de "esperando el
    # NIT" — las dos preguntas comparten etapa=TIPO, así que sin esta bandera
    # explícita el turno donde el cliente escribe el NIT se malinterpreta
    # como una respuesta inválida a "crédito o contado" y el bot repregunta
    # eso en vez de validar el NIT.
    esperando_nit: bool = False
    nit_intentos: int = 0
    # Cuando la identificación no está en la base y el teléfono tampoco lo
    # identifica: se pregunta explícitamente si es cliente nuevo (typo vs.
    # registro real) antes de arrancar el registro o dejarlo reintentar.
    confirmar_nuevo: bool = False
    # Cédula y NIT pueden compartir el mismo número entre dos clientes
    # distintos (ver TipoDocumento), así que se pregunta ANTES de pedir el
    # número — no reactivamente — y la respuesta (tipo_documento_declarado)
    # es lo que permite buscar la ficha sin ambigüedad.
    esperando_tipo_documento: bool = False
    tipo_documento_declarado: TipoDocumento | None = None
    # Cuando el número de identificación no está en la base: preguntas
    # mínimas para crear el perfil ("nombre" -> "ciudad" -> "correo" -> "").
    registro_paso: str = ""
    # --- v5 Fase 3: KYC (preguntas de seguridad) -----------------------------
    kyc_verificado: bool = False
    kyc_campo_pendiente: str = ""
    kyc_intentos: int = 0
    # --- v5 Fase 4: memoria dinámica ------------------------------------------
    perfil_cargado: bool = False
    # --- v5: candado de confirmación antes de registrar_pedido ---------------
    # Reportado en pruebas: el bot registraba el pedido con "¿cuánto es?"
    # (una pregunta, no un "sí") y sin haber mostrado cantidades/total. Ahora
    # registrar_pedido SIEMPRE muestra un resumen primero y exige un "sí"
    # explícito sobre ESE resumen exacto (hash de líneas+total) antes de
    # crear el pedido — si el carrito cambia entre medias, el hash cambia y
    # se vuelve a pedir confirmación en vez de arrastrar un "sí" viejo.
    # KYC agotado en esta conversación: la ficha se desadoptó y NO se puede
    # volver a adoptar ninguna (ni por gate_nit ni por las herramientas del
    # modelo). Ver gate_kyc y aplicar_ficha en flujo.py.
    kyc_fallido: bool = False
    pedido_por_confirmar_hash: str = ""
    pedido_por_confirmar_resumen: str = ""
    # --- v5: trazabilidad ------------------------------------------------------
    # Hilo que une todos los eventos de una misma gestión comercial
    # (conversación → cotización → pedido → pago → venta). Se renueva cuando el
    # cliente vuelve tras un silencio largo — ver `conversacion_ventana_minutos`.
    conversacion_id: str = ""

    @property
    def identificado(self) -> bool:
        return bool(self.telefono)

    @property
    def ficha_completa(self) -> bool:
        return bool(self.id_cliente and self.nombre)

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
    EXPIRADO = "EXPIRADO"  # v5 Fase 7: venció la reserva sin completar el pago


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
    # --- v5 Fase 7: reserva con vencimiento + pagos parciales -----------------
    reserva_expira_en: datetime | None = None
    total_pagado_confirmado: float = 0.0
    # --- v5 Fase 6: 2FA por email, obligatorio antes de despachar -------------
    dosfa_codigo: str = ""
    dosfa_expira_en: datetime | None = None
    dosfa_intentos: int = 0
    # Cuántas veces se ha (re)generado un código para este pedido (el inicial
    # cuenta). Distinto de dosfa_intentos (que cuenta adivinanzas incorrectas
    # sobre UN código y se reinicia con cada reenvío) — sin este contador
    # aparte, reenviar_codigo_2fa da intentos infinitos: cada "código nuevo"
    # resetea dosfa_intentos a 0, así que un código vencido o mal escrito
    # nunca agota el candado, solo hay que pedir otro. Ver otp_max_reenvios.
    dosfa_reenvios: int = 0
    dosfa_verificado: bool = False
    despachado: bool = False
    # --- bodega + flete -------------------------------------------------------
    bodega_asignada: str = ""  # id_bodega resuelto al registrar el pedido
    flete: float = 0.0

    @property
    def subtotal(self) -> float:
        """Solo los productos, sin flete."""
        return redondear(sum(l.subtotal for l in self.lineas))

    def total_con_iva(self, iva_pct: float) -> float:
        # El flete no lleva IVA acá (se asume tarifa ya final del transportador);
        # el IVA aplica sobre los productos.
        return redondear(self.subtotal * (1 + iva_pct / 100) + self.flete)

    @property
    def total(self) -> float:
        """Lo que el cliente debe pagar: productos + flete."""
        return redondear(self.subtotal + self.flete)

    @property
    def saldo_pendiente(self) -> float:
        return redondear(max(0.0, self.total - self.total_pagado_confirmado))

    @property
    def requiere_2fa(self) -> bool:
        """Solo bloquea el despacho si de verdad se generó un código (cliente
        con correo en ficha). Sin correo no se inventa el requisito."""
        return bool(self.dosfa_codigo)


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
