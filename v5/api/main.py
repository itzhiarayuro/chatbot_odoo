"""Punto de entrada de la API.

Todos los endpoints que n8n y Cloud Scheduler pueden llamar:
  POST /chat                  mensaje entrante de cualquier canal
  POST /pagos/comprobante     foto del pago (base64) + pedido_id opcional
  POST /pagos/webhook         confirmación firmada de Wompi (pagos parciales)
  POST /logistica/tick        avanza todos los envíos vivos (idempotente)
  POST /reservas/tick         libera pedidos cuya reserva venció sin pago
  POST /stock/sync            n8n avisa que el stock cambió en Odoo
  GET  /health                Cloud Run / balanceador lo sondea cada 30 s
"""

from __future__ import annotations

import asyncio
import hmac
import logging
import re
import time
import ipaddress
import socket
import unicodedata
from urllib.parse import urlparse
from zoneinfo import ZoneInfo
from datetime import datetime, timedelta, timezone
from typing import Any
from contextlib import asynccontextmanager
from dataclasses import dataclass, field as dataclass_field
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException, Request, status
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from .backends import construir_backend, obtener_backend
from .canales.formato_chat import para_canal
from .canales.notificador import Notificador
from .ciclo import pedido_pendiente_de_pago, procesar_pago, tick_logistica, tick_reservas
from .config import Config, obtener_config
from .eventos import obtener_registro_eventos, recortar
from .eventos.lecturas import (
    calcular_atribucion_agregada,
    calcular_cross_sell,
    calcular_embudo,
    calcular_serie_diaria,
    detalle_cliente,
    detalle_conversacion,
    listar_conversaciones,
)
from .eventos.modelos import TipoEvento
from .flujo import (
    corregir_typos_repuesto,
    gate_consentimiento,
    gate_identificacion,
    gate_kyc,
    gate_nit,
    gate_registro,
    identificar,
    interpretar_si_no,
)
from .inventario import inferir_vehiculo
from .herramientas import todas as todas_las_herramientas
from .herramientas.pedidos import (
    MENSAJE_DIRECCION_A_CORREGIR,
    EntradaRegistrarPedido,
    _escalar_a_asesor,
    _registrar_pedido,
)
from .herramientas.perfil import obtener_perfil, tocar_perfil
from .herramientas.registro import Contexto
from .ia.agente import Agente, MemoriaConversaciones
from .ia.persona import construir_sistema
from .ia.rotador import Rotador
from .modelos import (
    Carrito, Cliente, EstadoPedido, Mensaje, PagoParcial, Producto, ahora, redondear,
)
from .pagos.wompi import pedido_id_desde_referencia, validar_evento
from .panel import PANEL_HTML
from .panel_config import PANEL_CONFIG_HTML
from .secretos import guardar_config_mutable
from .vigilante import obtener_bitacora
from .vigilante.circuito import CircuitoRemediacion
from .vigilante.tick import ejecutar_tick

log = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s — %(message)s")

# ---------------------------------------------------------------------------
# Estado global del proceso
# ---------------------------------------------------------------------------

_config: Config
_memoria: MemoriaConversaciones
_agente: Agente
_notificador: Notificador | None = None

# --- buffer de sincronización de stock -------------------------------------
# Odoo manda un webhook por producto (~200 por ciclo). Escribir a Sheets en
# cada uno desborda la cuota (60/min) y crea condiciones de carrera. En vez de
# eso, acumulamos aquí y escribimos el catálogo completo de una sola vez con un
# debounce corto: la ráfaga entera se colapsa en 1 lectura + 1 escritura.
#
# Con catálogos grandes (Odoo re-sincronizando 50k productos, uno por webhook)
# cada flush reescribe el catálogo ACUMULADO completo — con miles de filas eso
# ya son varias llamadas de escritura por lote (ver `_lotes_de_escritura`), no
# una sola. Un tope de buffer bajo (100) dispara un flush casi por cada
# ráfaga corta y satura la cuota de 60 escrituras/min de Sheets (confirmado en
# vivo: 429 "RATE_LIMIT_EXCEEDED" repetido durante una carga inicial de 50k).
# Con un tope alto, cada flush cubre miles de productos nuevos de una vez,
# bajando drásticamente cuántas reescrituras completas hacen falta para
# terminar la carga.
_stock_pendiente: dict[str, "Producto"] = {}
_flush_task: asyncio.Task | None = None
_buffer_lock: asyncio.Lock | None = None  # se crea en el ciclo de vida
_STOCK_DEBOUNCE_S = 30.0
_STOCK_TOPE_BUFFER = 10000

# --- catálogo caliente en memoria ------------------------------------------
# Leer miles de productos de Sheets en vivo tarda 1-5 s. Un refresco periódico
# en segundo plano mantiene el caché del backend caliente, para que las
# búsquedas del chat lean de memoria en vez de esperar a Sheets cada vez.
_refresco_task: asyncio.Task | None = None
_CATALOGO_REFRESCO_S = 15.0


@asynccontextmanager
async def _ciclo_de_vida(_app: FastAPI):
    global _config, _memoria, _agente, _notificador, _buffer_lock, _refresco_task
    global _circuito_vigilante

    _config = Config()
    _circuito_vigilante = CircuitoRemediacion(max_por_hora=_config.vigilante_max_alertas_hora)
    construir_backend(_config)
    # Usa la MISMA instancia singleton que los endpoints (obtener_backend), para
    # que el precalentamiento y el refresco de caché beneficien a las búsquedas
    # reales del chat y no a una instancia paralela descartada.
    backend = obtener_backend()
    _buffer_lock = asyncio.Lock()

    rotador = Rotador(config=_config)
    _memoria = MemoriaConversaciones(turnos_max=_config.ia_turnos_memoria)
    herramientas = todas_las_herramientas()
    _agente = Agente(rotador, herramientas, _memoria, _config)

    if not _config.api_token and not _config.modo_simulado:
        log.error(
            "API_TOKEN no está configurado en un despliegue real — los endpoints "
            "sensibles (incluido /pagos/aprobar) rechazarán las llamadas hasta "
            "que se defina. Configúralo como variable de entorno."
        )

    if _config.backend == "sheets":
        # Recordatorio operativo: la exclusión mutua de backends/sheets.py es un
        # candado DEL PROCESO, y cada escritor reescribe la pestaña entera. Con
        # dos instancias de Cloud Run, dos escrituras simultáneas se pisan y una
        # se pierde — reproducido: dos pedidos distintos con el mismo
        # consecutivo, y el primero desaparece de la hoja con su link de pago ya
        # enviado. Ver la sección "--max-instances 1" de DESPLIEGUE.md.
        log.warning(
            "BACKEND=sheets: este servicio DEBE desplegarse con --max-instances 1. "
            "Con más de una instancia, dos escrituras simultáneas se pisan y se "
            "pierden pedidos (ver DESPLIEGUE.md)."
        )

    if _config.config_admin_token and not _config.analitica_token:
        log.warning(
            "ANALITICA_TOKEN no está configurado: /analitica/* está aceptando "
            "CONFIG_ADMIN_TOKEN, que también reescribe las credenciales de pago "
            "en /admin/config/guardar. Configúralo antes de darle el panel a un "
            "vendedor."
        )

    if _config.n8n_notificar_url:
        _notificador = Notificador(
            _config.n8n_notificar_url, token=_config.n8n_notificar_token
        )
        log.info("Notificador apuntando a %s", _config.n8n_notificar_url)
        if not _config.n8n_notificar_token:
            log.warning(
                "N8N_NOTIFICAR_TOKEN vacío: los mensajes al cliente (con su "
                "teléfono y las facturas en PDF) salen sin autenticar."
            )
    else:
        log.warning("N8N_NOTIFICAR_URL no configurada — los mensajes proactivos no saldrán")

    # Precalienta el catálogo para que el primer chat no pague la lectura lenta
    # de Sheets, y arranca el refresco periódico en segundo plano.
    try:
        await asyncio.to_thread(backend.refrescar_cache)
    except Exception:
        log.warning("No se pudo precargar el catálogo al arrancar", exc_info=True)
    _refresco_task = asyncio.create_task(_refrescar_catalogo(backend))

    yield

    # Flush final: no perder lo que quedó en el buffer al apagar.
    if _refresco_task:
        _refresco_task.cancel()
    # Ni los eventos que todavía se estaban escribiendo (ver
    # eventos/registro.py::drenar).
    await obtener_registro_eventos().drenar()
    if _stock_pendiente:
        await _flush_stock(obtener_backend())
    if _notificador:
        await _notificador.aclose()


async def _refrescar_catalogo(backend) -> None:
    """Mantiene caliente el caché del catálogo en segundo plano: cada
    `_CATALOGO_REFRESCO_S` segundos relee el catálogo del backend, de modo que
    las búsquedas del chat leen de memoria (microsegundos) en vez de pegarle a
    Sheets en vivo (1-5 s con miles de productos)."""
    while True:
        try:
            await asyncio.sleep(_CATALOGO_REFRESCO_S)
            await asyncio.to_thread(backend.refrescar_cache)
        except asyncio.CancelledError:
            break
        except Exception:
            log.warning("Refresco de catálogo falló; se reintenta", exc_info=True)


app = FastAPI(
    title="Chatbot Odoo v5",
    description="Motor de ventas — n8n es solo la tubería",
    version="5.0.0",
    lifespan=_ciclo_de_vida,
)

# CORS solo para /analitica/*, y solo si se configuró el origen del panel
# (React/Next, hosting aparte). /panel y /admin/config no lo necesitan: los
# sirve esta misma API (mismo origen).
_origen_panel = Config().panel_analitica_origen
if _origen_panel:
    from fastapi.middleware.cors import CORSMiddleware

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[_origen_panel],
        allow_methods=["GET"],
        allow_headers=["x-api-key"],
    )

# ---------------------------------------------------------------------------
# Modelos de request / response
# ---------------------------------------------------------------------------


class EntradaChat(BaseModel):
    # Topes de tamaño: sin ellos la API aceptaba 200.000 caracteres de texto y
    # una imagen base64 de 8 MB con HTTP 200 (verificado). El texto entra al
    # prompt del modelo, así que un mensaje largo es costo y latencia reales
    # por cada turno. Los topes son holgados frente a lo que dejan pasar
    # WhatsApp (~4.096) y Telegram, así que ningún mensaje legítimo se corta.
    telefono: str = Field(default="", max_length=40)
    texto: str = Field(default="", max_length=8_000)
    canal: str = Field(default="telegram", max_length=40)
    chat_id: str = Field(default="", max_length=120)
    # ~7 MB en base64 ≈ 5 MB de foto: más que cualquier comprobante real.
    imagen_b64: str | None = Field(default=None, max_length=7_000_000)


class ItemStock(BaseModel):
    default_code: str
    name: str = ""
    list_price: float = 0.0
    qty_available: float = 0.0
    # Campos de filtro por vehículo, opcionales — Odoo los manda como False
    # cuando están vacíos, o en distintas formas según el campo relacional
    # (many2one/many2many). Se normalizan en `_texto_relacion`/`_texto_o_vacio`.
    barcode: Any = False
    categ_id: Any = False
    product_tag_ids: Any = []
    # Odoo (plan gratuito) manda la marca ya resuelta como texto plano en este
    # campo — ej. "GTI, IDEAL". Reemplaza a product_tag_ids, que llegaba como
    # ids pelados ([5, 20]) que la API no podía traducir a nombre.
    x_marca_texto: Any = ""


class EntradaStockSync(BaseModel):
    productos: list[ItemStock] = Field(default_factory=list)


class EntradaComprobante(BaseModel):
    telefono: str
    pedido_id: str = ""
    imagen_b64: str = ""
    referencia: str = ""
    canal: str = "telegram"


class EntradaAprobarPago(BaseModel):
    pedido_id: str


class EntradaProbarOdoo(BaseModel):
    odoo_url: str = ""
    odoo_db: str = ""
    odoo_usuario: str = ""
    odoo_password: str = ""


class EntradaGuardarConfig(BaseModel):
    # Todos opcionales: un campo vacío significa "no cambiar esto" — así el
    # formulario puede guardar solo Odoo, solo Wompi, o ambos a la vez sin
    # pisar con "" lo que no se tocó.
    backend: str = ""
    odoo_url: str = ""
    odoo_db: str = ""
    odoo_usuario: str = ""
    odoo_password: str = ""
    pago: str = ""
    wompi_public_key: str = ""
    wompi_integrity_secret: str = ""
    wompi_events_secret: str = ""


