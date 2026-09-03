"""Backend sobre Google Sheets.

Es el que se usa en la demo: el cliente ve el inventario y los pedidos moverse
en vivo en la hoja mientras habla con el bot, y eso vende más que cualquier
explicación.

Autenticación, en orden:
  1. `SHEETS_CREDENCIALES_JSON` con el JSON de la cuenta de servicio.
  2. Credenciales del entorno (en Cloud Run la cuenta de servicio va adjunta,
     así que no hay ningún archivo de llaves que manejar).

Pestañas esperadas en el documento:
  Stock_Real | Clientes | Carritos | Pedidos | Envios
"""

from __future__ import annotations

import json
import logging
import functools
import threading
import time
import unicodedata
from datetime import datetime

from ..modelos import (
    Carrito,
    Cliente,
    CondicionesComerciales,
    Consentimiento,
    Envio,
    EstadoCliente,
    EstadoEnvio,
    EstadoPedido,
    EtapaFlujo,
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

log = logging.getLogger(__name__)

ALCANCE = ["https://www.googleapis.com/auth/spreadsheets"]

CABECERAS: dict[str, list[str]] = {
    # Encabezados canónicos con los que el bot ESCRIBE (p.ej. tras /stock/sync).
    # Para LEER se aceptan además los alias en español que exporta Odoo — ver
    # ALIAS_STOCK y `producto_desde_fila`.
    "Stock_Real": [
        "default_code", "name", "list_price", "stock_real",
        "marca", "modelo", "categoria", "anio_desde", "anio_hasta",
        "imagen_url", "codigo_barras",
    ],
    # Incluye el ESTADO de la conversación (etapa, esperando_nit, KYC…): sin
    # persistirlo, cada turno es una llamada HTTP nueva y la máquina de estados
    # se reiniciaría, dejando los gates en bucle. Con memoria esto no se nota
    # (se guarda el objeto entero), pero con Sheets hay que escribir cada campo.
    "Clientes": [
        "telefono", "chat_id", "nombre", "canal", "direccion",
        "creado_en", "ultimo_contacto",
        "id_cliente", "nit", "tipo", "estado_cliente", "saldo_deuda",
        "correo", "ciudad", "placa", "ref_ultimo_pedido", "cupo_credito",
        "consentimiento_aceptado", "oferta_reenvio_habeas",
        "etapa", "esperando_nit", "nit_intentos",
        "registro_paso", "confirmar_nuevo", "esperando_tipo_documento",
        "tipo_documento_declarado",
        "kyc_verificado", "kyc_campo_pendiente", "kyc_intentos", "kyc_fallido",
        "perfil_cargado",
        "conversacion_id",
        # Candado de confirmación de pedido (ver herramientas/pedidos.py). Sin
        # estas dos columnas el hash se escribía solo en el objeto en RAM y se
        # perdía al guardar: `confirmado` quedaba SIEMPRE en False y el bot
        # volvía a mostrar el resumen en cada turno en vez de registrar el
        # pedido con el primer "sí" del cliente. Bug real en producción — el
        # cliente tuvo que decir "sí" tres veces. No se nota con el backend en
        # memoria (guarda el objeto entero), solo con Sheets.
        "pedido_por_confirmar_hash", "pedido_por_confirmar_resumen",
    ],
    "Carritos": [
        "telefono", "default_code", "name", "qty", "precio_unitario", "actualizado_en",
    ],
    "Pedidos": [
        "pedido_id", "telefono", "cliente", "canal", "destino", "direccion_entrega",
        "estado", "total", "detalle", "lineas_json", "creado_en",
        "pago_referencia", "pago_validado_en", "factura_numero", "facturado_en",
        "reserva_expira_en", "total_pagado_confirmado",
        "dosfa_codigo", "dosfa_expira_en", "dosfa_intentos", "dosfa_reenvios",
        "dosfa_verificado",
        "despachado", "bodega_asignada", "flete",
    ],
    "Envios": [
        "pedido_id", "telefono", "canal", "destino", "estado", "direccion_destino",
        "transportadora", "numero_guia", "creado_en", "eta_at",
        "estado_notificado", "confirmado_en", "nota",
    ],
    # v5 — el backend NO crea estas pestañas; hay que armarlas a mano
    # (misma trampa que Stock_Real). Encabezados exactos:
    "Clientes_Seguridad": [
        "id_cliente", "nombre", "celular", "nit", "tipo_documento", "tipo", "estado",
        "saldo_deuda", "correo", "direccion", "ciudad", "placa",
        "ref_ultimo_pedido", "cupo_credito",
    ],
    "Consentimientos": [
        "id_cliente", "canal", "destino", "aceptado", "fecha",
    ],
    "Perfil_Cliente": [
        "id_cliente", "nombre_preferido", "vehiculos", "notas",
        "preferencias", "ultima_interaccion",
    ],
    "Condiciones_Comerciales": [
        "id_cliente", "bodega_asignada", "ajuste_precio_pct",
    ],
    "Pagos_Parciales": [
        "pedido_id", "referencia", "monto", "fuente", "evento_id", "fecha",
    ],
}


def _norm_encabezado(texto: str) -> str:
    """Baja a minúsculas, quita tildes y colapsa espacios/underscores, para
    poder comparar 'Categoría del Producto' con 'categoria_del_producto'."""
    limpio = unicodedata.normalize("NFD", str(texto or "").strip().lower())
    limpio = "".join(c for c in limpio if unicodedata.category(c) != "Mn")
    return " ".join(limpio.replace("_", " ").replace("-", " ").split())


# Alias de columnas del inventario: la CLAVE es el campo interno; los VALORES
# son los encabezados que se aceptan al leer (ya normalizados). Así el usuario
# puede pegar el export de Odoo tal cual ("Referencia Interna", "Marca",
# "Categoría del Producto"...) sin renombrar nada. `stock_real` es OBLIGATORIO:
# sin existencias el bot no puede ofrecer ni proteger contra sobreventa.
ALIAS_STOCK: dict[str, tuple[str, ...]] = {
    "default_code": ("default_code", "referencia interna", "referencia", "codigo", "ref", "sku"),
    "name": ("name", "nombre", "descripcion", "producto"),
    "list_price": ("list_price", "precio de venta", "precio venta", "precio", "pvp"),
    "stock_real": (
        "stock_real", "existencias", "cantidad", "cantidad a mano",
        "cantidad disponible", "qty available", "stock", "inventario", "disponible",
    ),
    "marca": ("marca", "brand"),
    "modelo": ("modelo", "model"),
    "categoria": ("categoria", "categoria del producto", "categoria producto", "linea", "rubro"),
    "anio_desde": ("anio desde", "ano desde", "año desde", "desde", "anio inicial"),
    "anio_hasta": ("anio hasta", "ano hasta", "año hasta", "hasta", "anio final"),
    "imagen_url": ("imagen url", "imagen", "foto", "url imagen", "image"),
    "codigo_barras": ("codigo barras", "codigo de barras", "barcode", "ean", "codigo de barra"),
}


def _indice_alias(cabecera_normalizada: dict[str, str]) -> dict[str, str]:
    """Dado {encabezado_normalizado: encabezado_original}, devuelve
    {campo_interno: encabezado_original} resolviendo los alias una sola vez.

    Los alias se normalizan aquí mismo (no solo al definirlos): un alias
    canónico como "default_code" tiene guion bajo, pero `_norm_encabezado`
    convierte los guiones bajos de los ENCABEZADOS REALES en espacio — sin
    normalizar también el alias en el momento de comparar, "default_code"
    nunca calzaría contra "default code" y el catálogo se leería vacío."""
    resuelto: dict[str, str] = {}
    for campo, alias in ALIAS_STOCK.items():
        for a in alias:
            a = _norm_encabezado(a)
            if a in cabecera_normalizada:
                resuelto[campo] = cabecera_normalizada[a]
                break
    return resuelto


def producto_desde_fila(fila: dict, mapa_alias: dict[str, str]) -> Producto | None:
    """Convierte una fila cruda de Stock_Real en Producto usando el mapa de
    alias. Función pura (sin I/O) para poder probar el mapeo de columnas del
    export de Odoo sin tocar la API de Sheets. Devuelve None si no hay
    referencia (default_code)."""
    def val(campo: str) -> str:
        col = mapa_alias.get(campo)
        return str(fila.get(col, "")).strip() if col else ""

    codigo = val("default_code")
    if not codigo:
        return None
    return Producto(
        default_code=codigo,
        name=val("name"),
        list_price=_num(val("list_price")),
        stock_real=int(_num(val("stock_real"))),
        marca=val("marca"),
        modelo=val("modelo"),
        categoria=val("categoria"),
        anio_desde=int(_num(val("anio_desde"))),
        anio_hasta=int(_num(val("anio_hasta"))),
        imagen_url=val("imagen_url"),
        codigo_barras=val("codigo_barras"),
    )


def pedido_desde_fila(fila: dict) -> Pedido | None:
    """Convierte una fila cruda de Pedidos en Pedido. Función pura (sin I/O):
    es la inversa de `fila_desde_pedido`, y las dos se prueban juntas por
    round-trip para que un campo nuevo del modelo no pueda quedar sin
    persistir/leer en silencio (así se coló el bug del código 2FA que siempre
    daba "incorrecto": el campo se guardaba en memoria pero nunca llegaba a la
    hoja ni se releía, junto con flete/despachado/reserva/pago parcial)."""
    pid = str(fila.get("pedido_id", "")).strip()
    if not pid:
        return None
    try:
        crudas = json.loads(fila.get("lineas_json") or "[]")
    except json.JSONDecodeError:
        crudas = []
    try:
        estado = EstadoPedido(str(fila.get("estado", "")).strip())
    except ValueError:
        estado = EstadoPedido.PENDIENTE_PAGO
    return Pedido(
        pedido_id=pid,
        telefono=str(fila.get("telefono", "")).strip(),
        cliente=str(fila.get("cliente", "")).strip(),
        canal=str(fila.get("canal", "telegram")).strip() or "telegram",
        destino=str(fila.get("destino", "")).strip(),
        direccion_entrega=str(fila.get("direccion_entrega", "")).strip(),
        lineas=[LineaPedido(**l) for l in crudas],
        estado=estado,
        creado_en=_texto_a_fecha(fila.get("creado_en", "")) or ahora(),
        pago_referencia=str(fila.get("pago_referencia", "")).strip(),
        pago_validado_en=_texto_a_fecha(fila.get("pago_validado_en", "")),
        factura_numero=str(fila.get("factura_numero", "")).strip(),
        facturado_en=_texto_a_fecha(fila.get("facturado_en", "")),
        reserva_expira_en=_texto_a_fecha(fila.get("reserva_expira_en", "")),
        total_pagado_confirmado=_num(fila.get("total_pagado_confirmado", "")),
        dosfa_codigo=str(fila.get("dosfa_codigo", "")).strip(),
        dosfa_expira_en=_texto_a_fecha(fila.get("dosfa_expira_en", "")),
        dosfa_intentos=int(_num(fila.get("dosfa_intentos", ""))),
        dosfa_reenvios=int(_num(fila.get("dosfa_reenvios", ""))),
        dosfa_verificado=_booleano(fila.get("dosfa_verificado")),
        despachado=_booleano(fila.get("despachado")),
        bodega_asignada=str(fila.get("bodega_asignada", "")).strip(),
        flete=_num(fila.get("flete", "")),
    )


def fila_desde_pedido(pedido: Pedido) -> dict:
    """Convierte un Pedido en fila para Pedidos. Función pura (sin I/O);
    inversa de `pedido_desde_fila` (ver su docstring)."""
    detalle = " | ".join(f"{l.qty}x {l.name}" for l in pedido.lineas)
    return {
        "pedido_id": pedido.pedido_id,
        "telefono": pedido.telefono,
        "cliente": pedido.cliente,
        "canal": pedido.canal,
        "destino": pedido.destino,
        "direccion_entrega": pedido.direccion_entrega,
        "estado": pedido.estado.value,
        "total": pedido.total,
        "detalle": detalle,
        "lineas_json": json.dumps(
            [l.model_dump() for l in pedido.lineas], ensure_ascii=False
        ),
        "creado_en": _fecha_a_texto(pedido.creado_en),
        "pago_referencia": pedido.pago_referencia,
        "pago_validado_en": _fecha_a_texto(pedido.pago_validado_en),
        "factura_numero": pedido.factura_numero,
        "facturado_en": _fecha_a_texto(pedido.facturado_en),
        "reserva_expira_en": _fecha_a_texto(pedido.reserva_expira_en),
        "total_pagado_confirmado": pedido.total_pagado_confirmado,
        "dosfa_codigo": pedido.dosfa_codigo,
        "dosfa_expira_en": _fecha_a_texto(pedido.dosfa_expira_en),
        "dosfa_intentos": pedido.dosfa_intentos,
        "dosfa_reenvios": pedido.dosfa_reenvios,
        "dosfa_verificado": "true" if pedido.dosfa_verificado else "false",
        "despachado": "true" if pedido.despachado else "false",
        "bodega_asignada": pedido.bodega_asignada,
        "flete": pedido.flete,
    }


def cliente_desde_fila(fila: dict) -> Cliente:
    """Convierte una fila cruda de Clientes en Cliente. Función pura (sin
    I/O): inversa de `fila_desde_cliente`, probadas juntas por round-trip —
    misma idea que `pedido_desde_fila`/`fila_desde_pedido` (ver su
    docstring). Esta pestaña además es la que se quedó sin memoria en el
    bucle de KYC: el campo sí se escribía, pero el rango de LECTURA (antes
    fijo en 'A:Z') no alcanzaba a traer las columnas 27+ una vez que
    Clientes superó las 26. El round-trip no sustituye esa prueba —cubre
    otra clase de bug (campo que se queda fuera del mapeo, no del rango de
    lectura)— pero entre las dos, un campo nuevo que se agregue al modelo
    Cliente no puede quedar sin persistir/leer en silencio dos veces."""
    tipo_txt = str(fila.get("tipo", "")).strip().lower()
    tipo = None
    if tipo_txt:
        try:
            tipo = TipoCliente(tipo_txt)
        except ValueError:
            tipo = None
    estado_txt = str(fila.get("estado_cliente", "activo")).strip().lower()
    try:
        estado = EstadoCliente(estado_txt)
    except ValueError:
        estado = EstadoCliente.ACTIVO
    etapa_txt = str(fila.get("etapa", "")).strip().upper()
    try:
        etapa = EtapaFlujo(etapa_txt) if etapa_txt else EtapaFlujo.CONSENTIMIENTO
    except ValueError:
        etapa = EtapaFlujo.CONSENTIMIENTO
    tipo_doc_decl_txt = str(fila.get("tipo_documento_declarado", "")).strip().lower()
    tipo_documento_declarado = None
    if tipo_doc_decl_txt:
        try:
            tipo_documento_declarado = TipoDocumento(tipo_doc_decl_txt)
        except ValueError:
            tipo_documento_declarado = None
    return Cliente(
        telefono=str(fila.get("telefono", "")).strip(),
        chat_id=str(fila.get("chat_id", "")).strip(),
        nombre=str(fila.get("nombre", "")).strip(),
        canal=str(fila.get("canal", "telegram")).strip() or "telegram",
        direccion=str(fila.get("direccion", "")).strip(),
        creado_en=_texto_a_fecha(fila.get("creado_en", "")),
        ultimo_contacto=_texto_a_fecha(fila.get("ultimo_contacto", "")),
        id_cliente=str(fila.get("id_cliente", "")).strip(),
        nit=str(fila.get("nit", "")).strip(),
        tipo=tipo,
        estado_cliente=estado,
        saldo_deuda=_num(fila.get("saldo_deuda")),
        correo=str(fila.get("correo", "")).strip(),
        ciudad=str(fila.get("ciudad", "")).strip(),
        placa=str(fila.get("placa", "")).strip(),
        ref_ultimo_pedido=str(fila.get("ref_ultimo_pedido", "")).strip(),
        cupo_credito=_num(fila.get("cupo_credito")),
        consentimiento_aceptado=_booleano(fila.get("consentimiento_aceptado")),
        oferta_reenvio_habeas=_booleano(fila.get("oferta_reenvio_habeas")),
        etapa=etapa,
        esperando_nit=_booleano(fila.get("esperando_nit")),
        nit_intentos=int(_num(fila.get("nit_intentos"))),
        registro_paso=str(fila.get("registro_paso", "")).strip(),
        confirmar_nuevo=_booleano(fila.get("confirmar_nuevo")),
        esperando_tipo_documento=_booleano(fila.get("esperando_tipo_documento")),
        tipo_documento_declarado=tipo_documento_declarado,
        kyc_verificado=_booleano(fila.get("kyc_verificado")),
        kyc_campo_pendiente=str(fila.get("kyc_campo_pendiente", "")).strip(),
        kyc_intentos=int(_num(fila.get("kyc_intentos"))),
        kyc_fallido=_booleano(fila.get("kyc_fallido")),
        perfil_cargado=_booleano(fila.get("perfil_cargado")),
        conversacion_id=str(fila.get("conversacion_id", "")).strip(),
        pedido_por_confirmar_hash=str(fila.get("pedido_por_confirmar_hash", "")).strip(),
        pedido_por_confirmar_resumen=str(fila.get("pedido_por_confirmar_resumen", "")),
    )


def fila_desde_cliente(cliente: Cliente) -> dict:
    """Convierte un Cliente en fila para Clientes. Función pura (sin I/O);
    inversa de `cliente_desde_fila` (ver su docstring)."""
    return {
        "telefono": cliente.telefono,
        "chat_id": cliente.chat_id,
        "nombre": cliente.nombre,
        "canal": cliente.canal,
        "direccion": cliente.direccion,
        "creado_en": _fecha_a_texto(cliente.creado_en or ahora()),
        "ultimo_contacto": _fecha_a_texto(cliente.ultimo_contacto or ahora()),
        "id_cliente": cliente.id_cliente,
        "nit": cliente.nit,
        "tipo": cliente.tipo.value if cliente.tipo else "",
        "estado_cliente": cliente.estado_cliente.value,
        "saldo_deuda": cliente.saldo_deuda,
        "correo": cliente.correo,
        "ciudad": cliente.ciudad,
        "placa": cliente.placa,
        "ref_ultimo_pedido": cliente.ref_ultimo_pedido,
        "cupo_credito": cliente.cupo_credito,
        "consentimiento_aceptado": "true" if cliente.consentimiento_aceptado else "false",
        "oferta_reenvio_habeas": "true" if cliente.oferta_reenvio_habeas else "false",
        "etapa": cliente.etapa.value,
        "esperando_nit": "true" if cliente.esperando_nit else "false",
        "nit_intentos": cliente.nit_intentos,
        "registro_paso": cliente.registro_paso,
        "confirmar_nuevo": "true" if cliente.confirmar_nuevo else "false",
        "esperando_tipo_documento": "true" if cliente.esperando_tipo_documento else "false",
        "tipo_documento_declarado": (
            cliente.tipo_documento_declarado.value if cliente.tipo_documento_declarado else ""
        ),
        "kyc_verificado": "true" if cliente.kyc_verificado else "false",
        "kyc_campo_pendiente": cliente.kyc_campo_pendiente,
        "kyc_intentos": cliente.kyc_intentos,
        "kyc_fallido": "true" if cliente.kyc_fallido else "false",
        "perfil_cargado": "true" if cliente.perfil_cargado else "false",
        "conversacion_id": cliente.conversacion_id,
        "pedido_por_confirmar_hash": cliente.pedido_por_confirmar_hash,
        "pedido_por_confirmar_resumen": cliente.pedido_por_confirmar_resumen,
    }


def ficha_desde_fila(fila: dict) -> FichaCliente | None:
    """Convierte una fila cruda de Clientes_Seguridad en FichaCliente, o
    None si la fila está vacía (sin celular ni nombre). Función pura (sin
    I/O): inversa de `fila_desde_ficha`, probadas juntas por round-trip —
    misma idea que `pedido_desde_fila`/`fila_desde_pedido` (ver su
    docstring)."""
    celular = str(fila.get("celular", "")).strip()
    nombre = str(fila.get("nombre", "")).strip()
    if not celular and not nombre:
        return None
    tipo_txt = str(fila.get("tipo", "contado")).strip().lower()
    estado_txt = str(fila.get("estado", "activo")).strip().lower()
    tipo_doc_txt = str(fila.get("tipo_documento", "cedula")).strip().lower()
    try:
        tipo = TipoCliente(tipo_txt)
    except ValueError:
        tipo = TipoCliente.CONTADO
    try:
        estado = EstadoCliente(estado_txt)
    except ValueError:
        estado = EstadoCliente.ACTIVO
    try:
        tipo_documento = TipoDocumento(tipo_doc_txt)
    except ValueError:
        tipo_documento = TipoDocumento.CEDULA
    return FichaCliente(
        id_cliente=str(fila.get("id_cliente", "")).strip(),
        nombre=nombre,
        celular=celular,
        nit=str(fila.get("nit", "")).strip(),
        tipo_documento=tipo_documento,
        tipo=tipo,
        estado=estado,
        saldo_deuda=_num(fila.get("saldo_deuda")),
        correo=str(fila.get("correo", "")).strip(),
        direccion=str(fila.get("direccion", "")).strip(),
        ciudad=str(fila.get("ciudad", "")).strip(),
        placa=str(fila.get("placa", "")).strip(),
        ref_ultimo_pedido=str(fila.get("ref_ultimo_pedido", "")).strip(),
        cupo_credito=_num(fila.get("cupo_credito")),
    )


def fila_desde_ficha(ficha: FichaCliente) -> dict:
    """Convierte una FichaCliente en fila para Clientes_Seguridad. Función
    pura (sin I/O); inversa de `ficha_desde_fila` (ver su docstring)."""
    return {
        "id_cliente": ficha.id_cliente,
        "nombre": ficha.nombre,
        "celular": ficha.celular,
        "nit": ficha.nit,
        "tipo_documento": ficha.tipo_documento.value,
        "tipo": ficha.tipo.value,
        "estado": ficha.estado.value,
        "saldo_deuda": ficha.saldo_deuda,
        "correo": ficha.correo,
        "direccion": ficha.direccion,
        "ciudad": ficha.ciudad,
        "placa": ficha.placa,
        "ref_ultimo_pedido": ficha.ref_ultimo_pedido,
        "cupo_credito": ficha.cupo_credito,
    }


def _fecha_a_texto(valor: datetime | None) -> str:
    return valor.isoformat() if valor else ""


def _texto_a_fecha(valor: str) -> datetime | None:
    texto = str(valor or "").strip()
    if not texto:
        return None
    try:
        return datetime.fromisoformat(texto.replace("Z", "+00:00"))
    except ValueError:
        return None


def _num(valor, defecto: float = 0.0) -> float:
    """Convierte a número tolerando los dos formatos que puede traer una
    celda de Sheets: "1,234.56" (miles con coma, decimal con punto) y
    "3.113" / "1.234,56" (miles con punto, decimal con coma — el locale real
    de la hoja del cliente). La API de Sheets, sin `valueRenderOption`
    explícito, devuelve el texto YA FORMATEADO según el locale de la hoja —
    con locale español un stock de 3113 llega como el string "3.113". Antes
    esto se leía como el float 3.113 y se truncaba con int() a 3 unidades:
    bug real reportado en producción ("dice que solo tiene 3" con 3.113 en
    inventario).

    Regla: el separador (',' o '.') que aparece MÁS A LA DERECHA es el
    decimal candidato, salvo que el grupo después de él tenga exactamente 3
    dígitos — ahí es un separador de miles (nadie usa 3 decimales en COP).
    Cualquier otra aparición de ',' o '.' se trata siempre como miles."""
    try:
        texto = str(valor).strip()
        if not texto:
            return defecto
        pos_decimal = max(texto.rfind(","), texto.rfind("."))
        if pos_decimal != -1:
            frac = texto[pos_decimal + 1:]
            if len(frac) == 3 and texto[:pos_decimal].strip(".,"):
                pos_decimal = -1  # grupo de 3 dígitos => es de miles, no decimal
        if pos_decimal == -1:
            texto = texto.replace(",", "").replace(".", "")
        else:
            entero = texto[:pos_decimal].replace(",", "").replace(".", "")
            texto = f"{entero}.{texto[pos_decimal + 1:]}"
        return float(texto) if texto else defecto
    except (TypeError, ValueError):
        return defecto


def _booleano(valor) -> bool:
    return str(valor or "").strip().lower() in ("1", "true", "si", "sí", "yes", "on", "verdadero")


def _atomico(metodo):
    """Serializa un ciclo COMPLETO de leer-modificar-escribir sobre la hoja.

    Cada escritor de este backend lee la pestaña entera, cambia una fila y la
    reescribe entera. El candado solo cubría `_leer` y `_escribir_todo` por
    SEPARADO, así que entre la lectura y la escritura quedaba una ventana: dos
    turnos simultáneos leían la misma versión, cada uno modificaba su copia, y
    el segundo en escribir borraba el trabajo del primero.

    Reproducido con dos clientes a la vez: uno perdía el turno completo —
    nombre, `kyc_verificado` y `etapa` volvían al estado anterior. Al cliente
    eso le llega como el bot repitiéndole la pregunta de seguridad que ya
    había contestado.

    `_candado` es un RLock justamente para esto: las llamadas anidadas a
    `_leer`/`_escribir_todo` vuelven a tomarlo sin bloquearse.

    OJO — esto protege dentro de UN proceso. Cloud Run sin `--max-instances 1`
    levanta varias instancias, cada una con su propio candado, y ahí la
    carrera vuelve: ver DESPLIEGUE.md.
    """
    @functools.wraps(metodo)
    def envoltura(self, *args, **kwargs):
        with self._candado:
            return metodo(self, *args, **kwargs)
    return envoltura


class BackendSheets(Backend):
    nombre = "sheets"

    def __init__(self, documento_id: str, credenciales_json: str = "",
                 ttl_cache_s: float = 45.0, inventario_documento_id: str = "",
                 inventario_pestana: str = "Stock_Real") -> None:
        if not documento_id:
            raise ValueError("Falta SHEETS_DOCUMENTO_ID")
        self.documento_id = documento_id
        # El inventario puede vivir en otro documento (el que alimenta Odoo). Si
        # no se configura, se usa el mismo documento operativo y la pestaña
        # "Stock_Real" de siempre.
        self.inventario_documento_id = inventario_documento_id or documento_id
        self.inventario_pestana = inventario_pestana or "Stock_Real"
        self._credenciales_json = credenciales_json
        self._servicio = None
        self._candado = threading.RLock()
        self._cache: dict[tuple[str, str], tuple[float, list[dict]]] = {}
        self._ttl = ttl_cache_s
        # Metadata de grilla (sheetId + filas asignadas) por (doc, pestaña),
        # para poder agrandar la hoja antes de escribir más allá de su
        # tamaño actual — ver `_asegurar_capacidad`.
        self._grilla: dict[tuple[str, str], tuple[int, int]] = {}

    # --- plomería -------------------------------------------------------------
    def _api(self):
        if self._servicio is not None:
            return self._servicio
        from googleapiclient.discovery import build  # import perezoso

        if self._credenciales_json:
            from google.oauth2 import service_account

            info = json.loads(self._credenciales_json)
            cred = service_account.Credentials.from_service_account_info(
                info, scopes=ALCANCE
            )
        else:
            import google.auth

            cred, _ = google.auth.default(scopes=ALCANCE)

        self._servicio = build("sheets", "v4", credentials=cred, cache_discovery=False)
        return self._servicio

    def _leer(self, pestana: str, usar_cache: bool = True,
              documento_id: str | None = None) -> list[dict]:
        doc = documento_id or self.documento_id
        clave = (doc, pestana)
        ahora_s = time.monotonic()
        if usar_cache:
            guardado = self._cache.get(clave)
            if guardado and (ahora_s - guardado[0]) < self._ttl:
                return guardado[1]

        # httplib2 (por debajo del cliente de Google) NO es thread-safe: si el
        # refresco de catálogo en segundo plano y una petición de chat leen a la
        # vez, comparten la misma conexión y la corrompen ('NoneType' has no
        # attribute 'read' → SIGABRT que tumba el contenedor). El mismo candado
        # de las escrituras serializa toda la I/O de Sheets sobre un solo hilo.
        # Rango por NOMBRE de pestaña (sin '!A:Z'): trae TODAS las columnas.
        # Un tope fijo en Z (26) truncaba las columnas 27+ al leer —así se
        # perdían kyc_verificado/kyc_campo_pendiente y el bot repetía la
        # pregunta de seguridad en bucle.
        with self._candado:
            respuesta = (
                self._api()
                .spreadsheets()
                .values()
                .get(spreadsheetId=doc, range=pestana)
                .execute(num_retries=3)
            )
        filas = respuesta.get("values", [])
        if not filas:
            self._cache[clave] = (ahora_s, [])
            return []

        cabecera = [str(c).strip() for c in filas[0]]
        registros: list[dict] = []
        for fila in filas[1:]:
            fila = list(fila) + [""] * (len(cabecera) - len(fila))
            registro = {cabecera[i]: fila[i] for i in range(len(cabecera))}
            if any(str(v).strip() for v in registro.values()):
                registros.append(registro)

        self._cache[clave] = (ahora_s, registros)
        return registros

    # Filas de datos por request de escritura. Un catálogo de 50k productos en
    # una sola llamada `values.update` arriesga el límite de tamaño de payload
    # de la API de Sheets (y timeouts) — se parte en lotes sin importar si
    # quien llama (Odoo) manda todo de una vez o por partes: el full-rewrite
    # de `reemplazar_productos` reescribe la pestaña completa en cada flush.
    _FILAS_POR_LOTE = 5000

    @staticmethod
    def _columna_a1(n: int) -> str:
        """Número de columna (1-based) -> letra A1: 1->A, 26->Z, 27->AA, 30->AD.
        Sin esto, un rango fijo 'A:Z' corta las columnas 27+ — que es como se
        perdían en silencio kyc_verificado/kyc_campo_pendiente al recargar
        (la pestaña Clientes ya pasa de 26 columnas), dejando al bot repitiendo
        la pregunta de seguridad porque nunca releía qué campo había pedido."""
        letras = ""
        while n > 0:
            n, resto = divmod(n - 1, 26)
            letras = chr(65 + resto) + letras
        return letras

    @staticmethod
    def _lotes_de_escritura(cabecera: list[str], filas: list[list[str]],
                            tam_lote: int) -> list[tuple[str, list[list[str]]]]:
        """Función pura: parte (encabezado + filas) en (rango_A1, valores) que
        no exceden `tam_lote` filas de datos cada uno. El primer lote incluye
        el encabezado en la fila 1; los siguientes continúan justo debajo."""
        lotes = [("A1", [cabecera] + filas[:tam_lote])]
        fila_inicio = 2 + tam_lote
        for i in range(tam_lote, len(filas), tam_lote):
            trozo = filas[i:i + tam_lote]
            lotes.append((f"A{fila_inicio}", trozo))
            fila_inicio += len(trozo)
        return lotes

    def _sheet_id_y_filas(self, doc: str, pestana: str) -> tuple[int, int]:
        """(sheetId, filas asignadas a la grilla) — Sheets rechaza escribir
        más allá de las filas que la grilla tiene reservadas ("exceeds grid
        limits"), aunque la hoja esté vacía más abajo. Se cachea porque
        cambia poco y evita una llamada extra en cada escritura normal."""
        clave = (doc, pestana)
        if clave in self._grilla:
            return self._grilla[clave]
        meta = self._api().spreadsheets().get(
            spreadsheetId=doc, fields="sheets.properties"
        ).execute(num_retries=3)
        for hoja in meta.get("sheets", []):
            props = hoja.get("properties", {})
            if props.get("title") == pestana:
                sheet_id = props["sheetId"]
                filas = props.get("gridProperties", {}).get("rowCount", 1000)
                self._grilla[clave] = (sheet_id, filas)
                return (sheet_id, filas)
        raise ValueError(f"Pestaña {pestana!r} no existe en el documento {doc}")

    def _asegurar_capacidad(self, doc: str, pestana: str, filas_necesarias: int) -> None:
        """Agranda la grilla de la pestaña si hace falta ANTES de escribir.
        Con catálogos que crecen con el tiempo (Odoo re-sincronizando 50k
        productos), la hoja empieza con menos filas de las que hacen falta y
        `values.update` más allá del tamaño actual falla con "exceeds grid
        limits" — se vio en vivo con el sync real (grilla en 5001 filas,
        catálogo creciendo más allá de eso)."""
        sheet_id, filas_actuales = self._sheet_id_y_filas(doc, pestana)
        if filas_actuales >= filas_necesarias:
            return
        nuevo_total = filas_necesarias + 1000  # margen para que no haya que agrandar en cada flush
        self._api().spreadsheets().batchUpdate(
            spreadsheetId=doc,
            body={"requests": [{
                "updateSheetProperties": {
                    "properties": {"sheetId": sheet_id,
                                   "gridProperties": {"rowCount": nuevo_total}},
                    "fields": "gridProperties.rowCount",
                }
            }]},
        ).execute(num_retries=3)
        self._grilla[(doc, pestana)] = (sheet_id, nuevo_total)

    def _escribir_todo(self, pestana: str, registros: list[dict],
                       documento_id: str | None = None) -> None:
        """Reescribe la pestaña completa, por lotes. Escribe PRIMERO y limpia
        el excedente DESPUÉS: si una llamada falla a mitad de camino (p. ej.
        cuota 429), la hoja queda con filas de más o desactualizadas
        (recuperable en el próximo flush) en vez de vacía. El orden inverso
        —limpiar y luego escribir— dejaba la hoja completamente vacía cuando
        el `update` fallaba, y así se perdió el catálogo una vez."""
        doc = documento_id or self.documento_id
        cabecera = CABECERAS[pestana]
        filas = [[str(r.get(col, "")) for col in cabecera] for r in registros]
        lotes = self._lotes_de_escritura(cabecera, filas, self._FILAS_POR_LOTE)
        total_filas = 1 + len(filas)  # + encabezado

        with self._candado:
            self._asegurar_capacidad(doc, pestana, total_filas)
            api = self._api().spreadsheets().values()
            for rango, valores in lotes:
                api.update(
                    spreadsheetId=doc,
                    range=f"{pestana}!{rango}",
                    valueInputOption="RAW",
                    body={"values": valores},
                ).execute(num_retries=3)
            # Borrar solo las filas que sobran debajo (cuando el catálogo
            # nuevo es más corto que el anterior). El rango abarca hasta la
            # última columna real (no un tope fijo en Z), para no dejar basura
            # en las columnas 27+ de las filas eliminadas.
            ultima_col = self._columna_a1(len(cabecera))
            api.clear(
                spreadsheetId=doc,
                range=f"{pestana}!A{total_filas + 1}:{ultima_col}",
            ).execute(num_retries=3)
        self._cache.pop((doc, pestana), None)

    # --- reinicio de demo -------------------------------------------------------
    # Pestañas de CONVERSACIÓN (viven en el documento operativo) — se vacían.
    # Nunca incluye Stock_Real, Clientes_Seguridad ni Condiciones_Comerciales.
    _PESTANAS_CONVERSACION = (
        "Clientes", "Consentimientos", "Carritos", "Pedidos", "Envios",
        "Perfil_Cliente", "Pagos_Parciales",
    )

    @_atomico
    def reiniciar_conversaciones(self) -> dict[str, int]:
        """Devuelve, por pestaña, cuántas filas se borraron (-1 si la pestaña
        no existe o falló — no detiene el resto, para que una pestaña que el
        usuario aún no creó no bloquee el reinicio de las demás)."""
        borrados: dict[str, int] = {}
        for pestana in self._PESTANAS_CONVERSACION:
            try:
                actuales = self._leer(pestana, usar_cache=False, documento_id=self.documento_id)
                self._escribir_todo(pestana, [], documento_id=self.documento_id)
                borrados[pestana] = len(actuales)
            except Exception:
                log.warning("reiniciar_conversaciones: no se pudo vaciar %s", pestana, exc_info=True)
                borrados[pestana] = -1
        return borrados

    # --- catálogo -------------------------------------------------------------
    def refrescar_cache(self) -> None:
        """Fuerza la relectura del catálogo para renovar el caché. La API la
        llama en segundo plano cada pocos segundos, de modo que las búsquedas
        del chat siempre leen de memoria (rápido) en vez de esperar a Sheets."""
        self._leer(self.inventario_pestana, usar_cache=False,
                   documento_id=self.inventario_documento_id)

    def listar_productos(self) -> list[Producto]:
        filas = self._leer(self.inventario_pestana,
                           documento_id=self.inventario_documento_id)
        if not filas:
            return []
        # Resuelve los alias de columna UNA vez usando los encabezados reales de
        # la hoja (aceptando los nombres en español del export de Odoo).
        cabecera = {_norm_encabezado(k): k for k in filas[0].keys()}
        mapa = _indice_alias(cabecera)
        salida = []
        for r in filas:
            producto = producto_desde_fila(r, mapa)
            if producto is not None:
                salida.append(producto)
        return salida

    @_atomico
    def reemplazar_productos(self, productos: list[Producto]) -> int:
        # El inventario se escribe SIEMPRE en el documento/pestaña de inventario
        # (que puede ser distinto del operativo). Odoo alimenta este catálogo por
        # webhook a `/stock/sync` — es el bot quien escribe la hoja, no Odoo
        # directamente, así que aquí no hay ninguna sincronización externa con la
        # cual pelear. (Requiere que la cuenta de servicio sea editora de esa
        # hoja; si es de solo lectura, la escritura falla y el flush reencola.)
        self._escribir_todo(
            self.inventario_pestana,
            [
                {
                    "default_code": p.default_code,
                    "name": p.name,
                    "list_price": p.list_price,
                    "stock_real": p.stock_real,
                    "marca": p.marca,
                    "modelo": p.modelo,
                    "categoria": p.categoria,
                    "anio_desde": p.anio_desde,
                    "anio_hasta": p.anio_hasta,
                    "imagen_url": p.imagen_url,
                    "codigo_barras": p.codigo_barras,
                }
                for p in productos
            ],
            documento_id=self.inventario_documento_id,
        )
        return len(productos)

    # --- clientes -------------------------------------------------------------
    def listar_clientes(self) -> list[Cliente]:
        return [cliente_desde_fila(r) for r in self._leer("Clientes")]

    @_atomico
    def guardar_cliente(self, cliente: Cliente) -> None:
        registros = self._leer("Clientes", usar_cache=False)
        nuevo = fila_desde_cliente(cliente)
        for r in registros:
            mismo_tel = cliente.telefono and str(r.get("telefono", "")).strip() == cliente.telefono
            # Match por chat_id+canal SIEMPRE, no solo cuando cliente.telefono
            # está vacío: Telegram/n8n no siempre reenvía el teléfono en cada
            # mensaje. Si esto se limitaba a "sin teléfono", el primer turno
            # en que el teléfono SÍ llegaba no encontraba la fila ya existente
            # (guardada antes sin teléfono) y creaba una fila NUEVA duplicada
            # — dejando la vieja fila huérfana, todavía en TIPO/esperando_nit.
            # En un turno posterior sin teléfono, `obtener_cliente_por_chat`
            # podía volver a levantar esa fila vieja y el bot "olvidaba" que
            # ya había validado la identificación, pidiéndola de nuevo.
            mismo_chat = (
                str(r.get("chat_id", "")).strip() == cliente.chat_id
                and str(r.get("canal", "")).strip() == cliente.canal
                and cliente.chat_id
            )
            if mismo_tel or mismo_chat:
                nuevo["creado_en"] = r.get("creado_en") or nuevo["creado_en"]
                r.update(nuevo)
                break
        else:
            registros.append(nuevo)
        self._escribir_todo("Clientes", registros)

    # --- carrito --------------------------------------------------------------
    def leer_carrito(self, telefono: str) -> Carrito:
        lineas, ultima = [], None
        for r in self._leer("Carritos"):
            if str(r.get("telefono", "")).strip() != telefono:
                continue
            qty = int(_num(r.get("qty")))
            if qty <= 0:  # borrado suave
                continue
            lineas.append(
                LineaPedido(
                    default_code=str(r.get("default_code", "")).strip(),
                    name=str(r.get("name", "")).strip(),
                    qty=qty,
                    precio_unitario=_num(r.get("precio_unitario")),
                )
            )
            fecha = _texto_a_fecha(r.get("actualizado_en", ""))
            if fecha and (ultima is None or fecha > ultima):
                ultima = fecha
        return Carrito(telefono=telefono, lineas=lineas, actualizado_en=ultima)

    @_atomico
    def escribir_carrito(self, carrito: Carrito) -> None:
        registros = self._leer("Carritos", usar_cache=False)
        marca = _fecha_a_texto(carrito.actualizado_en or ahora())
        deseadas = {l.default_code: l for l in carrito.lineas if l.qty > 0}

        for r in registros:
            if str(r.get("telefono", "")).strip() != carrito.telefono:
                continue
            codigo = str(r.get("default_code", "")).strip()
            linea = deseadas.pop(codigo, None)
            if linea:
                r.update({
                    "name": linea.name,
                    "qty": linea.qty,
                    "precio_unitario": linea.precio_unitario,
                    "actualizado_en": marca,
                })
            elif int(_num(r.get("qty"))) > 0:
                r.update({"qty": 0, "actualizado_en": marca})

        for linea in deseadas.values():
            registros.append({
                "telefono": carrito.telefono,
                "default_code": linea.default_code,
                "name": linea.name,
                "qty": linea.qty,
                "precio_unitario": linea.precio_unitario,
                "actualizado_en": marca,
            })
        self._escribir_todo("Carritos", registros)

    # --- pedidos --------------------------------------------------------------
    def listar_pedidos(self, telefono: str | None = None) -> list[Pedido]:
        salida = []
        for r in self._leer("Pedidos"):
            pedido = pedido_desde_fila(r)
            if pedido is None:
                continue
            if telefono and pedido.telefono != telefono:
                continue
            salida.append(pedido)
        return sorted(salida, key=lambda p: p.creado_en)

    @_atomico
    def guardar_pedido(self, pedido: Pedido) -> None:
        registros = self._leer("Pedidos", usar_cache=False)
        nuevo = fila_desde_pedido(pedido)
        for r in registros:
            if str(r.get("pedido_id", "")).strip() == pedido.pedido_id:
                r.update(nuevo)
                break
        else:
            registros.append(nuevo)
        self._escribir_todo("Pedidos", registros)

    # --- envíos ---------------------------------------------------------------
    def listar_envios(self, telefono: str | None = None) -> list[Envio]:
        salida = []
        for r in self._leer("Envios", usar_cache=False):
            pid = str(r.get("pedido_id", "")).strip()
            if not pid:
                continue
            if telefono and str(r.get("telefono", "")).strip() != telefono:
                continue
            try:
                estado = EstadoEnvio(str(r.get("estado", "")).strip())
            except ValueError:
                estado = EstadoEnvio.CONFIRMADO
            salida.append(
                Envio(
                    pedido_id=pid,
                    telefono=str(r.get("telefono", "")).strip(),
                    canal=str(r.get("canal", "telegram")).strip() or "telegram",
                    destino=str(r.get("destino", "")).strip(),
                    estado=estado,
                    direccion_destino=str(r.get("direccion_destino", "")).strip(),
                    transportadora=str(r.get("transportadora", "")).strip(),
                    numero_guia=str(r.get("numero_guia", "")).strip(),
                    creado_en=_texto_a_fecha(r.get("creado_en", "")) or ahora(),
                    eta_at=_texto_a_fecha(r.get("eta_at", "")),
                    estado_notificado=str(r.get("estado_notificado", "")).strip(),
                    confirmado_en=_texto_a_fecha(r.get("confirmado_en", "")),
                    nota=str(r.get("nota", "")).strip(),
                )
            )
        return sorted(salida, key=lambda e: e.creado_en)

    @_atomico
    def guardar_envio(self, envio: Envio) -> None:
        registros = self._leer("Envios", usar_cache=False)
        nuevo = {
            "pedido_id": envio.pedido_id,
            "telefono": envio.telefono,
            "canal": envio.canal,
            "destino": envio.destino,
            "estado": envio.estado.value,
            "direccion_destino": envio.direccion_destino,
            "transportadora": envio.transportadora,
            "numero_guia": envio.numero_guia,
            "creado_en": _fecha_a_texto(envio.creado_en),
            "eta_at": _fecha_a_texto(envio.eta_at),
            "estado_notificado": envio.estado_notificado,
            "confirmado_en": _fecha_a_texto(envio.confirmado_en),
            "nota": envio.nota,
        }
        for r in registros:
            if str(r.get("pedido_id", "")).strip() == envio.pedido_id:
                r.update(nuevo)
                break
        else:
            registros.append(nuevo)
        self._escribir_todo("Envios", registros)

    # --- fichas / consentimiento / perfil (v5) --------------------------------
    def listar_fichas(self) -> list[FichaCliente]:
        try:
            filas = self._leer("Clientes_Seguridad")
        except Exception:
            log.warning("Pestaña Clientes_Seguridad no disponible")
            return []
        return [f for r in filas if (f := ficha_desde_fila(r)) is not None]

    @_atomico
    def guardar_ficha(self, ficha: FichaCliente) -> None:
        if not ficha.id_cliente:
            ficha.id_cliente = self.siguiente_id_cliente()
        registros = self._leer("Clientes_Seguridad", usar_cache=False)
        nuevo = fila_desde_ficha(ficha)
        for r in registros:
            if str(r.get("id_cliente", "")).strip() == ficha.id_cliente:
                r.update(nuevo)
                break
            mismo_cel = ficha.celular and str(r.get("celular", "")).strip() == ficha.celular
            if mismo_cel:
                r.update(nuevo)
                break
        else:
            registros.append(nuevo)
        self._escribir_todo("Clientes_Seguridad", registros)

    def listar_consentimientos(self) -> list[Consentimiento]:
        try:
            filas = self._leer("Consentimientos")
        except Exception:
            return []
        salida = []
        for r in filas:
            aceptado = str(r.get("aceptado", "")).strip().lower() in (
                "1", "true", "si", "sí", "yes", "on",
            )
            salida.append(
                Consentimiento(
                    id_cliente=str(r.get("id_cliente", "")).strip(),
                    canal=str(r.get("canal", "telegram")).strip() or "telegram",
                    destino=str(r.get("destino", "")).strip(),
                    aceptado=aceptado,
                    fecha=_texto_a_fecha(r.get("fecha", "")),
                )
            )
        return salida

    @_atomico
    def guardar_consentimiento(self, registro: Consentimiento) -> None:
        registros = self._leer("Consentimientos", usar_cache=False)
        nuevo = {
            "id_cliente": registro.id_cliente,
            "canal": registro.canal,
            "destino": registro.destino,
            "aceptado": "true" if registro.aceptado else "false",
            "fecha": _fecha_a_texto(registro.fecha or ahora()),
        }
        for r in registros:
            mismo_id = (
                registro.id_cliente
                and str(r.get("id_cliente", "")).strip() == registro.id_cliente
                and str(r.get("canal", "")).strip() == registro.canal
            )
            mismo_dest = (
                str(r.get("canal", "")).strip() == registro.canal
                and str(r.get("destino", "")).strip() == registro.destino
            )
            if mismo_id or mismo_dest:
                r.update(nuevo)
                break
        else:
            registros.append(nuevo)
        self._escribir_todo("Consentimientos", registros)

    def listar_perfiles(self) -> list[PerfilCliente]:
        try:
            filas = self._leer("Perfil_Cliente")
        except Exception:
            return []
        salida = []
        for r in filas:
            cid = str(r.get("id_cliente", "")).strip()
            if not cid:
                continue
            salida.append(
                PerfilCliente(
                    id_cliente=cid,
                    nombre_preferido=str(r.get("nombre_preferido", "")).strip(),
                    vehiculos=str(r.get("vehiculos", "")).strip(),
                    notas=str(r.get("notas", "")).strip(),
                    preferencias=str(r.get("preferencias", "")).strip(),
                    ultima_interaccion=_texto_a_fecha(r.get("ultima_interaccion", "")),
                )
            )
        return salida

    @_atomico
    def guardar_perfil(self, perfil: PerfilCliente) -> None:
        registros = self._leer("Perfil_Cliente", usar_cache=False)
        nuevo = {
            "id_cliente": perfil.id_cliente,
            "nombre_preferido": perfil.nombre_preferido,
            "vehiculos": perfil.vehiculos,
            "notas": perfil.notas,
            "preferencias": perfil.preferencias,
            "ultima_interaccion": _fecha_a_texto(perfil.ultima_interaccion or ahora()),
        }
        for r in registros:
            if str(r.get("id_cliente", "")).strip() == perfil.id_cliente:
                r.update(nuevo)
                break
        else:
            registros.append(nuevo)
        self._escribir_todo("Perfil_Cliente", registros)

    def listar_condiciones(self) -> list[CondicionesComerciales]:
        try:
            filas = self._leer("Condiciones_Comerciales")
        except Exception:
            log.warning("Pestaña Condiciones_Comerciales no disponible")
            return []
        salida = []
        for r in filas:
            cid = str(r.get("id_cliente", "")).strip()
            if not cid:
                continue
            salida.append(
                CondicionesComerciales(
                    id_cliente=cid,
                    bodega_asignada=str(r.get("bodega_asignada", "")).strip().upper(),
                    ajuste_precio_pct=_num(r.get("ajuste_precio_pct")),
                )
            )
        return salida

    def listar_pagos_parciales(self, pedido_id: str) -> list[PagoParcial]:
        try:
            filas = self._leer("Pagos_Parciales")
        except Exception:
            return []
        salida = []
        for r in filas:
            if str(r.get("pedido_id", "")).strip() != pedido_id:
                continue
            salida.append(
                PagoParcial(
                    pedido_id=pedido_id,
                    referencia=str(r.get("referencia", "")).strip(),
                    monto=_num(r.get("monto")),
                    fuente=str(r.get("fuente", "wompi")).strip() or "wompi",
                    evento_id=str(r.get("evento_id", "")).strip(),
                    fecha=_texto_a_fecha(r.get("fecha", "")),
                )
            )
        return salida

    @_atomico
    def guardar_pago_parcial(self, registro: PagoParcial) -> None:
        registros = self._leer("Pagos_Parciales", usar_cache=False)
        # Idempotencia: un evento_id repetido (reintento de webhook) no se suma dos veces.
        if registro.evento_id and any(
            str(r.get("evento_id", "")).strip() == registro.evento_id for r in registros
        ):
            return
        registros.append(
            {
                "pedido_id": registro.pedido_id,
                "referencia": registro.referencia,
                "monto": registro.monto,
                "fuente": registro.fuente,
                "evento_id": registro.evento_id,
                "fecha": _fecha_a_texto(registro.fecha or ahora()),
            }
        )
        self._escribir_todo("Pagos_Parciales", registros)
