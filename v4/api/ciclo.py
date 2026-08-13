"""El ciclo pago → factura → despacho.

Es el corazón de la demo: el cliente manda la foto del pago y, sin que nadie
toque nada, le llega la factura y el pedido arranca su recorrido.

El switch de facturación vive acá:
  FACTURACION=pdf      → se genera un PDF con el motor propio.
  FACTURACION=externo  → se llama al servicio del cliente (Siigo, Alegra,
                         Factus, el Odoo de pago…) y se usa lo que devuelva.
"""

from __future__ import annotations

import base64
import logging

import httpx

from .backends.base import Backend
from .config import Config
from .documentos import factura as factura_pdf
from .logistica import simulador
from .modelos import EstadoPedido, Mensaje, Pedido, ahora

log = logging.getLogger(__name__)


class ErrorFacturacion(Exception):
    pass


# --- facturación --------------------------------------------------------------


async def _factura_externa(config: Config, pedido: Pedido,
                           numero: str) -> tuple[bytes, str, str]:
    """Contrato con el servicio del cliente.

    Se le envía el pedido y se espera de vuelta:
        {"numero": "FV-123", "pdf_base64": "..."}

    Si el servicio responde otra cosa, se cae a la factura propia en vez de
    dejar al cliente sin documento.
    """
    if not config.factura_externa_url:
        raise ErrorFacturacion("FACTURACION=externo pero falta FACTURA_EXTERNA_URL")

    carga = {
        "pedido_id": pedido.pedido_id,
        "cliente": pedido.cliente,
        "telefono": pedido.telefono,
        "direccion": pedido.direccion_entrega,
        "moneda": config.moneda,
        "iva_pct": config.iva_pct,
        "referencia_pago": pedido.pago_referencia,
        "lineas": [
            {
                "referencia": l.default_code,
                "descripcion": l.name,
                "cantidad": l.qty,
                "precio_unitario": l.precio_unitario,
                "subtotal": l.subtotal,
            }
            for l in pedido.lineas
        ],
        "total": pedido.total_con_iva(config.iva_pct),
    }
    cabeceras = {"Content-Type": "application/json"}
    if config.factura_externa_token:
        cabeceras["Authorization"] = f"Bearer {config.factura_externa_token}"

    async with httpx.AsyncClient(timeout=30) as cliente:
        respuesta = await cliente.post(
            config.factura_externa_url, json=carga, headers=cabeceras
        )
    if respuesta.status_code >= 400:
        raise ErrorFacturacion(f"{respuesta.status_code}: {respuesta.text[:200]}")

    datos = respuesta.json()
    crudo = datos.get("pdf_base64") or ""
    if not crudo:
        raise ErrorFacturacion("el servicio no devolvió pdf_base64")
    numero_final = str(datos.get("numero") or numero)
    return base64.b64decode(crudo), f"{numero_final}.pdf", numero_final


async def emitir_factura(config: Config, backend: Backend,
                         pedido: Pedido) -> tuple[bytes, str, str]:
    numero = backend.siguiente_consecutivo(
        "FAC", [p.factura_numero for p in backend.listar_pedidos() if p.factura_numero]
    )

    if config.facturacion == "externo":
        try:
            return await _factura_externa(config, pedido, numero)
        except Exception as exc:
            # Que el servicio del cliente falle no puede dejar la venta sin soporte.
            log.error("Facturación externa falló, se emite la propia: %s", exc)

    pdf, nombre = factura_pdf(config, pedido, numero)
    return pdf, nombre, numero


# --- pago ---------------------------------------------------------------------


def pedido_pendiente_de_pago(backend: Backend, telefono: str,
                             pedido_id: str = "") -> Pedido | None:
    pedidos = backend.listar_pedidos(telefono)
    if pedido_id:
        return next((p for p in pedidos if p.pedido_id == pedido_id), None)
    abiertos = [
        p for p in pedidos
        if p.estado in (EstadoPedido.PENDIENTE_PAGO, EstadoPedido.PAGO_EN_REVISION)
    ]
    return abiertos[-1] if abiertos else None