class SalidaChat(BaseModel):
    respuesta: str
    pedir_telefono: bool = False
    ms: int = 0


# ---------------------------------------------------------------------------
# Autenticación mínima
# ---------------------------------------------------------------------------


def _verificar_token(x_api_key: str | None) -> None:
    # Sin token configurado la API queda abierta. Es cómodo para pruebas
    # locales, pero en un despliegue real significaría que cualquiera puede,
    # p.ej., aprobar pagos (`/pagos/aprobar`). Por eso, si NO estamos en modo
    # simulado y falta el token, se rechaza en vez de dejar pasar: fallar
    # cerrado, no abierto. El arranque además avisa (ver `_ciclo_de_vida`).
    if not _config.api_token:
        if _config.modo_simulado:
            return
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail="API sin token configurado")
    # Comparación en tiempo constante: no filtrar el token por diferencias de
    # tiempo de respuesta.
    if not hmac.compare_digest(x_api_key or "", _config.api_token):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail="Token inválido")


def _verificar_token_config(x_api_key: str | None) -> None:
    """Auth de /admin/config — token PROPIO (`CONFIG_ADMIN_TOKEN`), nunca el
    `API_TOKEN` compartido con n8n/Odoo/panel de pagos (ver docstring de
    `panel_config.py`). Sin este token configurado, la página queda
    cerrada — no hay modo "abierto" para credenciales de pago."""
    if not _config.config_admin_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail="CONFIG_ADMIN_TOKEN no está configurado")
    if not hmac.compare_digest(x_api_key or "", _config.config_admin_token):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail="Token inválido")


def _verificar_token_analitica(x_api_key: str | None) -> None:
    """Auth de /analitica/* — token de SOLO LECTURA (`ANALITICA_TOKEN`).

    Es el token que termina en el navegador de cada vendedor que abre el panel
    comercial, así que no puede ser el mismo que reescribe las credenciales de
    pago (`CONFIG_ADMIN_TOKEN`, ver `_verificar_token_config`). Mientras no se
    configure, se sigue aceptando el de admin para no dejar el panel afuera de
    un despliegue ya montado — pero el arranque lo advierte."""
    esperado = _config.analitica_token or _config.config_admin_token
    if not esperado:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail="ANALITICA_TOKEN no está configurado")
    if hmac.compare_digest(x_api_key or "", esperado):
        return
    # Un despliegue a medio migrar puede seguir mandando el de admin.
    if _config.analitica_token and _config.config_admin_token and hmac.compare_digest(
        x_api_key or "", _config.config_admin_token
    ):
        return
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token inválido")


def _enmascarar(valor: str) -> str:
    """Últimos 4 caracteres visibles, el resto en puntos — para mostrar en
    la UI que algo YA está guardado sin revelar el secreto completo."""
    if not valor:
        return ""
    if len(valor) <= 4:
        return "•" * len(valor)
    return "•" * (len(valor) - 4) + valor[-4:]


def _sin_tildes(texto: str) -> str:
    """minúsculas y sin diacríticos, para comparar frases del modelo.

    Los guardarraíles de más abajo buscan frases literales. Comparar contra
    `texto.lower()` a secas los hacía inútiles en la práctica: los proveedores
    de IA gratuitos escriben español SIN tildes muy a menudo, y entonces
    "su pedido esta confirmado" o "ya quedo pagado" pasaban derecho por no
    coincidir con "está"/"quedó". Verificado contra las respuestas reales de
    producción: 4 de 5 alucinaciones típicas se colaban por esto."""
    return "".join(
        c for c in unicodedata.normalize("NFD", (texto or "").lower())
        if unicodedata.category(c) != "Mn"
    )


# Frases que afirman que el pago/pedido ya quedó resuelto. El modelo de IA
# (gratis, sin garantías de fidelidad) puede alucinar una de estas aunque la
# herramienta real haya dicho lo contrario — pasó en producción: el cliente
# escribió "ya pagué" + su código 2FA, la herramienta contestó (correctamente)
# "cuando el pago quede confirmado, despachamos", y el modelo igual le mandó
# al cliente "el pedido está confirmado y en ruta" sin que hubiera pago real
# (ni webhook de Wompi ni comprobante). Esto no se resuelve con más prompt —
# ya se le pidió explícitamente decir la verdad y falló — así que se verifica
# contra el estado real del pedido antes de dejar salir la respuesta.
_FRASES_CONFIRMACION_PAGO = (
    "en ruta", "en despacho", "número de guía", "numero de guia",
    "pedido confirmado", "pedido está confirmado", "ya está pagado",
    "queda pagado", "quedó pagado", "pago fue confirmado",
    "confirmado y en", "le envío la factura", "le envio la factura",
    "factura en pdf",
)


def _corregir_afirmacion_falsa_de_pago(texto: str, backend, telefono: str) -> str:
    """Si la respuesta suena a "ya pagó / ya se despachó" pero el pedido real
    del cliente no llegó a PAGADO/FACTURADO, se reemplaza por el estado
    verdadero. Nunca al revés: si el texto no contiene esas frases, no se
    toca — esto es un backstop, no un reescritor general."""
    if not telefono:
        return texto
    bajo = _sin_tildes(texto)
    if not any(_sin_tildes(frase) in bajo for frase in _FRASES_CONFIRMACION_PAGO):
        return texto
    pedidos = backend.listar_pedidos(telefono)
    if not pedidos:
        return texto
    reciente = max(pedidos, key=lambda p: p.creado_en)
    if reciente.estado in (EstadoPedido.PAGADO, EstadoPedido.FACTURADO):
        return texto
    log.warning(
        "Respuesta corregida: el modelo afirmó pago/despacho confirmado pero "
        "pedido %s sigue en %s", reciente.pedido_id, reciente.estado.value,
    )
    # El mensaje se adapta al medio de pago: con Wompi el cobro se confirma
    # solo por el link (el cliente NO manda ninguna foto — pedírsela confunde,
    # sobre todo a quien no maneja bien la tecnología). Con comprobante manual
    # sí se espera la foto. En ningún caso se le habla de "comprobante" a un
    # cliente que paga por link.
    if _config.pago == "wompi":
        return (
            f"Su pedido {reciente.pedido_id} todavía no me aparece pagado. "
            "Apenas pague por el link que le envié, se confirma solo y "
            "seguimos con el envío. Si necesita el link otra vez, dígame."
        )
    return (
        f"Su pedido {reciente.pedido_id} todavía no me aparece pagado. "
        "Cuando pague, mándeme la foto del comprobante por aquí y seguimos "
        "con el envío."
    )


# Dominios que de verdad puede emitir el sistema (nunca los inventa el modelo):
# el checkout real de Wompi, el acortador de la política de datos, y el link
# de Google Maps que arma enlace_maps() para confirmar la dirección. Cualquier
# otra URL en el texto del modelo es, por definición, inventada — el LLM
# (gratis, sin garantías de fidelidad) puede alucinar un link "de ejemplo"
# (ej. "pay.example.com/PED-000001") cuando el cliente pide el link de pago,
# aunque el link real ya se haya mandado por el canal del documento (avisos/
# notificador), nunca en este texto. Mismo principio que
# _corregir_afirmacion_falsa_de_pago: no se resuelve con más prompt, se
# verifica el resultado.
_DOMINIOS_PERMITIDOS = ("checkout.wompi.co", "bit.ly", "google.com")
_URL_RE = re.compile(r"https?://[^\s)\]]+")


