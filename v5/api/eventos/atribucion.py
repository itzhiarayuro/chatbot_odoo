"""De dónde vino cada venta, derivado de hechos y no de opiniones.

La atribución se calcula recorriendo hacia atrás los eventos que llevaron a un
pedido. Nunca se le pregunta al modelo "¿esto fue venta cruzada?": si la
respuesta dependiera del LLM, el número que le enseñamos al cliente sería tan
inventable como los pagos que hubo que corregir a mano en `main.py`.

Una venta puede repartirse en varias atribuciones. Si el cliente entró por unas
pastillas y aceptó unos discos que le sugirió el bot, el pedido no es "venta
cruzada" entero: la parte que venía a comprar es venta directa y solo los
discos son incrementales. Esa distinción es justamente lo que hace creíble la
cifra de "cuánto negocio generó el canal".
"""

from __future__ import annotations

import logging

from .modelos import Atribucion, Evento, TipoAtribucion, TipoEvento
from .registro import RegistroEventos

log = logging.getLogger(__name__)


def _referencias_ofrecidas(eventos: list[Evento], motivo: str) -> set[str]:
    """Referencias que el bot sugirió por iniciativa propia, por motivo."""
    referencias: set[str] = set()
    for evento in eventos:
        if evento.tipo != TipoEvento.CROSS_SELL_OFRECIDO:
            continue
        for ofrecido in evento.metadata.get("ofrecidos") or []:
            if ofrecido.get("motivo") == motivo and ofrecido.get("referencia"):
                referencias.add(str(ofrecido["referencia"]))
    return referencias


def _hubo(eventos: list[Evento], tipo: TipoEvento) -> bool:
    return any(e.tipo == tipo for e in eventos)


def clasificar(eventos_conversacion: list[Evento], lineas_pedido: list[dict],
               total: float) -> list[Atribucion]:
    """Reparte el total del pedido entre tipos de atribución.

    `lineas_pedido` son dicts {referencia, qty, subtotal} tal como los guarda
    el evento PEDIDO_CREADO. Devuelve atribuciones SIN los campos de
    identidad (pedido, cliente, canal): los rellena `atribuir_venta`.
    """
    sugeridas_cruzadas = _referencias_ofrecidas(eventos_conversacion, "afinidad")
    sugeridas_recompra = _referencias_ofrecidas(eventos_conversacion, "recompra")

    monto_cruzado = 0.0
    monto_recompra = 0.0
    for linea in lineas_pedido:
        referencia = str(linea.get("referencia", ""))
        subtotal = float(linea.get("subtotal") or 0)
        if referencia in sugeridas_cruzadas:
            monto_cruzado += subtotal
        elif referencia in sugeridas_recompra:
            monto_recompra += subtotal

    # Lo que no salió de una sugerencia del bot es lo que el cliente vino a
    # comprar. El flete y cualquier diferencia de redondeo caen acá también.
    monto_directo = max(0.0, total - monto_cruzado - monto_recompra)

    # El origen de la conversación manda sobre la parte directa: si esta
    # gestión nació de rescatar un pedido vencido, esa venta es recuperada, no
    # "directa" — el mérito es del rescate.
    if _hubo(eventos_conversacion, TipoEvento.RESERVA_EXPIRADA):
        tipo_base = TipoAtribucion.RECUPERACION_IA
        motivo_base = "La conversación arrancó tras una reserva vencida"
    elif _hubo(eventos_conversacion, TipoEvento.ESCALAMIENTO_HUMANO):
        tipo_base = TipoAtribucion.IA_CERRADA_POR_HUMANO
        motivo_base = "La IA generó la oportunidad y un humano la cerró"
    else:
        tipo_base = TipoAtribucion.VENTA_DIRECTA_IA
        motivo_base = "El cliente pidió estos productos directamente"

    atribuciones: list[Atribucion] = []
    if monto_directo > 0:
        atribuciones.append(
            Atribucion(pedido_id="", tipo=tipo_base, monto=round(monto_directo, 2),
                       motivo=motivo_base)
        )
    if monto_cruzado > 0:
        atribuciones.append(
            Atribucion(
                pedido_id="", tipo=TipoAtribucion.CROSS_SELL_IA,
                monto=round(monto_cruzado, 2),
                motivo="El bot lo sugirió por afinidad y el cliente lo aceptó",
            )
        )
    if monto_recompra > 0:
        atribuciones.append(
            Atribucion(
                pedido_id="", tipo=TipoAtribucion.RECOMPRA_IA,
                monto=round(monto_recompra, 2),
                motivo="El bot le recordó algo que ya había comprado antes",
            )
        )
    if not atribuciones:
        atribuciones.append(
            Atribucion(pedido_id="", tipo=TipoAtribucion.DESCONOCIDA, monto=round(total, 2),
                       motivo="Sin eventos suficientes para clasificar la venta")
        )
    return atribuciones


def atribuir_venta(registro: RegistroEventos, backend, pedido) -> list[Atribucion]:
    """Clasifica una venta ya confirmada y guarda el resultado.

    Lee `conversacion_id` y las líneas del PEDIDO, no de los eventos: la
    escritura de eventos es asíncrona y de mejor esfuerzo (ver
    `registro.py`), así que en el peor caso el evento más reciente todavía no
    aterrizó cuando el pago se confirma. El backend (`Cliente`, `Pedido`) en
    cambio se escribe siempre de forma síncrona — es la fuente confiable para
    identidad. Solo lo que el bot OFRECIÓ durante la conversación (cross-sell,
    recompra) sigue viniendo de los eventos, porque en ningún otro lado queda
    ese hecho; si ese evento puntual no alcanzó a escribirse, la venta cae de
    forma segura a VENTA_DIRECTA_IA en vez de perder la clasificación.

    Como todo lo que toca eventos, esto no puede romper el ciclo de venta: si
    algo falla acá, la factura y el despacho siguen su curso y lo único que se
    pierde es la clasificación.
    """
    try:
        cliente = backend.obtener_cliente_por_telefono(pedido.telefono)
        conversacion_id = getattr(cliente, "conversacion_id", "") if cliente else ""
        cliente_id = getattr(cliente, "id_cliente", "") if cliente else ""
        eventos = (
            registro.almacen.listar_por_conversacion(conversacion_id)
            if conversacion_id else []
        )
        lineas = [
            {"referencia": l.default_code, "qty": l.qty, "subtotal": l.subtotal}
            for l in pedido.lineas
        ]
        atribuciones = clasificar(eventos, lineas, pedido.total)
        for atribucion in atribuciones:
            atribucion.pedido_id = pedido.pedido_id
            atribucion.conversacion_id = conversacion_id
            atribucion.cliente_id = cliente_id
            atribucion.telefono = pedido.telefono
            atribucion.canal = pedido.canal
            registro.guardar_atribucion(atribucion)
        return atribuciones
    except Exception:
        log.warning(
            "No se pudo atribuir la venta del pedido %s", pedido.pedido_id, exc_info=True
        )
        return []
