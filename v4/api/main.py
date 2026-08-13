"""Punto de entrada de la API.

Todos los endpoints que n8n y Cloud Scheduler pueden llamar:
  POST /chat                  mensaje entrante de cualquier canal
  POST /pagos/comprobante     foto del pago (base64) + pedido_id opcional
  POST /logistica/tick        avanza todos los envíos vivos (idempotente)
  POST /stock/sync            n8n avisa que el stock cambió en Odoo
  GET  /health                Cloud Run / balanceador lo sondea cada 30 s
"""

from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .backends import construir_backend, obtener_backend
from .canales.notificador import Notificador
from .ciclo import pedido_pendiente_de_pago, procesar_pago, tick_logistica
from .config import Config
from .herramientas import todas as todas_las_herramientas
from .herramientas.registro import Contexto
from .ia.agente import Agente, MemoriaConversaciones
from .ia.persona import construir_sistema
from .ia.rotador import Rotador
from .modelos import Carrito, Cliente, Mensaje

log = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s — %(message)s")

# ---------------------------------------------------------------------------
# Estado global del proceso
# ---------------------------------------------------------------------------

_config: Config
_memoria: MemoriaConversaciones
_agente: Agente
_notificador: Notificador | None = None


@asynccontextmanager
async def _ciclo_de_vida(_app: FastAPI):
    global _config, _memoria, _agente, _notificador

    _config = Config()
    construir_backend(_config)

    rotador = Rotador(config=_config)
    _memoria = MemoriaConversaciones(turnos_max=_config.ia_turnos_memoria)
    herramientas = todas_las_herramientas()
    _agente = Agente(rotador, herramientas, _memoria, _config)

    if _config.n8n_notificar_url:
        _notificador = Notificador(_config.n8n_notificar_url)
        log.info("Notificador apuntando a %s", _config.n8n_notificar_url)
    else:
        log.warning("N8N_NOTIFICAR_URL no configurada — los mensajes proactivos no saldrán")

    yield

    if _notificador:
        await _notificador.aclose()


app = FastAPI(
    title="Chatbot Odoo v4",
    description="Motor de ventas — n8n es solo la tubería",
    version="4.0.0",
    lifespan=_ciclo_de_vida,
)

# ---------------------------------------------------------------------------
# Modelos de request / response
# ---------------------------------------------------------------------------


class EntradaChat(BaseModel):
    telefono: str = ""
    texto: str = ""
    canal: str = "telegram"
    chat_id: str = ""
    imagen_b64: str | None = None


class EntradaComprobante(BaseModel):
    telefono: str
    pedido_id: str = ""
    imagen_b64: str = ""
    referencia: str = ""
    canal: str = "telegram"


class SalidaChat(BaseModel):
    respuesta: str
    pedir_telefono: bool = False
    ms: int = 0


# ---------------------------------------------------------------------------
# Autenticación mínima
# ---------------------------------------------------------------------------


def _verificar_token(x_api_key: str | None) -> None:
    if not _config.api_token:
        return
    if x_api_key != _config.api_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail="Token inválido")


# ---------------------------------------------------------------------------
# /health
# ---------------------------------------------------------------------------


@app.get("/health", tags=["sistema"])
async def health():
    return {"ok": True, "version": "4.0.0"}


# ---------------------------------------------------------------------------
# /chat
# ---------------------------------------------------------------------------


@app.post("/chat", response_model=SalidaChat, tags=["chat"])
async def chat(
    body: EntradaChat,
    x_api_key: str | None = Header(default=None),
):
    _verificar_token(x_api_key)
    t0 = time.monotonic()

    backend = obtener_backend()

    # Reconstruir (o crear) el cliente a partir del backend
    telefono = (body.telefono or "").strip()
    cliente = backend.obtener_cliente_por_telefono(telefono) if telefono else None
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

    # Cargar el carrito para el sistema de contexto
    carrito = backend.leer_carrito(telefono) if telefono else Carrito(telefono="")

    sistema = construir_sistema(_config, cliente, carrito)
    contexto = Contexto(config=_config, backend=backend, cliente=cliente)

    identidad = cliente.identidad if cliente.identificado else (body.chat_id or body.canal)

    resultado = await _agente.responder(
        identidad=identidad,
        texto_usuario=body.texto or "(imagen)",
        sistema=sistema,
        contexto=contexto,
    )

    # Avisos de herramientas (PDFs, notificaciones al vendedor) que salieron
    # de la ejecución de este turno.
    if contexto.avisos and _notificador:
        await _notificador.enviar_todos(contexto.avisos)

    # Si vino una foto y hay pedido pendiente, procesarla como comprobante.
    if body.imagen_b64 and not resultado.pedir_telefono and telefono:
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
        respuesta=resultado.texto,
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
    """n8n baja la foto del pago y la manda acá como base64."""
    _verificar_token(x_api_key)

    backend = obtener_backend()
    pedido = pedido_pendiente_de_pago(backend, body.telefono, body.pedido_id)
    if not pedido:
        return {"ok": False, "detalle": "No hay pedido pendiente de pago para ese número"}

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
# /stock/sync
# ---------------------------------------------------------------------------


@app.post("/stock/sync", tags=["sistema"])
async def stock_sync(
    x_api_key: str | None = Header(default=None),
):
    _verificar_token(x_api_key)

    backend = obtener_backend()
    if hasattr(backend, "invalidar_cache"):
        backend.invalidar_cache()
        log.info("Caché de stock invalidada por webhook")

    return {"ok": True}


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