async def procesar_pago(config: Config, backend: Backend, pedido: Pedido,
                        referencia: str = "", aprobado: bool | None = None
                        ) -> tuple[Pedido, list[Mensaje]]:
    """Valida el pago, factura y despacha. Devuelve los mensajes a enviar."""
    if aprobado is None:
        aprobado = config.pago_autovalidar

    pedido.pago_referencia = referencia or pedido.pago_referencia
    mensajes: list[Mensaje] = []

    if not aprobado:
        pedido.estado = EstadoPedido.PAGO_EN_REVISION
        backend.guardar_pedido(pedido)
        mensajes.append(
            Mensaje(
                canal=pedido.canal,
                destino=pedido.destino,
                tipo="texto",
                texto=(
                    "Recibí su comprobante, gracias. Lo estamos verificando y en "
                    "un momento le confirmo."
                ),
            )
        )
        if config.vendedor_destino:
            mensajes.append(
                Mensaje(
                    canal=config.vendedor_canal or pedido.canal,
                    destino=config.vendedor_destino,
                    tipo="texto",
                    texto=(
                        f"Pago por revisar del pedido {pedido.pedido_id} "
                        f"({pedido.telefono}) por {config.moneda}{pedido.total:g}."
                    ),
                )
            )
        return pedido, mensajes

    # --- aprobado: factura y despacho -------------------------------------
    pedido.estado = EstadoPedido.PAGADO
    pedido.pago_validado_en = ahora()

    pdf, nombre, numero = await emitir_factura(config, backend, pedido)
    pedido.factura_numero = numero
    pedido.facturado_en = ahora()
    pedido.estado = EstadoPedido.FACTURADO
    backend.guardar_pedido(pedido)

    mensajes.append(
        Mensaje(
            canal=pedido.canal,
            destino=pedido.destino,
            tipo="documento",
            texto=(
                f"¡Pago confirmado! Acá va su factura {numero} por "
                f"{config.moneda}{pedido.total_con_iva(config.iva_pct):g}."
            ),
            archivo_b64=base64.b64encode(pdf).decode("ascii"),
            archivo_nombre=nombre,
        )
    )

    # La orden de despacho arranca de inmediato, como pediste.
    if config.logistica == "simulada":
        envio = simulador.crear_para(pedido, config)
        backend.guardar_envio(envio)
        envio, aviso = simulador.avanzar(envio, config)
        backend.guardar_envio(envio)
        if aviso:
            mensajes.append(
                Mensaje(canal=pedido.canal, destino=pedido.destino,
                        tipo="texto", texto=aviso)
            )

    if config.vendedor_destino:
        mensajes.append(
            Mensaje(
                canal=config.vendedor_canal or pedido.canal,
                destino=config.vendedor_destino,
                tipo="texto",
                texto=(
                    f"✅ Pedido {pedido.pedido_id} pagado y facturado ({numero}). "
                    f"{pedido.cliente} — {config.moneda}{pedido.total:g}. Ya salió a ruta."
                ),
            )
        )

    return pedido, mensajes


# --- tick de logística --------------------------------------------------------


def tick_logistica(config: Config, backend: Backend) -> list[Mensaje]:
    """Avanza todos los envíos vivos y devuelve los avisos pendientes.

    Lo llama Cloud Scheduler (o n8n) cada minuto. Es idempotente: si se
    perdieron ticks, este se pone al día sin duplicar mensajes.
    """
    if config.logistica != "simulada":
        return []

    mensajes: list[Mensaje] = []
    for envio in backend.listar_envios():
        if envio.cerrado:
            continue
        actualizado, aviso = simulador.avanzar(envio, config)
        if aviso:
            backend.guardar_envio(actualizado)
            mensajes.append(
                Mensaje(
                    canal=actualizado.canal or config.canal,
                    destino=actualizado.destino,
                    tipo="texto",
                    texto=aviso,
                )
            )
    return mensajes
