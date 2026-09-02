"""El ciclo pago → factura → despacho.

Es el corazón de la demo: el cliente manda la foto del pago y, sin que nadie
toque nada, le llega la factura y el pedido arranca su recorrido.

El switch de facturación vive acá:
  FACTURACION=pdf      → se genera un PDF con el motor propio.
  FACTURACION=externo  → se llama al servicio del cliente (Siigo, Alegra,
                         Factus, el Odoo de pago…) y se usa lo que devuelva.
"""

from __future__ import annotations

import asyncio
import base64
import logging

import httpx

from .backends.base import Backend
from .config import Config
from .documentos import factura as factura_pdf
from .eventos import obtener_registro_eventos
from .eventos.atribucion import atribuir_venta
from .eventos.modelos import TipoEvento
from .eventos.registro import RegistroEventos
from .logistica import simulador
from .modelos import EstadoPedido, Mensaje, Pedido, ahora
from .seguridad.otp import enviar_factura

log = logging.getLogger(__name__)


class ErrorFacturacion(Exception):
    pass


def _emitir_pedido(registro: RegistroEventos, tipo: TipoEvento, pedido: Pedido,
                   metadata: dict | None = None) -> None:
    """Evento anclado a un pedido. El pedido no guarda `conversacion_id`, así
    que el hilo con la conversación se reconstruye por `pedido_id`, que es la
    misma referencia que viaja a Wompi."""
    registro.emitir(
        tipo,
        telefono=pedido.telefono,
        canal=pedido.canal,
        pedido_id=pedido.pedido_id,
        actor="sistema",
        metadata=metadata or {},
    )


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
                        referencia: str = "", aprobado: bool | None = None,
                        registro: "RegistroEventos | None" = None,
                        ) -> tuple[Pedido, list[Mensaje]]:
    """Valida el pago, factura y despacha. Devuelve los mensajes a enviar."""
    if aprobado is None:
        aprobado = config.pago_autovalidar

    registro = registro or obtener_registro_eventos()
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
                        f"({pedido.telefono}) por {config.moneda}{pedido.total:,.0f}."
                    ),
                )
            )
        return pedido, mensajes

    # --- aprobado: la FACTURA (chat + correo) y el despacho se liberan
    # juntos, y solo cuando el 2FA (si aplica) ya está verificado. El código
    # certifica que quien está pagando/recibiendo es la persona de contacto
    # antes de entregarle la factura — no solo antes de despachar. Invariante
    # de la Fase 6/7: no se libera factura ni logística sin
    # (pago 100% ∧ 2FA verificado).
    pedido.estado = EstadoPedido.PAGADO
    pedido.pago_validado_en = ahora()
    backend.guardar_pedido(pedido)
    _emitir_pedido(
        registro, TipoEvento.PAGO_CONFIRMADO, pedido,
        metadata={"total": pedido.total, "referencia": pedido.pago_referencia},
    )

    if pedido.requiere_2fa and not pedido.dosfa_verificado:
        mensajes.append(
            Mensaje(
                canal=pedido.canal,
                destino=pedido.destino,
                tipo="texto",
                texto=(
                    "Pago confirmado. Antes de mandarle la factura y despachar "
                    "necesito el código que le llegó a su correo. Envíemelo por "
                    "acá cuando lo tenga."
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
                        f"💰 Pedido {pedido.pedido_id} pagado ({pedido.cliente}, "
                        f"{config.moneda}{pedido.total:,.0f}) — falta 2FA para "
                        "facturar y despachar."
                    ),
                )
            )
        return pedido, mensajes

    mensajes.extend(await facturar_y_notificar(config, backend, pedido, registro=registro))
    return pedido, mensajes


async def facturar_y_notificar(config: Config, backend: Backend, pedido: Pedido,
                               registro: "RegistroEventos | None" = None) -> list[Mensaje]:
    """Emite la factura, la manda por chat y por correo (si el cliente tiene
    uno), y libera el despacho. Se llama una sola vez por pedido: desde
    `procesar_pago` directo (cuando no hace falta esperar 2FA) o desde
    `herramientas/seguridad.py` en cuanto se verifica el código (cuando sí
    hace falta)."""
    registro = registro or obtener_registro_eventos()
    mensajes: list[Mensaje] = []
    pdf, nombre, numero = await emitir_factura(config, backend, pedido)
    pedido.factura_numero = numero
    pedido.facturado_en = ahora()
    pedido.estado = EstadoPedido.FACTURADO
    backend.guardar_pedido(pedido)
    # La venta se da por cerrada acá: pago completo y 2FA resuelto. Es el
    # disparador de la atribución (de dónde vino este negocio).
    _emitir_pedido(
        registro, TipoEvento.VENTA_CONFIRMADA, pedido,
        metadata={"total": pedido.total, "factura": numero},
    )
    _emitir_pedido(
        registro, TipoEvento.FACTURA_EMITIDA, pedido,
        metadata={"factura": numero, "total_con_iva": pedido.total_con_iva(config.iva_pct)},
    )
    atribuir_venta(registro, backend, pedido)

    mensajes.append(
        Mensaje(
            canal=pedido.canal,
            destino=pedido.destino,
            tipo="documento",
            texto=(
                f"¡Pago confirmado! Acá va su factura {numero} por "
                f"{config.moneda}{pedido.total_con_iva(config.iva_pct):,.0f}."
            ),
            archivo_b64=base64.b64encode(pdf).decode("ascii"),
            archivo_nombre=nombre,
        )
    )

    # Canal adicional: la factura también se manda por correo si el cliente
    # tiene uno cargado. No bloquea ni interrumpe el flujo si falla o no hay
    # correo/credenciales — el chat ya entregó la factura como canal principal.
    cliente = backend.obtener_cliente_por_telefono(pedido.telefono)
    if cliente and cliente.correo:
        try:
            await asyncio.to_thread(
                enviar_factura, config, cliente.correo, pedido.pedido_id,
                numero, pedido.total_con_iva(config.iva_pct), pdf, nombre,
            )
        except Exception:
            log.warning("Fallo enviando factura por correo (pedido %s)", pedido.pedido_id, exc_info=True)

    mensajes.extend(iniciar_despacho(config, backend, pedido))

    if config.vendedor_destino:
        estado_txt = "ya salió a ruta" if pedido.despachado else "pendiente de despacho"
        mensajes.append(
            Mensaje(
                canal=config.vendedor_canal or pedido.canal,
                destino=config.vendedor_destino,
                tipo="texto",
                texto=(
                    f"✅ Pedido {pedido.pedido_id} pagado y facturado ({numero}). "
                    f"{pedido.cliente} — {config.moneda}{pedido.total:,.0f}, {estado_txt}."
                ),
            )
        )

    return mensajes


