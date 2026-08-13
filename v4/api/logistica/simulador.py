"""Simulador de logística: el centro de la demo.

Odoo gratis no trae Inventario, así que la trazabilidad del envío se simula
acá. Con `DEMO_MINUTOS_ENTREGA=10` el ciclo completo — sale de bodega, va en
ruta, llega, el cliente confirma — cabe dentro de una presentación. En
producción se pone en días y el mismo código sirve.

Dos propiedades que lo hacen fiable:

* Los estados se calculan del **tiempo transcurrido**, no de un reloj en
  memoria. Si el servicio se durmió y se perdieron ticks, el siguiente tick se
  pone al día solo.
* Cada estado se avisa **una sola vez** (`estado_notificado`), así que repetir
  un tick no llena el chat del cliente de mensajes duplicados.

Con `LOGISTICA=odoo` este módulo no se usa: los estados los manda Odoo
Inventario a través del backend.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from ..config import Config
from ..modelos import Envio, EstadoEnvio, Pedido, ahora

# Fracción del trayecto en la que entra cada estado.
HITOS: list[tuple[float, EstadoEnvio]] = [
    (0.00, EstadoEnvio.CONFIRMADO),
    (0.10, EstadoEnvio.PREPARANDO),
    (0.25, EstadoEnvio.EN_RUTA),
    (0.75, EstadoEnvio.CERCA),
    (1.00, EstadoEnvio.ENTREGADO_PENDIENTE),
]

ORDEN = {estado: i for i, (_, estado) in enumerate(HITOS)}


def crear_para(pedido: Pedido, config: Config, momento: datetime | None = None) -> Envio:
    """Crea la orden de despacho justo después de facturar."""
    inicio = momento or ahora()
    return Envio(
        pedido_id=pedido.pedido_id,
        telefono=pedido.telefono,
        canal=pedido.canal,
        destino=pedido.destino,
        estado=EstadoEnvio.CONFIRMADO,
        direccion_destino=pedido.direccion_entrega or "la dirección registrada",
        transportadora=config.transportadora,
        numero_guia=f"GUIA-{pedido.pedido_id.split('-')[-1]}",
        creado_en=inicio,
        eta_at=inicio + timedelta(minutes=config.demo_minutos_entrega),
        estado_notificado="",
    )


def avance(envio: Envio, momento: datetime | None = None) -> float:
    """0.0 recién despachado, 1.0 en la puerta."""
    if not envio.eta_at:
        return 0.0
    ahora_ = momento or ahora()
    total = (envio.eta_at - envio.creado_en).total_seconds()
    if total <= 0:
        return 1.0
    transcurrido = (ahora_ - envio.creado_en).total_seconds()
    return max(0.0, min(1.0, transcurrido / total))


def estado_por_avance(fraccion: float) -> EstadoEnvio:
    elegido = EstadoEnvio.CONFIRMADO
    for umbral, estado in HITOS:
        if fraccion >= umbral:
            elegido = estado
    return elegido


def minutos_restantes(envio: Envio, momento: datetime | None = None) -> int:
    if not envio.eta_at:
        return 0
    faltan = (envio.eta_at - (momento or ahora())).total_seconds() / 60
    return max(0, int(round(faltan)))


def posicion(envio: Envio, config: Config, momento: datetime | None = None) -> tuple[float, float]:
    """Interpola en línea recta entre bodega y destino."""
    fraccion = avance(envio, momento)
    lat = config.origen_lat + (config.destino_lat - config.origen_lat) * fraccion
    lng = config.origen_lng + (config.destino_lng - config.origen_lng) * fraccion
    return round(lat, 6), round(lng, 6)


def enlace_mapa(envio: Envio, config: Config, momento: datetime | None = None) -> str:
    lat, lng = posicion(envio, config, momento)
    return f"https://www.google.com/maps?q={lat},{lng}"


def _mensaje_de_estado(envio: Envio, config: Config, momento: datetime | None = None) -> str:
    faltan = minutos_restantes(envio, momento)
    guia = envio.numero_guia

    if envio.estado is EstadoEnvio.CONFIRMADO:
        return (
            f"Pago confirmado. Ya le estamos alistando el pedido {envio.pedido_id}. "
            f"Guía {guia}."
        )
    if envio.estado is EstadoEnvio.PREPARANDO:
        return "Su pedido está en alistamiento en bodega, sale en un momento."
    if envio.estado is EstadoEnvio.EN_RUTA:
        return (
            f"Su pedido salió de bodega con {config.transportadora}. "
            f"Llega en unos {faltan} min.\nVa por acá: {enlace_mapa(envio, config, momento)}"
        )
    if envio.estado is EstadoEnvio.CERCA:
        return (
            f"Ya casi llega, faltan como {faltan} min.\n"
            f"{enlace_mapa(envio, config, momento)}"
        )
    if envio.estado is EstadoEnvio.ENTREGADO_PENDIENTE:
        return (
            f"Nos registran que el pedido {envio.pedido_id} llegó a "
            f"{envio.direccion_destino}. ¿Me confirma que lo recibió?"
        )
    return ""


def avanzar(envio: Envio, config: Config,
            momento: datetime | None = None) -> tuple[Envio, str]:
    """Pone el envío al día. Devuelve el envío y el aviso a enviar ('' si ninguno).

    Es idempotente: llamarlo mil veces seguidas produce un solo aviso por estado.
    """
    if envio.cerrado:
        return envio, ""

    objetivo = estado_por_avance(avance(envio, momento))

    # Nunca retrocede.
    if ORDEN.get(objetivo, 0) > ORDEN.get(envio.estado, 0):
        envio.estado = objetivo

    if envio.estado_notificado == envio.estado.value:
        return envio, ""

    aviso = _mensaje_de_estado(envio, config, momento)
    if aviso:
        envio.estado_notificado = envio.estado.value
    return envio, aviso


def confirmar_recibido(envio: Envio, recibido: bool,
                       nota: str = "", momento: datetime | None = None) -> Envio:
    envio.estado = EstadoEnvio.RECIBIDO_OK if recibido else EstadoEnvio.RECIBIDO_NO
    envio.estado_notificado = envio.estado.value
    envio.confirmado_en = momento or ahora()
    if nota:
        envio.nota = nota
    return envio


def describir(envio: Envio, config: Config, momento: datetime | None = None) -> str:
    """Lo que se le cuenta al cliente cuando pregunta '¿dónde va mi pedido?'."""
    if envio.estado is EstadoEnvio.RECIBIDO_OK:
        return f"El pedido {envio.pedido_id} ya fue entregado y confirmado. Guía {envio.numero_guia}."
    if envio.estado is EstadoEnvio.RECIBIDO_NO:
        return (
            f"El pedido {envio.pedido_id} figura como NO recibido. "
            f"Nota: {envio.nota or 'sin detalle'}. Un asesor lo está revisando."
        )
    if envio.estado is EstadoEnvio.ENTREGADO_PENDIENTE:
        return (
            f"El pedido {envio.pedido_id} figura entregado en {envio.direccion_destino}, "
            "falta que el cliente confirme el recibido."
        )

    faltan = minutos_restantes(envio, momento)
    porcentaje = int(avance(envio, momento) * 100)
    return (
        f"Pedido {envio.pedido_id}: {envio.estado.value.lower().replace('_', ' ')}, "
        f"{porcentaje}% del trayecto, faltan unos {faltan} min. "
        f"Transportadora {envio.transportadora}, guía {envio.numero_guia}. "
        f"Ubicación aproximada: {enlace_mapa(envio, config, momento)}"
    )