def _host_permitido(url: str) -> bool:
    """True solo si el HOST de la URL es un dominio permitido (o subdominio).

    Antes esto era `any(dominio in url ...)`, un substring sobre la URL
    entera, y por ahí se colaba cualquier link de phishing que mencionara un
    dominio permitido en cualquier parte:
        https://estafa.com/pagar?ref=checkout.wompi.co   -> pasaba
        https://checkout.wompi.co.attacker.net/pay       -> pasaba
        https://bit.ly-falso.com/abc                     -> pasaba
    Justo el guardarraíl que existe para que el bot no le mande al cliente un
    link de pago falso. Ahora se compara el host exacto, con frontera de punto
    para los subdominios legítimos."""
    try:
        host = (urlparse(url).hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    if not host:
        return False
    return any(
        host == dominio or host.endswith("." + dominio)
        for dominio in _DOMINIOS_PERMITIDOS
    )


def _quitar_urls_inventadas(texto: str) -> str:
    """Elimina del texto cualquier URL que no sea de un dominio que el sistema
    de verdad emite. El link real de pago/factura viaja aparte, como
    documento — nunca debería hacer falta que el modelo lo escriba a mano."""
    def _reemplazar(m: re.Match) -> str:
        url = m.group(0)
        if _host_permitido(url):
            return url
        log.warning("URL inventada por el modelo, removida de la respuesta: %s", url)
        return ""
    return _URL_RE.sub(_reemplazar, texto)


# Frases que afirman que un pedido/reserva ya quedó registrado. Detectado en
# producción: cuando los proveedores de IA gratuitos se agotan (rate limit) el
# rotador cae al último recurso — responder SIN function calling (ver
# rotador.py, "modo degradado"). Ahí el modelo no tiene forma real de llamar
# registrar_pedido, pero como el prompt lo entrena a ese patrón, alucina el
# texto de la llamada como si fuera texto normal y le dice al cliente "¡Listo!
# he apartado su pedido" sin que nada se haya guardado. Un registrar_pedido
# real SIEMPRE genera un aviso tipo "documento" (el comprobante en PDF, ver
# pedidos.py) — si el texto suena a pedido confirmado y no hubo ningún
# documento en este turno, es alucinación.
_FRASES_CONFIRMACION_PEDIDO = (
    "he apartado", "quedó apartado", "queda apartado", "pedido registrado",
    "pedido quedó registrado", "ya registré su pedido", "lo registré",
    "listo, pedido", "pedido listo", "le envié el comprobante",
    "le envie el comprobante",
    # Bug real reportado: tras el candado de confirmación de dos pasos (ver
    # herramientas/pedidos.py), un proveedor de IA gratuito/con rate-limit a
    # veces respondía "sí, confirmo. registrando el pedido ahora" al "sí" del
    # cliente SIN volver a llamar a registrar_pedido — el cliente se quedaba
    # esperando el comprobante/link que nunca llegaba, creyendo que ya estaba
    # listo. Mismas frases en presente/futuro cercano, mismo síntoma.
    "vamos a registrar", "voy a registrar", "registrando el pedido",
    "registrando su pedido", "estamos registrando", "procesando el pedido",
    "procesando su pedido",
)


# Frases que afirman haber (re)generado o (re)enviado el código de 2FA. Igual
# alucinación que _FRASES_CONFIRMACION_PEDIDO, mismo síntoma real en
# producción: no existía ninguna herramienta para reenviar el código (solo
# verificar_codigo_2fa), así que el modelo respondía "le acabo de generar
# otro código" sin que nada se disparara — el cliente esperaba un correo que
# nunca salió. Ahora reenviar_codigo_2fa existe (ver herramientas/
# seguridad.py) y SIEMPRE deja su nombre en herramientas_usadas cuando corre
# — de verdad envió o de verdad falló, nunca en silencio.
_FRASES_REENVIO_CODIGO = (
    "otro código", "un código nuevo", "nuevo código", "código nuevo",
    "genere otro código", "genero otro código", "envié el código",
    "envie el código", "envío el código", "envio el código",
)


def _corregir_reenvio_codigo_no_enviado(texto: str, herramientas_usadas: list[str]) -> str:
    """Si el texto suena a que se mandó un código de verificación nuevo pero
    reenviar_codigo_2fa no corrió en este turno, se reemplaza por un mensaje
    honesto en vez de dejar al cliente esperando un correo que nunca sale.

    Las frases exigen la palabra 'código' explícita — 'reenv' solo no basta:
    el bot también dice "¿le reenvío la autorización de Habeas Data?" y "le
    reenvío la factura", que no tienen nada que ver con el 2FA y no deben
    tocarse.

    Tampoco se toca el turno si `verificar_codigo_2fa` SÍ corrió: ahí el bot
    está hablando de VERIFICAR el código que el cliente acaba de mandar, no de
    reenviar uno. Sin esta excepción el guardarraíl secuestraba respuestas
    legítimas — bug real en producción: al cliente se le venció el código
    (OTP_TTL_MINUTOS), `verificar_codigo_2fa` contestó "ese código venció, usa
    reenviar_codigo_2fa", el modelo respondió "¿le genero un código nuevo?" y
    este corrector la reemplazó por "tuve un problema técnico". El cliente
    escribió su código 5 veces seguidas y recibió siempre el mismo error, con
    el pedido pagado y sin despachar."""
    bajo = _sin_tildes(texto)
    if not any(_sin_tildes(frase) in bajo for frase in _FRASES_REENVIO_CODIGO):
        return texto
    if "reenviar_codigo_2fa" in herramientas_usadas:
        return texto
    if "verificar_codigo_2fa" in herramientas_usadas:
        return texto
    log.warning(
        "Respuesta corregida: el modelo afirmó haber reenviado el código 2FA "
        "sin llamar a reenviar_codigo_2fa (posible modo degradado del rotador)."
    )
    return (
        "Disculpe, tuve un problema técnico y no logré generar el código "
        "nuevo. ¿Me confirma que sigue con el pedido para intentarlo de nuevo?"
    )


def _corregir_pedido_no_registrado(texto: str, avisos: list) -> str:
    """Si el texto suena a pedido confirmado pero ningún aviso de este turno
    fue un documento real (el comprobante que solo sale de un
    registrar_pedido que sí corrió), se reemplaza por un mensaje honesto."""
    bajo = _sin_tildes(texto)
    if not any(_sin_tildes(frase) in bajo for frase in _FRASES_CONFIRMACION_PEDIDO):
        return texto
    if any(getattr(a, "tipo", "") == "documento" for a in avisos):
        return texto
    log.warning(
        "Respuesta corregida: el modelo afirmó que un pedido quedó "
        "registrado pero no se generó ningún comprobante en este turno "
        "(posible modo degradado del rotador de IA)."
    )
    return (
        "Disculpe, tuve un problema técnico y no logré registrar el pedido. "
        "¿Me confirma de nuevo qué necesita para intentarlo otra vez?"
    )


# Turnos degradados seguidos por cliente. El rotador marca `degradado=True`
# cuando ningún proveedor de IA respondió (frase de emergencia) o cuando tuvo
# que caer al modo sin function calling. Ese campo se calculaba y NO lo leía
# nadie: en producción, con los proveedores gratuitos agotados, el cliente se
# quedaba recibiendo "Perdón, se me trabó acá un momento" turno tras turno,
# para siempre, sin que ningún humano se enterara. Se cuenta en memoria del
# proceso a propósito: es una alerta operativa, no estado de negocio.
_degradados_seguidos: dict[str, int] = {}
_DEGRADADOS_PARA_ESCALAR = 3

# Capa 2 del Vigilante (VIGILANTE_MODO=auto): tope de remediaciones/hora.
# Vive en memoria del proceso a propósito, mismo criterio que
# _degradados_seguidos — con --max-instances 1 no hace falta persistirlo, y
# un redeploy debe arrancar el circuito cerrado, no arrastrar castigo.
_circuito_vigilante = CircuitoRemediacion()

_MENSAJE_ESCALAMIENTO_IA = (
    "Disculpe, tengo un problema técnico que no logro resolver por acá. "
    "Ya le avisé a un asesor para que lo contacte y le termine el pedido. "
    "Gracias por la paciencia."
)


async def _vigilar_degradacion(identidad: str, cliente: Cliente,
                               resultado: "ResultadoAgente", registro) -> None:
    """Cuenta turnos degradados seguidos y escala a un humano al llegar al tope.

    Si el turno salió bien, el contador se reinicia: solo importan las rachas."""
    if not resultado.degradado:
        _degradados_seguidos.pop(identidad, None)
        return

    seguidos = _degradados_seguidos.get(identidad, 0) + 1
    _degradados_seguidos[identidad] = seguidos
    if seguidos < _DEGRADADOS_PARA_ESCALAR:
        return

    # Se avisa al llegar al tope y luego cada `_DEGRADADOS_PARA_ESCALAR` turnos,
    # para no inundar al vendedor con un mensaje por cada turno de una caída.
    if seguidos % _DEGRADADOS_PARA_ESCALAR:
        return

    log.error(
        "Cliente %s lleva %d turnos seguidos con la IA degradada — escalando",
        identidad, seguidos,
    )
    resultado.texto = _MENSAJE_ESCALAMIENTO_IA
    registro.emitir_de_cliente(
        TipoEvento.ESCALAMIENTO_HUMANO, cliente, actor="sistema",
        metadata={"motivo": "ia_degradada", "turnos_seguidos": seguidos},
    )
    if _config.vendedor_destino and _notificador:
        await _notificador.enviar_todos([
            Mensaje(
                canal=_config.vendedor_canal or cliente.canal,
                destino=_config.vendedor_destino,
                tipo="texto",
                texto=(
                    f"⚠️ La IA lleva {seguidos} turnos caída con el cliente "
                    f"{cliente.nombre or identidad} ({cliente.telefono or 'sin teléfono'}). "
                    "Está esperando respuesta — contáctalo tú."
                ),
            )
        ])


# ---------------------------------------------------------------------------
# /health
# ---------------------------------------------------------------------------


@app.get("/health", tags=["sistema"])
async def health():
    return {"ok": True, "version": "5.0.0"}


@app.post("/admin/reiniciar-conversaciones", tags=["sistema"])
async def reiniciar_conversaciones(x_api_key: str | None = Header(default=None)):
    """Para arrancar una demo desde cero: borra clientes en curso,
    consentimientos, carritos, pedidos, envíos, perfiles y pagos parciales.
    NUNCA toca el catálogo (Stock_Real) ni la base de clientes con
    crédito/KYC (Clientes_Seguridad, Condiciones_Comerciales) — eso es dato
    de negocio, no estado de conversación. También limpia la memoria
    conversacional (RAM) del proceso."""
    _verificar_token(x_api_key)
    backend = obtener_backend()
    borrados = await asyncio.to_thread(backend.reiniciar_conversaciones)
    _memoria._por_identidad.clear()
    return {"ok": True, "filas_borradas": borrados}


@app.post("/admin/reinferir-vehiculo", tags=["sistema"])
async def reinferir_vehiculo(x_api_key: str | None = Header(default=None)):
    """Recalcula modelo/año de TODO el catálogo ya guardado con la lista
    vigente de MODELOS_VEHICULO (api/inventario.py), sin esperar a que Odoo
    reenvíe cada referencia por /stock/sync.

    Hace falta porque el stock_sync normal solo reinfiere lo que Odoo vuelve
    a mandar: si se amplía MODELOS_VEHICULO (p.ej. al agregar marcas que ya
    estaban en el catálogo pero no se reconocían, como pasó con Chevrolet/
    Renault/Nissan...), las referencias que YA estaban guardadas con
    modelo="" se quedan así hasta el próximo webhook de esa referencia
    puntual — que puede tardar. Esto lo corrige de una sola vez. No toca
    stock_real, precio, marca ni categoría — solo modelo/anio_desde/
    anio_hasta, y solo donde la inferencia cambia algo."""
    _verificar_token(x_api_key)
    from .inventario import inferir_vehiculo

    backend = obtener_backend()
    productos = await asyncio.to_thread(backend.listar_productos)
    cambiados = 0
    actualizados = []
    for p in productos:
        modelo, desde, hasta = inferir_vehiculo(p.name)
        nuevo = p.model_copy()
        if modelo:
            nuevo.modelo = modelo
        if desde:
            nuevo.anio_desde = desde
        if hasta:
            nuevo.anio_hasta = hasta
        if (nuevo.modelo, nuevo.anio_desde, nuevo.anio_hasta) != (p.modelo, p.anio_desde, p.anio_hasta):
            cambiados += 1
        actualizados.append(nuevo)
    await asyncio.to_thread(backend.reemplazar_productos, actualizados)
    return {"ok": True, "total": len(actualizados), "actualizados": cambiados}


@app.get("/admin/fichas", tags=["sistema"])
async def admin_fichas(x_api_key: str | None = Header(default=None)):
    """Diagnóstico de solo lectura: qué hay REALMENTE cargado en
    Clientes_Seguridad, tal como lo lee el bot (mismo parseo que usa para
    validar NIT/celular). No modifica nada."""
    _verificar_token(x_api_key)
    backend = obtener_backend()
    fichas = await asyncio.to_thread(backend.listar_fichas)
    return {
        "ok": True,
        "total": len(fichas),
        "fichas": [
            {
                "id_cliente": f.id_cliente, "nombre": f.nombre,
                "celular": f.celular, "nit": f.nit,
                "tipo": f.tipo.value, "estado": f.estado.value,
            }
            for f in fichas
        ],
    }


@app.get("/admin/modelos-candidatos", tags=["sistema"])
async def admin_modelos_candidatos(x_api_key: str | None = Header(default=None)):
    """Diagnóstico de solo lectura: tokens frecuentes en los nombres de
    producto que NO están en MODELOS_VEHICULO (api/inventario.py) — candidatos
    a modelos reales que el inferidor no está reconociendo, y por eso quedan
    con modelo="" y el filtro por vehículo los excluye siempre. No modifica
    nada."""
    _verificar_token(x_api_key)
    from collections import Counter
    from .inventario import MODELOS_VEHICULO, inferir_modelo, _norm

    backend = obtener_backend()
    productos = await asyncio.to_thread(backend.listar_productos)
    conocidos = set(MODELOS_VEHICULO)
    stop = {
        "de", "del", "la", "el", "los", "las", "un", "una", "y", "o", "con",
        "para", "izq", "der", "izquierdo", "derecho", "delantero", "trasero",
        "del.", "tras.", "izq.", "der.", "gas", "kit", "juego", "par",
    }
    ya_inferidos = 0
    tokens_globales = Counter()
    for p in productos:
        if inferir_modelo(p.name):
            ya_inferidos += 1
            continue
        for tok in _norm(p.name).split():
            if len(tok) < 3 or tok in stop or tok in conocidos:
                continue
            if tok.isdigit():
                continue
            tokens_globales[tok] += 1
    return {
        "ok": True,
        "total_productos": len(productos),
        "con_modelo_inferido": ya_inferidos,
        "sin_modelo_inferido": len(productos) - ya_inferidos,
        "tokens_mas_frecuentes_sin_inferir": tokens_globales.most_common(250),
    }


@app.get("/admin/inventario", tags=["sistema"])
async def admin_inventario(q: str = "", x_api_key: str | None = Header(default=None)):
    """Diagnóstico de solo lectura: cuántos productos hay REALMENTE en el
    catálogo (el mismo que usa consultar_stock) y una muestra — o, si se pasa
    `q`, los productos cuyo nombre/referencia contienen ese texto (para
    confirmar si algo puntual está cargado y con qué datos exactos, sin
    pasar por el chat). No modifica nada."""
    _verificar_token(x_api_key)
    backend = obtener_backend()
    productos = await asyncio.to_thread(backend.listar_productos)
    if q:
        from .herramientas.catalogo import normalizar
        objetivo = normalizar(q)
        coincidencias = [
            p for p in productos
            if objetivo in normalizar(p.name) or objetivo in normalizar(p.default_code)
        ]
    else:
        coincidencias = productos[:10]
    return {
        "ok": True,
        "total": len(productos),
        "coincidencias": len(coincidencias) if q else None,
        "muestra": [
            {
                "default_code": p.default_code, "name": p.name,
                "marca": p.marca, "modelo": p.modelo, "categoria": p.categoria,
                "anio_desde": p.anio_desde, "anio_hasta": p.anio_hasta,
                "stock_real": p.stock_real,
            }
            for p in coincidencias[:30]
        ],
    }


@app.get("/admin/pedidos", tags=["sistema"])
async def admin_pedidos(telefono: str = "",
                        x_api_key: str | None = Header(default=None)):
    """Diagnóstico de solo lectura: pedidos y su estado de 2FA. Filtra por
    teléfono si se pasa. No modifica nada.

    NO devuelve el código de 2FA. Lo hacía, en claro, detrás del `API_TOKEN`
    que comparten n8n y el webhook de Odoo: cualquiera con ese token podía
    completar el segundo factor de CUALQUIER pedido y liberar el despacho. Se
    devuelve solo si hay código pendiente, y el teléfono va enmascarado — es
    un endpoint de diagnóstico, no una exportación de la base de clientes."""
    _verificar_token(x_api_key)
    backend = obtener_backend()
    pedidos = await asyncio.to_thread(backend.listar_pedidos, telefono or None)
    pedidos = sorted(pedidos, key=lambda p: p.creado_en, reverse=True)
    return {
        "ok": True,
        "total": len(pedidos),
        "pedidos": [
            {
                "pedido_id": p.pedido_id, "telefono": _enmascarar(p.telefono),
                "estado": p.estado.value, "total": p.total,
                "creado_en": p.creado_en.isoformat() if p.creado_en else None,
                "tiene_codigo_2fa": bool(p.dosfa_codigo),
                "dosfa_verificado": p.dosfa_verificado,
                "dosfa_intentos": p.dosfa_intentos, "despachado": p.despachado,
            }
            for p in pedidos
        ],
    }


# ---------------------------------------------------------------------------
# /chat
# ---------------------------------------------------------------------------


def _avisos_del_turno(contexto: Contexto, resultado: "ResultadoAgente") -> list[Mensaje]:
    """Junta los mensajes extra (PDFs, avisos al vendedor) de las dos formas
    en que una herramienta los puede producir en un turno: mutando
    `contexto.avisos` directamente, o devolviéndolos en la tupla que
    `Agente._ejecutar` acumula en `resultado.adjuntos` (como hace
    registrar_pedido con el comprobante). Función pura, para poder probar
    que ninguno de los dos orígenes se pierde sin tener que levantar el
    agente/LLM completo."""
    return contexto.avisos + resultado.adjuntos


def _texto_final(texto_modelo: str, contexto: Contexto) -> str:
    """Lo que de verdad se le responde al cliente en este turno.

    Si una herramienta fijó `respuesta_obligatoria` (hoy: el resumen de
    confirmación del pedido), ese texto REEMPLAZA lo que escribió el modelo,
    no se le suma. Sumarlo era el bug reportado en vivo: al cliente le llegaba
    el resumen correcto y, pegado, "quedamos a la espera de su confirmación de
    pago" — leía que el pedido ya estaba hecho, se quedaba esperando un link
    que nunca llegó, y el pedido ni siquiera existía todavía (el "sí" aún no
    se había dado). El prompt ya le pedía al modelo no escribir nada encima;
    un modelo pequeño no lo respeta, así que la garantía se toma acá.

    Función pura, para poder probarla sin levantar el agente/LLM completo —
    mismo criterio que `_avisos_del_turno`."""
    return contexto.respuesta_obligatoria or texto_modelo


async def _entregar_avisos(avisos: list[Mensaje], cliente: Cliente, registro) -> bool:
    """Manda los mensajes del turno por el notificador y verifica que n8n los
    haya aceptado. Devuelve True si salieron todos.

    `enviar_todos` siempre devolvió cuántos aceptó n8n y NADIE leía ese número:
    si el webhook estaba caído o mal configurado, el comprobante en PDF y el
    link de pago se perdían en silencio mientras el bot le decía al cliente que
    ya se los había enviado. Un fallo acá deja evento de escalamiento y log de
    error — es una venta que quedó a medias, no un detalle cosmético."""
    if not avisos:
        return True
    if not _notificador:
        log.error(
            "Hay %d mensajes para el cliente (comprobantes, links de pago) y "
            "N8N_NOTIFICAR_URL no está configurada: no van a salir.", len(avisos),
        )
        registro.emitir_de_cliente(
            TipoEvento.ESCALAMIENTO_HUMANO, cliente, actor="sistema",
            metadata={"motivo": "notificador_no_configurado", "mensajes": len(avisos)},
        )
        return False

    entregados = await _notificador.enviar_todos(avisos)
    if entregados == len(avisos):
        return True

    documentos = sum(1 for a in avisos if getattr(a, "tipo", "") == "documento")
    log.error(
        "n8n solo aceptó %d de %d mensajes del cliente %s (%d eran documentos). "
        "Revisa que N8N_NOTIFICAR_URL apunte al flujo '02 — Enviar mensaje', que "
        "es el que entrega PDFs.",
        entregados, len(avisos), cliente.telefono or "sin teléfono", documentos,
    )
    registro.emitir_de_cliente(
        TipoEvento.ESCALAMIENTO_HUMANO, cliente, actor="sistema",
        metadata={
            "motivo": "entrega_fallida_n8n",
            "enviados": entregados,
            "esperados": len(avisos),
            "documentos": documentos,
        },
    )
    return False


# ---------------------------------------------------------------------------
# Cierre de pedido determinista
# ---------------------------------------------------------------------------
#
# El bug: con un resumen de pedido pendiente, cerrar la venta dependía de que
# el modelo volviera a llamar `registrar_pedido`. Cuando el rotador cae a modo
# degradado (proveedores gratuitos agotados) o el modelo simplemente responde
# "listo, registrando su pedido" sin llamar la herramienta, el cliente decía
# que sí y no pasaba nada: ni pedido, ni comprobante, ni link de pago. La
# decisión de cerrar la venta sale de las manos del modelo y se toma acá,
# antes del agente, con el carrito persistido como fuente de verdad.
#
# Lo que NO se vuelve mecánico es la conversación: el bot no le exige al
# cliente la palabra "sí" (ver la pregunta de cierre en herramientas/
# pedidos.py). Se acepta cómo se cierra un pedido de verdad por teléfono
# —"listo", "hágale", "de una", "eso"— y cualquier respuesta que no sea un
# cierre limpio se le pasa al agente, que sí sabe conversar.

# Afirmaciones de cierre que `interpretar_si_no` no cubre (su lista está
# pensada para "¿es usted cliente nuevo?", no para "¿se lo dejo listo?").
_SI_DE_CIERRE = frozenset({
    "hagale", "hagale pues", "hagale entonces", "eso", "eso si", "eso es",
    "cerremos", "cierralo", "cierrelo", "cierra", "registralo", "registrelo",
    "hazlo", "hagalo", "perfecto", "va", "vamos", "vaya pues", "de once",
    "me sirve", "asi esta bien", "asi es", "todo bien", "quedamos asi",
})

# Negativas de cierre: no cancelan el carrito, solo la confirmación pendiente.
_NO_DE_CIERRE = frozenset({
    "todavia no", "aun no", "espere", "esperemos", "ahorita no", "ahora no",
    "mas tarde", "luego", "despues", "no por ahora", "no todavia",
    "dejame pensarlo", "dejeme pensarlo", "lo pienso", "no aun",
})

# Si el mensaje trae cualquiera de estas, no es un cierre limpio: el cliente
# está matizando ("sí, pero ponme 5"). Un "sí" así NO puede disparar el
# registro — el carrito todavía tiene lo viejo, así que registraría lo que el
# cliente acaba de cambiar de opinión sobre. Va al agente.
_MATICES = (
    "pero", "mejor", "cambia", "cambie", "cambio", "cambiar", "modifica",
    "quita", "quitar", "saca", "agrega", "agregar", "anade", "anadir",
    "suma", "aparte", "tambien", "ademas", "en vez", "en lugar", "solo que",
    "aunque", "primero",
)

# El cliente dice que la dirección que tenemos no sirve. No se le pide una
# nueva por chat (la ficha solo la toca personal interno): se deriva a un
# asesor y el cierre en curso se cancela.
_DIRECCION_A_CORREGIR = (
    "direccion esta mal", "direccion mal", "direccion equivocada",
    "direccion incorrecta", "direccion errada", "direccion no es",
    "esa no es mi direccion", "esa direccion no", "no es esa direccion",
    "otra direccion", "direccion es otra", "direccion nueva",
    "nueva direccion", "cambiar la direccion", "cambiar de direccion",
    "cambiar mi direccion", "cambia la direccion", "cambiar direccion",
    "actualizar la direccion", "actualizar mi direccion", "me mude",
    "ya no vivo", "ya no estamos en", "no despachen a",
)


def _pide_corregir_direccion(texto: str) -> bool:
    bajo = _sin_tildes(texto or "")
    return any(frase in bajo for frase in _DIRECCION_A_CORREGIR)


def _confirmacion_natural(texto: str) -> bool | None:
    """¿El cliente cerró el pedido, lo frenó, o dijo otra cosa?

    True = cierra, False = no cierra (pero el carrito se conserva), None = no
    es una respuesta de cierre limpia y la maneja el agente.

    Deliberadamente conservador: ante la duda devuelve None. Un falso None
    cuesta un turno de conversación; un falso True crea un pedido que el
    cliente no pidió."""
    n = _sin_tildes(texto or "").strip()
    n = re.sub(r"[^a-z0-9\s]", " ", n)
    n = re.sub(r"\s+", " ", n).strip()
    if not n:
        return None
    # Un matiz descarta el cierre determinista aunque empiece por "sí".
    if any(re.search(rf"\b{m}\b", n) for m in _MATICES):
        return None
    if n in _NO_DE_CIERRE:
        return False
    if n in _SI_DE_CIERRE:
        return True
    # Más de unas pocas palabras ya no es un "listo" suelto: es una frase con
    # contenido propio que merece que el agente la lea.
    if len(n.split()) > 4:
        return None
    return interpretar_si_no(texto)


@dataclass
class _CierreInterceptado:
    """Resultado de resolver el cierre sin pasar por el modelo."""

    texto: str
    avisos: list[Mensaje] = dataclass_field(default_factory=list)
    # True solo si en este turno se creó el pedido de verdad y salió su
    # comprobante en PDF — lo que permite corregir el mensaje al cliente si la
    # entrega a n8n falla (ver `_entregar_avisos`).
    comprobante: bool = False


def _interceptar_cierre_pedido(
    backend, cliente: Cliente, texto: str, registro,
) -> _CierreInterceptado | None:
    """Resuelve el turno sin el agente cuando hay un resumen pendiente y el
    cliente respondió de forma inequívoca. Devuelve None para que el turno
    siga su curso normal hacia el agente."""
    if not cliente.pedido_por_confirmar_hash or not cliente.telefono:
        return None

    contexto = Contexto(
        config=_config, backend=backend, cliente=cliente, registro=registro
    )

    def _olvidar_pendiente() -> None:
        cliente.pedido_por_confirmar_hash = ""
        cliente.pedido_por_confirmar_resumen = ""
        backend.guardar_cliente(cliente)

    if _pide_corregir_direccion(texto):
        _olvidar_pendiente()
        avisos = _escalar_a_asesor(
            contexto,
            "direccion_a_corregir",
            MENSAJE_DIRECCION_A_CORREGIR,
            f"📍 {cliente.nombre or cliente.telefono} ({cliente.telefono}) dice que "
            "la dirección de su ficha está mal. El pedido quedó SIN registrar: "
            "corrige la ficha y ciérralo tú con él.",
        )
        return _CierreInterceptado(texto=MENSAJE_DIRECCION_A_CORREGIR, avisos=avisos)

    decision = _confirmacion_natural(texto)
    if decision is None:
        # No es un sí/no limpio: el cliente está diciendo otra cosa (cambiar
        # cantidades, preguntar algo). El resumen mostrado deja de valer para
        # que un "sí" posterior no lo reviva, y el agente sigue el turno.
        _olvidar_pendiente()
        return None

    if decision is False:
        _olvidar_pendiente()
        return _CierreInterceptado(
            texto=(
                "Listo, no lo registro por ahora. Le dejo el pedido guardado tal "
                "como está; cuando quiera se lo cierro."
            )
        )

    carrito = backend.leer_carrito(cliente.telefono)
    if carrito.vacio:
        _olvidar_pendiente()
        return None

    contexto.ultima_entrada_afirmativa = True
    resultado = _registrar_pedido(EntradaRegistrarPedido(), contexto)
    if not isinstance(resultado, tuple):
        # Casos que necesitan conversación de verdad (no alcanzó el stock, ya
        # existía un pedido igual): el texto que devuelve la herramienta está
        # escrito para el modelo, no para el cliente. Se deja correr al agente
        # con la herramienta a la mano.
        return None

    _, salientes = resultado
    salientes = list(salientes) + contexto.avisos
    hubo_comprobante = any(getattr(m, "tipo", "") == "documento" for m in salientes)
    if hubo_comprobante:
        texto_cliente = (
            "¡Listo! Ya le quedó registrado el pedido y le acabo de enviar el "
            "comprobante con los datos de pago."
        )
    else:
        # El pedido no se creó: o el carrito cambió y `registrar_pedido` volvió
        # a mandar el resumen, o se escaló por falta de dirección. En los dos
        # casos el mensaje correcto para el cliente ya viene en los salientes.
        propios = [
            m.texto for m in salientes
            if m.tipo == "texto" and m.destino == contexto.destino and m.texto
        ]
        texto_cliente = "\n".join(propios) or "Déjeme revisar eso y le confirmo."
    return _CierreInterceptado(
        texto=texto_cliente, avisos=salientes, comprobante=hubo_comprobante
    )


def _abrir_conversacion_si_hace_falta(cliente: Cliente, config: Config) -> bool:
    """Asigna un `conversacion_id` nuevo si esta es una gestión distinta.

    Se compara contra `ultimo_contacto`, que en este punto todavía tiene la
    marca del turno ANTERIOR (se actualiza más abajo). Devuelve True si abrió
    una conversación nueva.
    """
    if cliente.conversacion_id and cliente.ultimo_contacto:
        silencio_min = (ahora() - cliente.ultimo_contacto).total_seconds() / 60
        if silencio_min <= config.conversacion_ventana_minutos:
            return False
    cliente.conversacion_id = uuid4().hex
    return True


@app.post("/chat", response_model=SalidaChat, tags=["chat"])
async def chat(
    body: EntradaChat,
    x_api_key: str | None = Header(default=None),
):
    _verificar_token(x_api_key)
    t0 = time.monotonic()
    registro = obtener_registro_eventos()

    backend = obtener_backend()

    # Reconstruir (o crear) el cliente a partir del backend
    telefono = (body.telefono or "").strip()
    cliente = backend.obtener_cliente_por_telefono(telefono) if telefono else None
    if not cliente and body.chat_id:
        cliente = backend.obtener_cliente_por_chat(body.canal, body.chat_id)
    if not cliente:
        cliente = Cliente(
            telefono=telefono,
            canal=body.canal,
            chat_id=body.chat_id or telefono,
        )

    # Actualizar canal y chat_id si cambiaron
    cliente.canal = body.canal
    if body.chat_id:
        cliente.chat_id = body.chat_id
    if telefono:
        cliente.telefono = telefono

    # Habeas Data (Ley 1581): mientras el cliente no haya autorizado, no se
    # guarda ni su teléfono ni lo que escribió. El gate de negocio ya frenaba
    # la venta, pero estos dos eventos corren ANTES y el dato quedaba en el
    # registro —y salía por /analitica/conversaciones con transcripción
    # completa— incluso para quien RECHAZABA explícitamente. Se sigue contando
    # la conversación (así el embudo no pierde a los que se caen en el
    # consentimiento), solo que sin datos personales.
    consentido = cliente.consentimiento_aceptado

    nueva_conversacion = _abrir_conversacion_si_hace_falta(cliente, _config)
    if nueva_conversacion:
        registro.emitir_de_cliente(
            TipoEvento.CONVERSACION_INICIADA, cliente, actor="cliente",
            **({} if consentido else {"telefono": ""}),
        )
    registro.emitir_de_cliente(
        TipoEvento.MENSAJE_RECIBIDO, cliente, actor="cliente",
        metadata=(
            {"texto": recortar(body.texto), "tiene_imagen": bool(body.imagen_b64)}
            if consentido
            else {"sin_consentimiento": True, "tiene_imagen": bool(body.imagen_b64)}
        ),
        **({} if consentido else {"telefono": ""}),
    )

    # Cada gate puede bloquear el turno (el agente de ventas no corre). Si
    # bloquea, hay que GUARDAR el cliente antes de responder: cada turno es
    # una llamada HTTP nueva, así que si la etapa no queda persistida, el
    # siguiente turno la pierde y el bot repite la misma pregunta en bucle.
    def _bloqueado(gate) -> SalidaChat | None:
        nonlocal cliente
        cliente = gate.cliente or cliente
        if not gate.bloquear:
            return None
        backend.guardar_cliente(cliente)
        ms = int((time.monotonic() - t0) * 1000)
        return SalidaChat(
            respuesta=para_canal(gate.texto, cliente.canal),
            pedir_telefono=False, ms=ms,
        )

    # Habeas Data: sin autorización el agente de ventas no corre. Los gates son
    # funciones puras deterministas (flujo.py) que no conocen el registro de
    # eventos; acá se observa el ANTES/DESPUÉS de cada uno para saber qué pasó,
    # en vez de cambiarles la firma a funciones ya probadas.
    consentimiento_antes = cliente.consentimiento_aceptado
    oferta_reenvio_antes = cliente.oferta_reenvio_habeas
    salida = _bloqueado(gate_consentimiento(backend, cliente, body.texto or "", _config))
    if not consentimiento_antes and cliente.consentimiento_aceptado:
        registro.emitir_de_cliente(TipoEvento.CONSENTIMIENTO_ACEPTADO, cliente, actor="cliente")
    elif (
        not oferta_reenvio_antes and cliente.oferta_reenvio_habeas
        and not cliente.consentimiento_aceptado
    ):
        registro.emitir_de_cliente(TipoEvento.CONSENTIMIENTO_RECHAZADO, cliente, actor="cliente")
    if salida:
        return salida

    cliente = identificar(backend, cliente)
    id_cliente_antes = cliente.id_cliente

    # Fase 2: pedir identificación (cédula/NIT) — el tipo crédito/contado se
    # resuelve internamente contra la ficha, nunca se pregunta ni se anuncia.
    salida = _bloqueado(gate_identificacion(backend, cliente, body.texto or "", _config))
    if salida:
        return salida

    # Validación del número de identificación (solo si está esperándolo)
    salida = _bloqueado(gate_nit(backend, cliente, body.texto or "", _config))
    if salida:
        return salida

    # Fase 2b: si el número no estaba en la base, crear el perfil.
    salida = _bloqueado(gate_registro(backend, cliente, body.texto or ""))
    if not id_cliente_antes and cliente.id_cliente:
        registro.emitir_de_cliente(TipoEvento.CLIENTE_IDENTIFICADO, cliente, actor="sistema")
    if salida:
        return salida

    # Fase 3: pregunta de seguridad (KYC), una vez por conversación.
    kyc_verificado_antes = cliente.kyc_verificado
    kyc_intentos_antes = cliente.kyc_intentos
    salida = _bloqueado(gate_kyc(backend, cliente, body.texto or ""))
    if not kyc_verificado_antes and cliente.kyc_verificado and salida is not None:
        # bloquear=True es el candado real (confirmación mostrada al cliente);
        # el camino de "se agotaron los intentos" libera el turno con
        # bloquear=False y no cuenta como un KYC superado de verdad.
        registro.emitir_de_cliente(TipoEvento.KYC_SUPERADO, cliente, actor="cliente")
    elif cliente.kyc_intentos > kyc_intentos_antes:
        registro.emitir_de_cliente(TipoEvento.KYC_FALLIDO, cliente, actor="cliente")
    if salida:
        return salida

    cliente.ultimo_contacto = ahora()
    backend.guardar_cliente(cliente)

    identidad = cliente.identidad if cliente.identificado else (body.chat_id or body.canal)

    # Cierre de pedido determinista: si hay un resumen esperando respuesta y el
    # cliente contestó de forma inequívoca, el pedido se registra (o se frena)
    # ACÁ, sin depender de que el modelo llame la herramienta. Va después de
    # todos los gates —un cliente sin consentimiento o sin KYC no puede cerrar
    # nada— y antes del agente. Ver `_interceptar_cierre_pedido`.
    cierre = _interceptar_cierre_pedido(backend, cliente, body.texto or "", registro)
    if cierre is not None:
        backend.guardar_cliente(cliente)
        # Los mensajes reales (comprobante en PDF, link de pago, aviso al
        # vendedor) salen por el notificador, igual que en el camino normal —
        # y si n8n no los acepta se escala, en vez de dejar al cliente creyendo
        # que le llegó un comprobante que nunca salió.
        entregado = await _entregar_avisos(cierre.avisos, cliente, registro)
        if not entregado and cierre.comprobante:
            # El pedido SÍ quedó registrado, pero el comprobante no salió. No
            # se le puede decir al cliente que ya lo tiene.
            cierre.texto = (
                "Ya le quedó registrado el pedido, pero tuve un problema "
                "enviándole el comprobante. Un asesor se lo hace llegar en un "
                "momento con los datos de pago."
            )
        # El agente no corrió este turno, así que su memoria no se entera de
        # nada. Sin esto, el turno siguiente el modelo no sabe que el pedido ya
        # quedó registrado y vuelve a ofrecer el resumen.
        _memoria.agregar(identidad, "user", body.texto or "")
        _memoria.agregar(identidad, "assistant", cierre.texto)
        registro.emitir_de_cliente(
            TipoEvento.RESPUESTA_ENVIADA, cliente, actor="sistema",
            metadata={"texto": recortar(cierre.texto), "cierre_determinista": True},
        )
        tocar_perfil(backend, cliente)
        return SalidaChat(
            respuesta=para_canal(cierre.texto, cliente.canal),
            pedir_telefono=False,
            ms=int((time.monotonic() - t0) * 1000),
        )

    # Cargar el carrito y el perfil (Fase 4: memoria dinámica) para el sistema
    carrito = backend.leer_carrito(telefono) if telefono else Carrito(telefono="")
    perfil = obtener_perfil(backend, cliente.id_cliente) if cliente.id_cliente else None

    sistema = construir_sistema(_config, cliente, carrito, perfil=perfil)
    contexto = Contexto(config=_config, backend=backend, cliente=cliente, registro=registro)
    # El texto CRUDO del cliente, no lo que el LLM decida interpretar — es lo
    # que registrar_pedido usa para exigir un "sí" determinista antes de
    # convertir el resumen mostrado en un pedido real (ver herramientas/pedidos.py).
    contexto.ultima_entrada_afirmativa = interpretar_si_no(body.texto or "") is True

    resultado = await _agente.responder(
        identidad=identidad,
        # Typos de repuesto conocidos (ver corregir_typos_repuesto): el
        # registro de eventos de arriba ya guardó el texto CRUDO para
        # auditoría — esto solo corrige la copia que ve el modelo, para que
        # no busque "cuerpo" cuando el cliente escribió "una correo".
        texto_usuario=corregir_typos_repuesto(body.texto) or "(imagen)",
        sistema=sistema,
        contexto=contexto,
    )
    # Avisos de herramientas (PDFs, notificaciones al vendedor) que salieron
    # de la ejecución de este turno — ver _avisos_del_turno: antes solo se
    # enviaba contexto.avisos, así que el comprobante en PDF de cada pedido
    # (con el precio y el detalle) nunca le llegaba de verdad al cliente.
    # Se calcula ANTES de corregir el texto: _corregir_pedido_no_registrado
    # necesita saber si de verdad salió un documento en este turno.
    avisos = _avisos_del_turno(contexto, resultado)

    await _vigilar_degradacion(identidad, cliente, resultado, registro)

    resultado.texto = _corregir_afirmacion_falsa_de_pago(resultado.texto, backend, telefono)
    resultado.texto = _quitar_urls_inventadas(resultado.texto)
    resultado.texto = _corregir_pedido_no_registrado(resultado.texto, avisos)
    resultado.texto = _corregir_reenvio_codigo_no_enviado(
        resultado.texto, resultado.herramientas_usadas
    )
    resultado.texto = _texto_final(resultado.texto, contexto)
    # El historial tiene que quedar con lo que el cliente VIO, no con lo que el
    # modelo escribió antes de las correcciones de arriba (ver
    # MemoriaConversaciones.reemplazar_ultima_respuesta).
    if _memoria:
        _memoria.reemplazar_ultima_respuesta(identidad, resultado.texto)
    registro.emitir_de_cliente(
        TipoEvento.RESPUESTA_ENVIADA, cliente, actor="ia",
        metadata={
            "texto": recortar(resultado.texto),
            "herramientas_usadas": resultado.herramientas_usadas,
        },
    )

    tocar_perfil(backend, cliente)

    await _entregar_avisos(avisos, cliente, registro)

    # Si vino una foto y hay pedido pendiente, procesarla como comprobante.
    # PERO: con PAGO=wompi la verdad del pago es el webhook firmado del banco,
    # no una foto. Auto-validar una foto acá sería un bypass total del cobro
    # (cualquier imagen aprobaría el pedido). Con wompi, la foto se ignora
    # para efectos de pago.
    if (
        body.imagen_b64
        and _config.pago != "wompi"
        and not resultado.pedir_telefono
        and telefono
    ):
        pedido = pedido_pendiente_de_pago(backend, telefono)
        if pedido:
            _, mensajes_pago = await procesar_pago(
                _config, backend, pedido,
                referencia="foto-comprobante",
                aprobado=_config.pago_autovalidar,
            )
            if _notificador:
                await _notificador.enviar_todos(mensajes_pago)

    ms = int((time.monotonic() - t0) * 1000)
    return SalidaChat(
        # Escapado para el canal (ver canales/formato_chat.py): con
        # parse_mode HTML en Telegram, un "&" o un "<" sin escapar hace que
        # Telegram rechace el mensaje entero.
        respuesta=para_canal(resultado.texto, cliente.canal),
        pedir_telefono=resultado.pedir_telefono,
        ms=ms,
    )


# ---------------------------------------------------------------------------
# /pagos/comprobante
# ---------------------------------------------------------------------------


@app.post("/pagos/comprobante", tags=["pagos"])
async def comprobante_pago(
    body: EntradaComprobante,
    x_api_key: str | None = Header(default=None),
):
    """n8n baja la foto del pago y la manda acá como base64.

    Con PAGO=wompi la única verdad del pago es el webhook firmado del banco
    (/pagos/webhook) — nunca una foto. Sin este freno, cualquiera con el
    x-api-key general podría aprobar un pedido llamando este endpoint sin
    que Wompi haya cobrado nada (mismo bypass que ya se evita en /chat, ver
    comentario ahí mismo)."""
    _verificar_token(x_api_key)

    backend = obtener_backend()
    pedido = pedido_pendiente_de_pago(backend, body.telefono, body.pedido_id)
    if not pedido:
        return {"ok": False, "detalle": "No hay pedido pendiente de pago para ese número"}

    if _config.pago == "wompi":
        return {
            "ok": False,
            "detalle": "En modo wompi el pago solo se confirma por el webhook firmado.",
        }

    pedido_act, mensajes = await procesar_pago(
        _config, backend, pedido,
        referencia=body.referencia or "foto-comprobante",
        aprobado=_config.pago_autovalidar,
    )

    if _notificador:
        await _notificador.enviar_todos(mensajes)

    return {
        "ok": True,
        "pedido_id": pedido_act.pedido_id,
        "estado": pedido_act.estado.value,
        "mensajes_enviados": len(mensajes),
    }


# ---------------------------------------------------------------------------
# /pagos/webhook — confirmación de pago de Wompi
# ---------------------------------------------------------------------------


@app.post("/pagos/webhook", tags=["pagos"])
async def pagos_webhook(request: Request):
    """Wompi llama acá cuando una transacción cambia de estado.

    No lleva x-api-key: la autenticidad se prueba con el checksum firmado
    (ver `pagos/wompi.validar_evento`), no con nuestro token. Responde 200
    siempre que el evento se procesó (aunque el pago no haya sido aprobado),
    para que Wompi no lo siga reintentando.
    """
    # Wompi reintenta los 5xx indefinidamente, así que un cuerpo ilegible tiene
    # que responder 400 (definitivo) y no reventar contra el handler global:
    # el endpoint no lleva token, cualquiera puede mandarle basura.
    try:
        cuerpo = await request.json()
    except Exception:
        log.warning("Webhook de Wompi con cuerpo que no es JSON, se descarta")
        return JSONResponse({"ok": False, "detalle": "cuerpo inválido"}, status_code=400)
    if not isinstance(cuerpo, dict):
        return JSONResponse({"ok": False, "detalle": "cuerpo inválido"}, status_code=400)

    evento = validar_evento(_config, cuerpo)
    registro = obtener_registro_eventos()

    if not evento.valido:
        log.warning("Webhook de Wompi con checksum inválido, se descarta")
        return JSONResponse({"ok": False, "detalle": "checksum inválido"}, status_code=400)

    if not evento.aprobado:
        log.info("Evento Wompi %s no aprobado (estado no final o rechazado)", evento.transaccion_id)
        registro.emitir(
            TipoEvento.PAGO_RECHAZADO, actor="sistema",
            metadata={"referencia": evento.referencia, "transaccion_id": evento.transaccion_id},
        )
        return {"ok": True, "procesado": False}

    backend = obtener_backend()
    # La referencia que volvió del checkout trae un sufijo aleatorio (ver
    # pagos.wompi.referencia_unica) para que nunca choque con una ya usada —
    # el pedido real se busca por el pedido_id que esa referencia envuelve.
    pedido_id = pedido_id_desde_referencia(evento.referencia)
    pedido = backend.obtener_pedido(pedido_id)
    if not pedido:
        log.warning("Webhook Wompi aprobado pero no existe el pedido %s", pedido_id)
        return {"ok": True, "procesado": False, "detalle": "pedido no encontrado"}

    if pedido.estado in (EstadoPedido.PAGADO, EstadoPedido.FACTURADO):
        # Reintento de Wompi sobre un pago que ya procesamos: no duplicar factura/despacho.
        return {"ok": True, "procesado": False, "detalle": "ya estaba pagado"}

    if pedido.estado == EstadoPedido.EXPIRADO:
        # La reserva venció antes de completar el pago; este abono no se
        # aplica solo — queda para que un humano lo revise manualmente.
        log.warning("Pago de Wompi llegó para el pedido %s ya EXPIRADO", pedido.pedido_id)
        return {"ok": True, "procesado": False, "detalle": "pedido expirado, revisar manualmente"}

    # Fase 7: acumular. El monto de ESTE evento se suma a lo ya confirmado
    # para este pedido; solo se libera (factura + despacho) cuando la suma
    # alcanza el total. evento_id garantiza que un reintento del webhook no
    # sume el mismo abono dos veces.
    monto_evento = evento.monto_centavos / 100
    registro_pago = PagoParcial(
        pedido_id=pedido.pedido_id,
        referencia=evento.referencia,
        monto=monto_evento,
        fuente="wompi",
        evento_id=evento.transaccion_id,
    )
    backend.guardar_pago_parcial(registro_pago)

    total_confirmado = sum(p.monto for p in backend.listar_pagos_parciales(pedido.pedido_id))
    pedido.total_pagado_confirmado = total_confirmado
    backend.guardar_pedido(pedido)
    registro.emitir(
        TipoEvento.PAGO_PARCIAL, actor="sistema",
        telefono=pedido.telefono, canal=pedido.canal, pedido_id=pedido.pedido_id,
        metadata={"monto": monto_evento, "total_confirmado": total_confirmado, "total": pedido.total},
    )

    if pedido.saldo_pendiente > 0.01:
        mensajes = [
            Mensaje(
                canal=pedido.canal, destino=pedido.destino, tipo="texto",
                texto=(
                    f"Recibí un abono de {_config.moneda}{monto_evento:,.0f} para el pedido "
                    f"{pedido.pedido_id}. Le falta {_config.moneda}{pedido.saldo_pendiente:,.0f} "
                    "para completar el pago."
                ),
            )
        ]
        if _notificador:
            await _notificador.enviar_todos(mensajes)
        return {
            "ok": True, "procesado": True, "pedido_id": pedido.pedido_id,
            "completo": False, "saldo_pendiente": pedido.saldo_pendiente,
        }

    # Sobrepago: el cliente pagó MÁS que el total. Se procesa el pedido igual
    # (ya está cubierto), pero el excedente NO se ignora en silencio: se avisa
    # al cliente y se marca para que Cartera lo reintegre o lo deje a favor.
    excedente = redondear(total_confirmado - pedido.total)
    if excedente > 0.01:
        registro.emitir(
            TipoEvento.SOBREPAGO_DETECTADO, actor="sistema",
            telefono=pedido.telefono, canal=pedido.canal, pedido_id=pedido.pedido_id,
            metadata={"total_confirmado": total_confirmado, "total": pedido.total, "excedente": excedente},
        )
        avisos = [
            Mensaje(
                canal=pedido.canal, destino=pedido.destino, tipo="texto",
                texto=(
                    f"Recibí {_config.moneda}{total_confirmado:,.0f} por el pedido "
                    f"{pedido.pedido_id}, que suma {_config.moneda}{excedente:,.0f} de más. "
                    f"Nuestra área de Cartera ({_config.cartera_telefono}) lo contacta "
                    "para reintegrarle el excedente o dejarlo a favor."
                ),
            )
        ]
        if _config.vendedor_destino:
            avisos.append(
                Mensaje(
                    canal=_config.vendedor_canal or pedido.canal,
                    destino=_config.vendedor_destino, tipo="texto",
                    texto=(
                        f"⚠️ SOBREPAGO en pedido {pedido.pedido_id}: pagó "
                        f"{_config.moneda}{total_confirmado:,.0f} sobre un total de "
                        f"{_config.moneda}{pedido.total:,.0f} "
                        f"(+{_config.moneda}{excedente:,.0f}). Conciliar con Cartera."
                    ),
                )
            )
        if _notificador:
            await _notificador.enviar_todos(avisos)

    _, mensajes = await procesar_pago(
        _config, backend, pedido,
        referencia=evento.transaccion_id,
        aprobado=True,
        registro=registro,
    )
    if _notificador:
        await _notificador.enviar_todos(mensajes)

    return {"ok": True, "procesado": True, "pedido_id": pedido.pedido_id, "completo": True}


# ---------------------------------------------------------------------------
# Panel del vendedor: ver pagos por aprobar y aprobarlos con un clic
# ---------------------------------------------------------------------------

# Estados que el vendedor todavía puede aprobar desde el panel.
_ESTADOS_APROBABLES = (EstadoPedido.PENDIENTE_PAGO, EstadoPedido.PAGO_EN_REVISION)


@app.get("/panel", response_class=HTMLResponse, tags=["pagos"])
async def panel():
    """HTML del panel del vendedor. Lo sirve la propia API (mismo origen), así
    no hay hosting aparte ni CORS. Los datos van por endpoints con token."""
    return HTMLResponse(PANEL_HTML)


@app.get("/admin/config", response_class=HTMLResponse, tags=["sistema"])
async def panel_config():
    """HTML de la página de configuración de Odoo/Wompi. Ver panel_config.py
    para por qué usa un token propio en vez del API_TOKEN compartido."""
    return HTMLResponse(PANEL_CONFIG_HTML)


@app.get("/admin/config/actual", tags=["sistema"])
async def config_actual(x_api_key: str | None = Header(default=None)):
    """Valores actuales para precargar el formulario. Los secretos van
    enmascarados (solo los últimos 4 caracteres) — nunca se devuelven en
    texto plano una vez guardados."""
    _verificar_token_config(x_api_key)
    return {
        "backend": _config.backend,
        "odoo_url": _config.odoo_url,
        "odoo_db": _config.odoo_db,
        "odoo_usuario": _config.odoo_usuario,
        "odoo_password_enmascarada": _enmascarar(_config.odoo_password),
        "pago": _config.pago,
        "wompi_public_key": _config.wompi_public_key,
        "wompi_integrity_secret_enmascarada": _enmascarar(_config.wompi_integrity_secret),
        "wompi_events_secret_enmascarada": _enmascarar(_config.wompi_events_secret),
    }


def _url_externa_segura(url: str) -> str:
    """Valida que `url` apunte a un host público antes de que el servidor la
    visite. Devuelve "" si está bien, o el motivo del rechazo.

    `probar-odoo` hace una llamada XML-RPC a la URL que le pasen y devuelve el
    error al llamante: es un SSRF con oráculo. Desde Cloud Run eso alcanza el
    servidor de metadatos (169.254.169.254, credenciales de la cuenta de
    servicio) y cualquier cosa en la red interna."""
    partes = urlparse(url)
    if partes.scheme not in ("http", "https"):
        return "La URL debe empezar por http:// o https://"
    host = (partes.hostname or "").strip()
    if not host:
        return "La URL no tiene host"
    try:
        infos = socket.getaddrinfo(host, partes.port or (443 if partes.scheme == "https" else 80))
    except socket.gaierror:
        return f"No se pudo resolver el host {host!r}"
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        # link-local incluye 169.254.169.254, el servidor de metadatos.
        if (ip.is_private or ip.is_loopback or ip.is_link_local
                or ip.is_reserved or ip.is_multicast or ip.is_unspecified):
            return f"La URL apunta a una dirección interna ({ip}); no se permite"
    return ""


@app.post("/admin/config/probar-odoo", tags=["sistema"])
async def probar_odoo(body: EntradaProbarOdoo, x_api_key: str | None = Header(default=None)):
    """Prueba las credenciales de Odoo ANTES de guardarlas — si el plan del
    cliente no tiene XML-RPC habilitado (pasa con Odoo Online gratuito), lo
    dice acá en vez de romper producción en silencio al cambiar el backend."""
    _verificar_token_config(x_api_key)
    if not all([body.odoo_url, body.odoo_db, body.odoo_usuario, body.odoo_password]):
        return {"ok": False, "detalle": "Faltan datos: URL, base de datos, usuario y contraseña."}

    motivo = _url_externa_segura(body.odoo_url)
    if motivo:
        return {"ok": False, "detalle": motivo}

    def _probar() -> dict:
        import socket
        import xmlrpc.client

        anterior = socket.getdefaulttimeout()
        socket.setdefaulttimeout(10)
        try:
            common = xmlrpc.client.ServerProxy(f"{body.odoo_url.rstrip('/')}/xmlrpc/2/common")
            version = common.version()
            uid = common.authenticate(body.odoo_db, body.odoo_usuario, body.odoo_password, {})
            if not uid:
                return {"ok": False, "detalle": "Odoo rechazó usuario/contraseña/base de datos."}
            return {
                "ok": True,
                "detalle": f"Conectado — Odoo {version.get('server_version', '?')}.",
            }
        except Exception:
            # El detalle va al log, no a la respuesta: devolverlo convertía
            # este endpoint en un oráculo para sondear la red interna.
            log.warning("probar-odoo falló contra %s", body.odoo_url, exc_info=True)
            return {"ok": False, "detalle": "No se pudo conectar con ese Odoo."}
        finally:
            socket.setdefaulttimeout(anterior)

    return await asyncio.to_thread(_probar)


@app.post("/admin/config/guardar", tags=["sistema"])
async def guardar_config(body: EntradaGuardarConfig, x_api_key: str | None = Header(default=None)):
    """Guarda en Secret Manager y aplica los cambios al proceso en caliente
    — sin esto, un cambio de credenciales necesitaría redeploy (ver
    docstring de panel_config.py)."""
    global _config
    _verificar_token_config(x_api_key)

    valores = {k: v for k, v in body.model_dump().items() if v}
    if not valores:
        return {"ok": False, "detalle": "No hay nada que guardar."}

    try:
        await asyncio.to_thread(guardar_config_mutable, valores)
    except Exception as e:
        return {"ok": False, "detalle": f"No se pudo guardar en Secret Manager: {e}"}

    _config = obtener_config(recargar=True)
    try:
        obtener_backend(recargar=True)
    except Exception as e:
        return {
            "ok": False,
            "detalle": f"Se guardó, pero el backend no pudo reconstruirse: {e}",
        }
    return {"ok": True}


@app.get("/pagos/pendientes", tags=["pagos"])
async def pagos_pendientes(x_api_key: str | None = Header(default=None)):
    """Pedidos esperando aprobación de pago, el más reciente primero."""
    _verificar_token(x_api_key)
    backend = obtener_backend()
    moneda = _config.moneda

    pedidos = [
        p for p in backend.listar_pedidos() if p.estado in _ESTADOS_APROBABLES
    ]
    pedidos.sort(key=lambda p: p.creado_en, reverse=True)

    return {
        "pedidos": [
            {
                "pedido_id": p.pedido_id,
                "cliente": p.cliente,
                "telefono": p.telefono,
                "estado": p.estado.value,
                "detalle": "\n".join(f"{l.qty} x {l.name}" for l in p.lineas),
                "total": f"{p.total:,.0f}",
                "moneda": moneda,
            }
            for p in pedidos
        ]
    }


@app.post("/pagos/aprobar", tags=["pagos"])
async def aprobar_pago(
    body: EntradaAprobarPago,
    x_api_key: str | None = Header(default=None),
):
    """El vendedor aprueba el pago: la API factura, despacha y le manda la
    factura al cliente. Reusa el mismo camino que la autovalidación de demo.

    Con PAGO=wompi está cerrado salvo que se habilite PERMITIR_APROBACION_MANUAL:
    igual que /pagos/comprobante, la única verdad del pago es el webhook firmado
    del banco. Sin este freno, cualquiera con el x-api-key general —el mismo que
    usan n8n y el webhook de Odoo— facturaba y despachaba un pedido sin que se
    hubiera cobrado nada. Verificado: un pedido de $500.000 pasaba a FACTURADO
    con una sola llamada."""
    _verificar_token(x_api_key)

    if _config.pago == "wompi" and not _config.permitir_aprobacion_manual:
        return {
            "ok": False,
            "detalle": (
                "En modo wompi el pago solo se confirma por el webhook firmado. "
                "Para aprobar a mano, habilita PERMITIR_APROBACION_MANUAL."
            ),
        }

    backend = obtener_backend()
    pedido = backend.obtener_pedido(body.pedido_id)
    if not pedido:
        return {"ok": False, "detalle": "No existe ese pedido"}
    if pedido.estado not in _ESTADOS_APROBABLES:
        return {
            "ok": False,
            "detalle": f"El pedido ya está en {pedido.estado.value}, no se puede aprobar.",
        }

    if _config.pago == "wompi":
        log.warning(
            "Aprobación MANUAL de %s en modo wompi (PERMITIR_APROBACION_MANUAL) "
            "— se factura sin webhook del banco", pedido.pedido_id,
        )
        obtener_registro_eventos().emitir(
            TipoEvento.PAGO_APROBADO_MANUAL, actor="vendedor",
            telefono=pedido.telefono, canal=pedido.canal, pedido_id=pedido.pedido_id,
            metadata={"total": pedido.total},
        )

    pedido_act, mensajes = await procesar_pago(
        _config, backend, pedido,
        referencia=pedido.pago_referencia or "aprobado-panel",
        aprobado=True,
    )

    if _notificador:
        await _notificador.enviar_todos(mensajes)

    return {
        "ok": True,
        "pedido_id": pedido_act.pedido_id,
        "estado": pedido_act.estado.value,
        "factura": pedido_act.factura_numero,
    }


# ---------------------------------------------------------------------------
# /logistica/tick
# ---------------------------------------------------------------------------


@app.post("/logistica/tick", tags=["logística"])
async def logistica_tick(
    _body: dict | None = None,
    x_api_key: str | None = Header(default=None),
):
    """Cloud Scheduler (o n8n) lo llama cada minuto.

    Avanza todos los envíos vivos y empuja los avisos a n8n.
    Es idempotente: si pierde un tick, el siguiente se pone al día.
    """
    _verificar_token(x_api_key)

    backend = obtener_backend()
    mensajes = tick_logistica(_config, backend)

    if _notificador and mensajes:
        enviados = await _notificador.enviar_todos(mensajes)
        log.info("tick logística: %d avisos, %d enviados", len(mensajes), enviados)

    return {"ok": True, "avisos": len(mensajes)}


# ---------------------------------------------------------------------------
# /reservas/tick — libera pedidos cuya reserva venció sin pago (Fase 7)
# ---------------------------------------------------------------------------


@app.post("/reservas/tick", tags=["logística"])
async def reservas_tick(
    _body: dict | None = None,
    x_api_key: str | None = Header(default=None),
):
    """Cloud Scheduler lo llama cada pocos minutos. Idempotente: un pedido ya
    EXPIRADO no se vuelve a tocar."""
    _verificar_token(x_api_key)

    backend = obtener_backend()
    mensajes = tick_reservas(_config, backend)

    if _notificador and mensajes:
        enviados = await _notificador.enviar_todos(mensajes)
        log.info("tick reservas: %d avisos, %d enviados", len(mensajes), enviados)

    return {"ok": True, "avisos": len(mensajes)}


# ---------------------------------------------------------------------------
# /vigilante — Fase 1: solo detección. VIGILANTE_MODO=apagado por defecto,
# nunca "auto". Ver api/vigilante/ y docs/adr/ cuando se registre la ADR.
# ---------------------------------------------------------------------------


@app.post("/vigilante/tick", tags=["sistema"])
async def vigilante_tick(
    _body: dict | None = None,
    x_api_key: str | None = Header(default=None),
):
    """Cloud Scheduler lo llama cada minuto, igual que /logistica/tick y
    /reservas/tick. En VIGILANTE_MODO=apagado (default) no lee ni escribe
    nada. En "observa" detecta incidentes y los guarda, sin actuar. En
    "auto" además alerta al vendedor de inmediato en la primera detección de
    cada incidente de severidad alta (Capa 2 — ver vigilante/remediacion.py),
    acotado por un circuit breaker."""
    _verificar_token(x_api_key)

    almacen_eventos = obtener_registro_eventos().almacen
    bitacora = obtener_bitacora()
    estado_salud = _agente.rotador.estado_salud()

    incidentes = await ejecutar_tick(
        _config.vigilante_modo, almacen_eventos, bitacora, estado_salud,
        config=_config, notificador=_notificador, circuito=_circuito_vigilante,
    )
    return {"ok": True, "modo": _config.vigilante_modo, "incidentes": len(incidentes)}


@app.get("/vigilante/incidentes", tags=["sistema"])
async def vigilante_incidentes(x_api_key: str | None = Header(default=None)):
    _verificar_token_analitica(x_api_key)
    return [i.model_dump(mode="json") for i in obtener_bitacora().listar_abiertos()]


@app.post("/vigilante/incidentes/{incidente_id}/resolver", tags=["sistema"])
async def vigilante_resolver_incidente(
    incidente_id: str, x_api_key: str | None = Header(default=None),
):
    _verificar_token_analitica(x_api_key)
    resuelto = obtener_bitacora().resolver(incidente_id)
    if not resuelto:
        raise HTTPException(status_code=404, detail="Incidente no encontrado")
    return resuelto.model_dump(mode="json")


# ---------------------------------------------------------------------------
# /stock/sync — buffer + flush por lotes (ver estado global arriba)
# ---------------------------------------------------------------------------


def _texto_o_vacio(valor: Any) -> str:
    """Odoo manda `false` cuando un campo simple (texto) está vacío."""
    if valor is False or valor is None:
        return ""
    return str(valor).strip()


def _texto_relacion(valor: Any) -> str:
    """Normaliza un campo many2one/many2many de Odoo a un solo texto: puede
    llegar como False, un id, [id, "Nombre"], una lista de nombres, o una
    lista de [id, "Nombre"]. Se toma el PRIMER valor — un producto tiene una
    sola marca/categoría en el catálogo, aunque en Odoo el campo admita
    varios (p.ej. product_tag_ids)."""
    if not valor:
        return ""
    if isinstance(valor, str):
        return valor.strip()
    if isinstance(valor, (int, float)):
        return str(valor)
    if isinstance(valor, (list, tuple)) and valor:
        # many2one tal cual lo manda Odoo: el par ES el valor, no una lista
        # de candidatos — ej. categ_id = [12, "Correas"].
        if len(valor) == 2 and isinstance(valor[0], (int, float)) and isinstance(valor[1], str):
            return valor[1].strip()
        # many2many (o una lista cruda): se toma el primer elemento y se
        # resuelve igual que arriba (puede ser un nombre, un id, un par o un
        # dict), recursivo para soportar listas de pares [[id,nombre], ...].
        return _texto_relacion(valor[0])
    if isinstance(valor, dict):
        return str(valor.get("name") or valor.get("display_name") or "").strip()
    return ""


def _mezclar_catalogo(
    actuales: list[Producto], pendientes: dict[str, Producto]
) -> list[Producto]:
    """Une el catálogo actual con los productos pendientes, deduplicado por
    `default_code` (los pendientes ganan). Función pura: sin I/O, testeable."""
    fusion = {p.default_code: p for p in actuales}
    fusion.update(pendientes)
    return list(fusion.values())


def _escribir_flush(backend, pendientes: dict[str, Producto]) -> int:
    """Parte síncrona del flush (corre en un hilo aparte porque el cliente de
    Sheets es bloqueante). Lee el catálogo, mezcla y reescribe todo de una vez.
    Como reconstruye por `default_code`, colapsa cualquier fila duplicada."""
    fusionado = _mezclar_catalogo(backend.listar_productos(), pendientes)
    backend.reemplazar_productos(fusionado)
    return len(fusionado)


_flush_en_curso = False  # ver `_flush_stock`


async def _flush_stock(backend) -> None:
    """Vuelca el buffer a una sola escritura. Idempotente: si no hay nada
    pendiente, no toca Sheets.

    Con tráfico muy rápido de Odoo (varios productos por segundo), el buffer
    se queda por encima del tope apenas un flush falla y reencola — y como
    cada request de /stock/sync vuelve a chequear el tope, ESE mismo estado
    disparaba un `_flush_stock` nuevo en cada request mientras el anterior
    seguía en curso. Varios flushes concurrentes, cada uno con 2-3 llamadas
    de escritura, terminaban golpeando la cuota de Sheets todos a la vez —
    visto en vivo durante la carga real de 50k+ productos. `_flush_en_curso`
    asegura que solo haya UN flush activo: los disparos de más simplemente no
    hacen nada (el próximo request, cuando el flush termine, ya dispara el
    siguiente con lo que se haya acumulado mientras tanto)."""
    global _flush_en_curso
    assert _buffer_lock is not None
    async with _buffer_lock:
        if not _stock_pendiente or _flush_en_curso:
            return
        pendientes = dict(_stock_pendiente)
        _stock_pendiente.clear()
        _flush_en_curso = True
    try:
        total = await asyncio.to_thread(_escribir_flush, backend, pendientes)
        log.info(
            "flush stock: %d productos volcados (catálogo: %d)",
            len(pendientes), total,
        )
    except Exception:
        # No perder los pendientes si Sheets falla: se reencolan para el
        # próximo intento (el siguiente webhook o el cierre del proceso).
        async with _buffer_lock:
            for code, prod in pendientes.items():
                _stock_pendiente.setdefault(code, prod)
        log.exception("flush stock falló — %d productos reencolados", len(pendientes))
    finally:
        async with _buffer_lock:
            _flush_en_curso = False


async def _flush_tras_pausa(backend) -> None:
    try:
        await asyncio.sleep(_STOCK_DEBOUNCE_S)
    except asyncio.CancelledError:
        return
    await _flush_stock(backend)


@app.post("/stock/sync", tags=["sistema"])
async def stock_sync(
    request: Request,
    x_api_key: str | None = Header(default=None),
    api_key: str | None = None,
):
    # Odoo Online (plan free) no siempre permite mandar headers personalizados
    # desde el webhook nativo — se acepta la clave también por query string.
    _verificar_token(x_api_key or api_key)
    backend = obtener_backend()

    crudo = await request.json()
    # Odoo puede mandar un producto suelto, una lista, o {"productos": [...]}.
    if isinstance(crudo, list):
        items = crudo
    elif isinstance(crudo, dict) and isinstance(crudo.get("productos"), list):
        items = crudo["productos"]
    elif isinstance(crudo, dict) and crudo:
        items = [crudo]
    else:
        items = []

    entrantes: list[ItemStock] = []
    for item in items:
        # El webhook nativo de Odoo a veces envuelve los campos bajo "record".
        if isinstance(item, dict) and isinstance(item.get("record"), dict):
            item = item["record"]
        try:
            entrantes.append(ItemStock.model_validate(item))
        except Exception as e:
            log.warning("Item de /stock/sync no reconocido: %r — error: %s", item, e)

    if items and not entrantes:
        log.warning("stock/sync: 0 productos reconocidos. Payload crudo: %r", crudo)

    # Encolar en el buffer en vez de escribir a Sheets. La escritura real la
    # hace el flush diferido (un solo lote por ráfaga de Odoo).
    global _flush_task
    disparar_ya = False
    if entrantes:
        # Odoo no siempre resuelve categ_id/product_tag_ids/barcode en cada
        # webhook (llegan `false`/`[]`) — sin esto, cada actualización de
        # stock borraría la marca/categoría ya conocida del producto, porque
        # el flush reemplaza la fila completa (`_mezclar_catalogo`). Se
        # preserva el valor existente cuando el nuevo viene vacío.
        existentes = {
            p.default_code: p
            for p in await asyncio.to_thread(backend.listar_productos)
        }
        assert _buffer_lock is not None
        async with _buffer_lock:
            for item in entrantes:
                previo = existentes.get(item.default_code) or _stock_pendiente.get(item.default_code)
                marca = (
                    _texto_o_vacio(item.x_marca_texto)
                    or _texto_relacion(item.product_tag_ids)
                    or (previo.marca if previo else "")
                )
                categoria = _texto_relacion(item.categ_id) or (previo.categoria if previo else "")
                codigo_barras = _texto_o_vacio(item.barcode) or (previo.codigo_barras if previo else "")
                # Odoo (plan gratuito) no tiene modelo ni año: se infieren del
                # nombre con reglas de texto (sin IA, una vez por producto). Si
                # no se puede inferir, se conserva lo que ya hubiera.
                modelo_inf, desde_inf, hasta_inf = inferir_vehiculo(item.name)
                modelo = modelo_inf or (previo.modelo if previo else "")
                anio_desde = desde_inf or (previo.anio_desde if previo else 0)
                anio_hasta = hasta_inf or (previo.anio_hasta if previo else 0)
                _stock_pendiente[item.default_code] = Producto(
                    default_code=item.default_code,
                    name=item.name,
                    list_price=item.list_price,
                    stock_real=int(item.qty_available),
                    marca=marca,
                    modelo=modelo,
                    categoria=categoria,
                    anio_desde=anio_desde,
                    anio_hasta=anio_hasta,
                    imagen_url=previo.imagen_url if previo else "",
                    codigo_barras=codigo_barras,
                )
            disparar_ya = len(_stock_pendiente) >= _STOCK_TOPE_BUFFER

        if disparar_ya:
            # El buffer creció demasiado: vuelca ya, sin esperar el debounce.
            if _flush_task and not _flush_task.done():
                _flush_task.cancel()
            await _flush_stock(backend)
        else:
            # Reprograma el debounce: la ráfaga entera se vuelca de una vez
            # ~_STOCK_DEBOUNCE_S segundos después del último producto.
            if _flush_task and not _flush_task.done():
                _flush_task.cancel()
            _flush_task = asyncio.create_task(_flush_tras_pausa(backend))

    return {"ok": True, "encolados": len(entrantes)}


# ---------------------------------------------------------------------------
# /analitica/* — lectura para el panel comercial (React/Next aparte)
# ---------------------------------------------------------------------------
# Mismo token que /admin/config (CONFIG_ADMIN_TOKEN), no el compartido con
# n8n/Odoo: la analítica del negocio no debería abrirse con la misma llave
# que usa un webhook de sincronización de stock.


def _zona_negocio() -> ZoneInfo:
    """Zona horaria del comercio, con caída a UTC-5 si el sistema no trae la
    base de datos de zonas (imagen mínima sin tzdata)."""
    try:
        return ZoneInfo(_config.zona_horaria)
    except Exception:  # ZoneInfoNotFoundError y afines
        log.warning("Zona horaria %r no disponible; usando UTC-5", _config.zona_horaria)
        return timezone(timedelta(hours=-5))


def _parsear_fecha(valor: str | None, *, fin_de_dia: bool = False) -> datetime | None:
    """Convierte un parámetro de fecha del panel en un instante UTC comparable.

    Dos bugs reales que resuelve, los dos del `<input type="date">` del panel,
    que manda "2026-09-02" pelado:

    1. `datetime.fromisoformat("2026-09-02")` devuelve un datetime NAIVE, y
       todos los eventos se guardan con `datetime.now(timezone.utc)` (aware).
       Compararlos lanza TypeError, que el handler global convertía en 500: el
       vendedor tocaba "Desde" y se le caía el dashboard entero.
    2. Una fecha pelada se interpretaba como medianoche UTC. En Colombia
       (UTC-5) eso es las 7 p.m. del día ANTERIOR, así que el cierre de la
       jornada comercial se contaba en el día equivocado. Y `hasta` quedaba en
       la medianoche del ARRANQUE del día, así que "Desde hoy / Hasta hoy"
       devolvía cero.

    Una fecha sin hora se ancla en la zona del negocio: al inicio del día para
    `desde`, al final del día para `hasta` (`fin_de_dia=True`).
    """
    if not valor:
        return None
    try:
        fecha = datetime.fromisoformat(valor)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Fecha inválida: {valor!r} (usa ISO 8601, ej. 2026-09-01T00:00:00)",
        )

    solo_fecha = len(valor.strip()) == 10  # "YYYY-MM-DD", sin componente de hora
    if fecha.tzinfo is None:
        if solo_fecha and fin_de_dia:
            fecha = fecha.replace(hour=23, minute=59, second=59, microsecond=999999)
        fecha = fecha.replace(tzinfo=_zona_negocio())
    return fecha.astimezone(timezone.utc)