def iniciar_despacho(config: Config, backend: Backend, pedido: Pedido) -> list[Mensaje]:
    """Crea y avanza el envío simulado. Separado de `procesar_pago` porque la
    Fase 6 lo gatea al 2FA: el pago no basta para liberar el pedido a
    logística, también hace falta el código verificado (o que no aplique)."""
    mensajes: list[Mensaje] = []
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
    pedido.despachado = True
    backend.guardar_pedido(pedido)
    _emitir_pedido(
        obtener_registro_eventos(), TipoEvento.DESPACHO_LIBERADO, pedido,
        metadata={"bodega": pedido.bodega_asignada},
    )
    return mensajes


# --- tick de reservas (Fase 7) -------------------------------------------------


def tick_reservas(config: Config, backend: Backend) -> list[Mensaje]:
    """Libera pedidos cuya reserva venció sin completar el pago.

    Al pasar el pedido a EXPIRADO deja de contar en ESTADOS_QUE_RESERVAN, así
    que `productos_disponibles()` libera el stock solo, sin tocar el
    catálogo. El abono que ya hubiera quedado (si hay) NO se auto-aplica a
    otro pedido — queda en revisión manual.
    """
    mensajes: list[Mensaje] = []
    ahora_ts = ahora()
    for pedido in backend.listar_pedidos():
        if pedido.estado not in (EstadoPedido.PENDIENTE_PAGO, EstadoPedido.PAGO_EN_REVISION):
            continue
        if not pedido.reserva_expira_en or pedido.reserva_expira_en > ahora_ts:
            continue
        pedido.estado = EstadoPedido.EXPIRADO
        backend.guardar_pedido(pedido)
        abono = pedido.total_pagado_confirmado
        # Semilla de recuperación: un pedido que expiró es una venta que casi
        # ocurre, y es lo que después alimenta las oportunidades de rescate.
        _emitir_pedido(
            obtener_registro_eventos(), TipoEvento.RESERVA_EXPIRADA, pedido,
            metadata={"total": pedido.total, "abono": abono},
        )
        if abono > 0:
            # Había plata abonada: no se le dice al cliente "listo, chao" como
            # si no hubiera pagado nada — se le avisa que su abono queda a favor
            # y que Cartera lo contacta.
            texto = (
                f"Su pedido {pedido.pedido_id} venció sin completar el pago y "
                f"liberamos el apartado. Tiene un abono a favor de "
                f"{config.moneda}{abono:,.0f}: nuestra área de Cartera "
                f"({config.cartera_telefono}) lo contacta para reintegrarlo o "
                "aplicarlo a un pedido nuevo."
            )
        else:
            texto = (
                f"Su pedido {pedido.pedido_id} venció sin completar el pago y liberamos "
                "el apartado. Si todavía lo necesita, escríbame y le armo uno nuevo."
            )
        mensajes.append(
            Mensaje(canal=pedido.canal, destino=pedido.destino, tipo="texto", texto=texto)
        )
        if config.vendedor_destino:
            alerta = (
                f"⏱️ Pedido {pedido.pedido_id} expiró sin pago completo. Stock liberado."
            )
            if abono > 0:
                # El abono NO se auto-aplica ni se auto-reembolsa: queda marcado
                # para conciliación manual, porque mover plata sola es peligroso.
                alerta += (
                    f" ⚠️ ABONO PENDIENTE de {config.moneda}{abono:,.0f} — "
                    "conciliar con Cartera (reintegro o traslado a otro pedido)."
                )
            mensajes.append(
                Mensaje(
                    canal=config.vendedor_canal or pedido.canal,
                    destino=config.vendedor_destino,
                    tipo="texto",
                    texto=alerta,
                )
            )
    return mensajes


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