@app.get("/analitica/embudo", tags=["analítica"])
async def analitica_embudo(
    desde: str | None = None, hasta: str | None = None,
    x_api_key: str | None = Header(default=None),
):
    _verificar_token_analitica(x_api_key)
    almacen = obtener_registro_eventos().almacen
    return calcular_embudo(almacen, _parsear_fecha(desde), _parsear_fecha(hasta, fin_de_dia=True))


@app.get("/analitica/atribucion", tags=["analítica"])
async def analitica_atribucion(
    desde: str | None = None, hasta: str | None = None,
    x_api_key: str | None = Header(default=None),
):
    _verificar_token_analitica(x_api_key)
    almacen = obtener_registro_eventos().almacen
    return calcular_atribucion_agregada(almacen, _parsear_fecha(desde), _parsear_fecha(hasta, fin_de_dia=True))


@app.get("/analitica/cross-sell", tags=["analítica"])
async def analitica_cross_sell(
    desde: str | None = None, hasta: str | None = None,
    x_api_key: str | None = Header(default=None),
):
    _verificar_token_analitica(x_api_key)
    almacen = obtener_registro_eventos().almacen
    return calcular_cross_sell(almacen, _parsear_fecha(desde), _parsear_fecha(hasta, fin_de_dia=True))


@app.get("/analitica/serie-diaria", tags=["analítica"])
async def analitica_serie_diaria(
    desde: str | None = None, hasta: str | None = None,
    x_api_key: str | None = Header(default=None),
):
    _verificar_token_analitica(x_api_key)
    almacen = obtener_registro_eventos().almacen
    return calcular_serie_diaria(almacen, _parsear_fecha(desde), _parsear_fecha(hasta, fin_de_dia=True))


@app.get("/analitica/conversaciones", tags=["analítica"])
async def analitica_conversaciones(
    desde: str | None = None, hasta: str | None = None, limite: int = 200,
    x_api_key: str | None = Header(default=None),
):
    _verificar_token_analitica(x_api_key)
    almacen = obtener_registro_eventos().almacen
    return listar_conversaciones(almacen, _parsear_fecha(desde), _parsear_fecha(hasta, fin_de_dia=True), limite)


@app.get("/analitica/conversaciones/{conversacion_id}", tags=["analítica"])
async def analitica_conversacion_detalle(
    conversacion_id: str,
    x_api_key: str | None = Header(default=None),
):
    _verificar_token_analitica(x_api_key)
    almacen = obtener_registro_eventos().almacen
    detalle = detalle_conversacion(almacen, conversacion_id)
    if not detalle:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail="Conversación no encontrada")
    return detalle


@app.get("/analitica/clientes/{cliente_id}", tags=["analítica"])
async def analitica_cliente_detalle(
    cliente_id: str,
    x_api_key: str | None = Header(default=None),
):
    _verificar_token_analitica(x_api_key)
    detalle = detalle_cliente(obtener_backend(), cliente_id)
    if not detalle:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail="Cliente no encontrado")
    return detalle


# ---------------------------------------------------------------------------
# Errores globales
# ---------------------------------------------------------------------------


@app.exception_handler(Exception)
async def _error_global(request: Request, exc: Exception):
    log.exception("Error no manejado en %s", request.url.path)
    return JSONResponse(
        status_code=500,
        content={"ok": False, "detalle": "Error interno — intenta de nuevo"},
    )
