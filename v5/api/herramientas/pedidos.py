"""Registrar pedidos y cotizar.

Acá vive la corrección de sobreventa: v2 comprobaba que la referencia existiera
pero nunca que hubiera existencias suficientes. Con un solo cliente de demo no
se nota; con dos clientes a la vez se vende dos veces lo mismo. En v4 el stock
se recalcula **justo antes de escribir** y el pedido se rechaza con el detalle
de lo que faltó.
"""

from __future__ import annotations

import base64
import hashlib
from urllib.parse import quote_plus

from pydantic import BaseModel, Field

from datetime import timedelta

from ..documentos import comprobante_pedido, cotizacion
from ..eventos.modelos import TipoEvento
from ..eventos.registro import recortar
from ..flujo import MENSAJE_CUPO_INSUFICIENTE
from ..logistica.bodegas import obtener_bodega, resolver_bodega
from ..modelos import (
    ESTADOS_QUE_RESERVAN,
    EstadoPedido,
    LineaPedido,
    Mensaje,
    Pedido,
    TipoCliente,
    ahora,
)
from ..pagos.wompi import generar_link, referencia_unica
from ..precios import calcular_flete, precio_para
from ..seguridad.otp import enviar_codigo, expira_en, generar_codigo
from .catalogo import buscar_uno, productos_disponibles
from .registro import Contexto, Herramienta


def enlace_maps(direccion: str) -> str:
    """Link de búsqueda en Google Maps para la dirección tal cual la dio el
    cliente. No valida nada por su cuenta (eso sería la API de Geocoding, de
    pago) — es para que un humano confirme el pin con un clic antes de despachar."""
    return f"https://www.google.com/maps/search/?api=1&query={quote_plus(direccion)}"


class ItemPedido(BaseModel):
    default_code: str = Field(description="Referencia exacta del inventario.")
    qty: int = Field(description="Cantidad de unidades.")


class EntradaRegistrarPedido(BaseModel):
    items: list[ItemPedido] = Field(
        default_factory=list,
        description=(
            "Productos a pedir. Si se deja vacío se toma el carrito guardado "
            "del cliente, que es lo normal."
        ),
    )
    # NO hay campo de dirección a propósito. La entrega va SIEMPRE a la
    # dirección de la ficha del cliente (Clientes_Seguridad), que solo puede
    # tocar personal interno. Cuando existía este campo, el modelo lo llenaba
    # con lo que el cliente escribiera en el chat —o con lo que él mismo
    # infiriera— y esa dirección terminaba en el pedido y en la guía sin que
    # nadie la hubiera validado. Ver `_direccion_de_entrega`.


def _lineas_desde(ctx: Contexto, items: list[ItemPedido]) -> tuple[list[LineaPedido], str]:
    """Convierte lo pedido en líneas con precio real, o explica qué falló.

    El precio de cada línea es el precio del cliente (con su ajuste de
    condiciones comerciales), no el de lista crudo."""
    catalogo = {p.default_code: p for p in productos_disponibles(ctx.backend)}
    cond = ctx.backend.obtener_condiciones(ctx.cliente.id_cliente)

    if items:
        deseado: dict[str, int] = {}
        for item in items:
            codigo = (item.default_code or "").strip()
            if not codigo:
                continue
            deseado[codigo] = deseado.get(codigo, 0) + max(0, item.qty)
    else:
        carrito = ctx.backend.leer_carrito(ctx.telefono)
        if carrito.vacio:
            return [], "El carrito está vacío, no hay nada que registrar."
        deseado = {l.default_code: l.qty for l in carrito.lineas}

    lineas: list[LineaPedido] = []
    faltantes: list[str] = []
    for codigo, cantidad in deseado.items():
        if cantidad <= 0:
            continue
        producto = catalogo.get(codigo)
        if not producto:
            faltantes.append(f"{codigo} no existe en el inventario")
            continue
        if cantidad > producto.disponible:
            faltantes.append(
                f"{producto.name} ({codigo}): pidió {cantidad} y solo hay {producto.disponible}"
            )
            continue
        lineas.append(
            LineaPedido(
                default_code=codigo,
                name=producto.name,
                qty=cantidad,
                precio_unitario=precio_para(producto.list_price, cond),
            )
        )

    if faltantes:
        return [], (
            "No se registró el pedido porque no alcanza el inventario:\n- "
            + "\n- ".join(faltantes)
            + "\nDile al cliente exactamente qué faltó y ofrécele ajustar cantidades."
        )
    if not lineas:
        return [], "No hay líneas válidas para registrar."
    return lineas, ""


def _mismas_lineas(a: list[LineaPedido], b: list[LineaPedido]) -> bool:
    """True si dos listas de líneas piden exactamente las mismas referencias
    y cantidades (el orden no importa). Función pura, sin I/O."""
    return {(l.default_code, l.qty) for l in a} == {(l.default_code, l.qty) for l in b}


def _hash_confirmacion(lineas: list[LineaPedido], flete: float,
                       direccion: str = "") -> str:
    """Hash estable de QUÉ se le va a registrar al cliente (referencias,
    cantidades, flete y dirección de entrega). Sirve para saber si el "sí" que
    acaba de decir el cliente corresponde EXACTAMENTE al resumen que se le
    mostró la vez anterior, o si algo cambió entre medias (otra cantidad, otro
    producto, o un asesor le corrigió la dirección en la ficha) y hay que
    volver a mostrarle el resumen y pedir confirmación de nuevo en vez de
    arrastrar un "sí" que ya no aplica a esto.

    La dirección entra al hash porque también entra al resumen: si no
    estuviera, un cambio de dirección en la ficha entre el resumen y el "sí"
    dejaría al cliente confirmando una entrega a un lugar y al pedido saliendo
    a otro."""
    partes = sorted(f"{l.default_code}:{l.qty}" for l in lineas)
    partes.append(f"flete:{flete:.2f}")
    partes.append(f"dir:{(direccion or '').strip().lower()}")
    return hashlib.sha256("|".join(partes).encode("utf-8")).hexdigest()


def _texto_resumen(config, lineas: list[LineaPedido], flete: float,
                   direccion: str = "") -> str:
    detalle = "\n".join(
        f"{l.qty} x {l.name} a {config.moneda}{l.precio_unitario:,.0f} = "
        f"{config.moneda}{l.subtotal:,.0f}"
        for l in lineas
    )
    subtotal = sum(l.subtotal for l in lineas)
    if flete > 0:
        total = (
            f"Subtotal {config.moneda}{subtotal:,.0f} + Flete {config.moneda}{flete:,.0f} "
            f"= Total {config.moneda}{subtotal + flete:,.0f}"
        )
    else:
        total = f"Total {config.moneda}{subtotal:,.0f}"
    # La dirección de entrega se le muestra al cliente SOLO acá, en el momento
    # de cerrar el pedido — no al identificarse ni en ningún saludo. Es el
    # único punto donde le sirve de algo verla, y es lo que confirma junto con
    # los productos y el total.
    entrega = f"\nEntrega a: {direccion}" if direccion else ""
    return f"{detalle}\n{total}{entrega}"


def _pedido_duplicado(ctx: Contexto, lineas: list[LineaPedido]) -> Pedido | None:
    """Pedido YA existente del mismo cliente, todavía comprometiendo stock
    (ESTADOS_QUE_RESERVAN), con exactamente las mismas líneas.

    Existe porque un "sí" de confirmación repetido —por ejemplo, tras un
    fallo transitorio de la IA que le hizo perder el hilo, o al responder
    "sí" a "¿le envío la factura?" confundiéndolo con confirmar el pedido de
    nuevo— podía volver a llamar registrar_pedido para lo mismo. Sin este
    candado, cada confirmación de más crea un Pedido nuevo Y reserva el
    stock otra vez: un cliente real terminó con 4 pedidos idénticos pendientes
    de pago, reservando 4 veces el inventario real de una sola compra."""
    for p in ctx.backend.listar_pedidos(ctx.telefono):
        if p.estado in ESTADOS_QUE_RESERVAN and _mismas_lineas(p.lineas, lineas):
            return p
    return None


def _direccion_de_entrega(ctx: Contexto) -> str:
    """La ÚNICA fuente de la dirección de entrega: la ficha del cliente.

    Nunca lo que el cliente escriba por chat ni lo que el modelo proponga. Un
    cambio de dirección lo hace personal interno sobre la ficha; por el chat
    solo se puede pedir que lo hagan (ver `_escalar_a_asesor`)."""
    return (ctx.cliente.direccion or "").strip()


def _escalar_a_asesor(ctx: Contexto, motivo: str, texto_cliente: str,
                      texto_vendedor: str) -> list[Mensaje]:
    """Deja el caso en manos de un humano: evento de trazabilidad, aviso al
    cliente y aviso al vendedor. Devuelve los mensajes salientes.

    Se usa para las dos cosas que este bot NO puede resolver solo alrededor de
    la dirección de entrega: un cliente sin dirección cargada (típicamente uno
    que se autorregistró por chat) y un cliente que dice que la dirección que
    tenemos está mal."""
    ctx.registro.emitir_de_cliente(
        TipoEvento.ESCALAMIENTO_HUMANO,
        ctx.cliente,
        actor="sistema",
        metadata={"motivo": motivo},
    )
    mensajes = [
        Mensaje(canal=ctx.canal, destino=ctx.destino, tipo="texto", texto=texto_cliente)
    ]
    if ctx.config.vendedor_destino:
        mensajes.append(
            Mensaje(
                canal=ctx.config.vendedor_canal or ctx.canal,
                destino=ctx.config.vendedor_destino,
                tipo="texto",
                texto=texto_vendedor,
            )
        )
    return mensajes


MENSAJE_SIN_DIRECCION = (
    "Para cerrar el pedido necesito la dirección de entrega confirmada, y "
    "todavía no la tengo registrada en su cuenta. Ya le avisé a un asesor "
    "para que la cargue y le termine el pedido con usted."
)

MENSAJE_DIRECCION_A_CORREGIR = (
    "La dirección de entrega solo la puede cambiar un asesor, no la puedo "
    "modificar por acá. Ya le avisé a uno para que la corrija y retome su "
    "pedido con usted. Mientras tanto no lo registro."
)


def _registrar_pedido(entrada: EntradaRegistrarPedido, ctx: Contexto):
    falta = ctx.exige_telefono()
    if falta:
        return falta

    lineas, problema = _lineas_desde(ctx, entrada.items)
    if problema:
        ctx.registro.emitir_de_cliente(
            TipoEvento.PEDIDO_RECHAZADO_POR_STOCK,
            ctx.cliente,
            actor="sistema",
            metadata={"detalle": recortar(problema)},
        )
        return problema

    duplicado = _pedido_duplicado(ctx, lineas)
    if duplicado:
        return (
            f"Ya existe el pedido {duplicado.pedido_id} con exactamente estas mismas "
            f"referencias y cantidades, pendiente de pago ({ctx.config.moneda}"
            f"{duplicado.total:,.0f}). No se creó uno nuevo — no hace falta volver a llamar "
            "a registrar_pedido para esto. Dile al cliente que ya está registrado y, si "
            "todavía no ha pagado, recuérdale cómo hacerlo; si preguntaba otra cosa "
            "(como que le reenvíes la factura), respóndele eso en vez de repetir el registro."
        )

    # Sin dirección en la ficha no se cierra el pedido por chat. Pasa sobre
    # todo con el cliente que se autorregistró por acá (gate_registro pide
    # nombre, ciudad y correo, nunca dirección): puede cotizar y armar
    # carrito, pero el cierre lo completa un asesor, que es quien carga la
    # dirección en la ficha. Nunca se le pide la dirección por chat para
    # rellenar el hueco — eso es justo lo que este cambio elimina.
    direccion = _direccion_de_entrega(ctx)
    if not direccion:
        ctx.cliente.pedido_por_confirmar_hash = ""
        ctx.cliente.pedido_por_confirmar_resumen = ""
        ctx.backend.guardar_cliente(ctx.cliente)
        return (
            "El cliente no tiene dirección de entrega en su ficha, así que el "
            "pedido NO se registró y ya se escaló a un asesor. Ya se le avisó "
            "al cliente: no le pidas la dirección por chat ni prometas "
            "registrarlo tú.",
            _escalar_a_asesor(
                ctx,
                "pedido_sin_direccion",
                MENSAJE_SIN_DIRECCION,
                f"📋 {ctx.cliente.nombre or ctx.telefono} ({ctx.telefono}) quiere "
                "cerrar un pedido y no tiene dirección de entrega en la ficha. "
                "Cárgasela y termina el pedido con él.",
            ),
        )

    config = ctx.config
    numero = ctx.backend.siguiente_consecutivo(
        "PED", [p.pedido_id for p in ctx.backend.listar_pedidos()]
    )
    pedido = Pedido(
        pedido_id=numero,
        telefono=ctx.telefono,
        cliente=ctx.cliente.nombre or ctx.telefono,
        canal=ctx.canal,
        destino=ctx.destino,
        direccion_entrega=direccion,
        lineas=lineas,
        estado=EstadoPedido.PENDIENTE_PAGO,
        creado_en=ahora(),
        # Fase 7: la reserva vence si no completa el pago a tiempo — el stock
        # se libera solo (EXPIRADO no cuenta en ESTADOS_QUE_RESERVAN).
        reserva_expira_en=ahora() + timedelta(hours=config.reserva_ttl_horas),
    )

    # Bodega que despacha: la asignada en condiciones comerciales manda; si no
    # hay, se resuelve por la dirección de entrega (heurística por ciudad).
    cond = ctx.backend.obtener_condiciones(ctx.cliente.id_cliente)
    bodega = None
    if cond and cond.bodega_asignada:
        bodega = obtener_bodega(cond.bodega_asignada)
    if bodega is None:
        bodega = resolver_bodega(pedido.direccion_entrega)
    pedido.bodega_asignada = bodega.id_bodega

    # Flete sobre el subtotal de productos. Se fija ANTES de guardar/generar el
    # link de pago y el PDF, para que pedido.total (= subtotal + flete) sea el
    # mismo en el cobro, el comprobante y el mensaje.
    pedido.flete = calcular_flete(pedido.subtotal, config, bodega)

    # Validación de cupo (solo crédito): el total final, ya con flete, no puede
    # superar el cupo DISPONIBLE del cliente — cupo total menos lo que ya tiene
    # comprometido en otros pedidos vivos. Contado no pasa por acá.
    #
    # Bug real: antes comparaba `pedido.total > cupo_credito` a secas, contra
    # el cupo COMPLETO, sin restar los pedidos ya pendientes de pago. Un
    # cliente con cupo de $5M podía registrar tres pedidos de $4M cada uno
    # —cada uno individualmente por debajo del cupo— y quedar con $12M
    # comprometidos. Reproducido y confirmado antes de este fix.
    if ctx.cliente.tipo == TipoCliente.CREDITO:
        comprometido = sum(
            p.total for p in ctx.backend.listar_pedidos(ctx.telefono)
            if p.estado in ESTADOS_QUE_RESERVAN
        )
        disponible = ctx.cliente.cupo_credito - comprometido
        if pedido.total > disponible:
            ctx.registro.emitir_de_cliente(
                TipoEvento.PEDIDO_RECHAZADO_POR_CUPO,
                ctx.cliente,
                actor="sistema",
                metadata={
                    "total_pedido": pedido.total,
                    "cupo_credito": ctx.cliente.cupo_credito,
                    "comprometido": comprometido,
                    "disponible": disponible,
                },
            )
            return MENSAJE_CUPO_INSUFICIENTE.format(
                disponible=max(0.0, disponible),
                comprometido=comprometido,
                total_pedido=pedido.total,
                cartera_telefono=config.cartera_telefono,
            )

    # Candado de confirmación (fallos reportados en pruebas: se registraba sin
    # que el cliente confirmara explícitamente, con la cantidad pedida
    # perdida, y sin mostrar antes cantidades/total). registrar_pedido SIEMPRE
    # muestra primero el resumen exacto de lo que va a quedar y exige un "sí"
    # determinista (interpretar_si_no, no el LLM) sobre ESE resumen antes de
    # crear el pedido de verdad. "¿Cuánto es?" no es un "sí": ultima_entrada_
    # afirmativa queda en False y esto vuelve a mostrar el resumen en vez de
    # registrar. Si el carrito cambió desde el último resumen, el hash no
    # coincide y también se vuelve a pedir confirmación.
    hash_actual = _hash_confirmacion(lineas, pedido.flete, direccion)
    confirmado = (
        ctx.cliente.pedido_por_confirmar_hash == hash_actual
        and ctx.ultima_entrada_afirmativa
    )
    if not confirmado:
        resumen = _texto_resumen(config, lineas, pedido.flete, direccion)
        ctx.cliente.pedido_por_confirmar_hash = hash_actual
        ctx.cliente.pedido_por_confirmar_resumen = resumen
        ctx.backend.guardar_cliente(ctx.cliente)
        # El resumen sale como mensaje REAL, no como texto que el modelo tenga
        # que repetir: son las cantidades, el total y la pregunta de
        # confirmación —estado crítico— y un modelo pequeño los deja caer.
        # Reportado dos veces en vivo: el cliente daba la dirección y el bot
        # contestaba solo "Sí." (o "Sí, confirmo el pedido."), sin mostrar
        # nunca el total ni preguntar nada; la venta se moría ahí y el
        # cliente terminaba preguntando "¿cuánto es?". Mismo criterio que el
        # comprobante en PDF y el link de pago, que ya salen por su cuenta.
        # La pregunta cierra como cerraría un vendedor por teléfono. Antes
        # decía "Dígame sí para registrarlo", que suena a formulario y no a
        # una conversación: nadie en una llamada le exige a su cliente una
        # palabra exacta. El sistema entiende la respuesta natural del cliente
        # (ver `_confirmacion_natural` en main.py), así que la pregunta no
        # tiene por qué dictarle cómo contestar.
        pregunta = f"{resumen}\n¿Se lo dejo listo?"
        # El resumen es la respuesta del turno, no un mensaje ADEMÁS de la del
        # modelo. Antes salían los dos: el resumen correcto y, pegado, lo que
        # el modelo quisiera escribir encima —"quedamos a la espera de su
        # confirmación de pago"—, que le dice al cliente que el pedido ya está
        # hecho cuando todavía no existe. El cliente se queda esperando un link
        # que no llega. El prompt ya pedía no hacerlo; no alcanzó.
        ctx.respuesta_obligatoria = pregunta
        return (
            "Ya se le envió al cliente el resumen con el total, la dirección "
            "de entrega y la pregunta de cierre. NO repitas el detalle ni el "
            "total: solo espera su respuesta.",
            [],
        )
    ctx.cliente.pedido_por_confirmar_hash = ""
    ctx.cliente.pedido_por_confirmar_resumen = ""
    ctx.backend.guardar_cliente(ctx.cliente)

    # Fase 6: 2FA por correo, solo si el cliente ya tiene correo en la ficha.
    # Sin correo no se inventa el requisito — no bloquea al que aún no lo dio.
    codigo_2fa = ""
    if ctx.cliente.correo:
        codigo_2fa = generar_codigo()
        pedido.dosfa_codigo = codigo_2fa
        pedido.dosfa_expira_en = expira_en(config)
        pedido.dosfa_reenvios = 1  # el inicial cuenta para el tope de OTP_MAX_REENVIOS
        enviar_codigo(config, ctx.cliente.correo, codigo_2fa, numero)

    ctx.backend.guardar_pedido(pedido)
    ctx.registro.emitir_de_cliente(
        TipoEvento.PEDIDO_CREADO,
        ctx.cliente,
        actor="ia",
        pedido_id=pedido.pedido_id,
        metadata={
            "total": pedido.total,
            "subtotal": pedido.subtotal,
            "flete": pedido.flete,
            "lineas": [
                {"referencia": l.default_code, "qty": l.qty, "subtotal": l.subtotal}
                for l in pedido.lineas
            ],
        },
    )

    # El carrito ya se convirtió en pedido: se vacía para que no se pida doble.
    carrito = ctx.backend.leer_carrito(ctx.telefono)
    carrito.lineas = []
    carrito.actualizado_en = ahora()
    ctx.backend.escribir_carrito(carrito)

    pdf, nombre = comprobante_pedido(config, pedido)
    detalle = ", ".join(f"{l.qty}x {l.name}" for l in pedido.lineas)

    # Desglose del total: solo se muestra el renglón de flete si de verdad hubo.
    if pedido.flete > 0:
        desglose = (
            f"Subtotal {config.moneda}{pedido.subtotal:,.0f} + Flete "
            f"{config.moneda}{pedido.flete:,.0f} = Total {config.moneda}{pedido.total:,.0f}"
        )
    else:
        desglose = f"Total {config.moneda}{pedido.total:,.0f}"

    if config.pago == "wompi":
        link = generar_link(config, referencia_unica(pedido.pedido_id), pedido.total)
        ctx.registro.emitir_de_cliente(
            TipoEvento.PAGO_LINK_GENERADO,
            ctx.cliente,
            actor="sistema",
            pedido_id=pedido.pedido_id,
            metadata={"total": pedido.total, "pasarela": "wompi"},
        )
        texto_pago = (
            f"Comprobante del pedido {numero} — {desglose}.\n"
            f"Para pagar (Nequi, PSE o Bancolombia): {link}\n"
            "En cuanto el pago quede aprobado, se lo confirmo automáticamente."
        )
    else:
        texto_pago = (
            f"Comprobante del pedido {numero} — {desglose}.\n"
            f"Para pagar: {config.datos_pago}\n"
            "Cuando pague, mándeme la foto del comprobante por acá."
        )
    if codigo_2fa:
        texto_pago += (
            f"\n\nAdemás le llegó un código de verificación a su correo "
            f"({ctx.cliente.correo}). Escríbamelo por acá cuando lo tenga; sin "
            "eso no puedo despachar el pedido."
        )

    salientes = []
    if config.pago == "wompi":
        # El link va SIEMPRE como mensaje de texto plano aparte, nunca solo
        # dentro de la leyenda del PDF: si el documento no se renderiza bien
        # (adjunto roto, cliente no lo abre, etc.) el cliente igual recibe
        # un link que puede tocar directamente.
        salientes.append(
            Mensaje(
                canal=ctx.canal,
                destino=ctx.destino,
                tipo="texto",
                texto=(
                    f"Pedido {numero} registrado — Total {config.moneda}{pedido.total:,.0f}. "
                    f"Link de pago (Nequi, PSE o Bancolombia): {link}"
                ),
            )
        )
    salientes.append(
        Mensaje(
            canal=ctx.canal,
            destino=ctx.destino,
            tipo="documento",
            texto=texto_pago,
            archivo_b64=base64.b64encode(pdf).decode("ascii"),
            archivo_nombre=nombre,
        )
    )

    mapa = enlace_maps(pedido.direccion_entrega) if pedido.direccion_entrega else ""

    if config.vendedor_destino:
        bodega_despacho = obtener_bodega(pedido.bodega_asignada)
        nombre_bodega = bodega_despacho.nombre if bodega_despacho else pedido.bodega_asignada
        texto_vendedor = (
            f"Nuevo pedido {numero} de {pedido.cliente} ({ctx.telefono})\n"
            f"{detalle}\n{desglose} — pendiente de pago."
            f"\nDespacha: {nombre_bodega}"
        )
        if pedido.direccion_entrega:
            texto_vendedor += f"\nDirección: {pedido.direccion_entrega}\nVer en Maps: {mapa}"
        salientes.append(
            Mensaje(
                canal=config.vendedor_canal or ctx.canal,
                destino=config.vendedor_destino,
                tipo="texto",
                texto=texto_vendedor,
            )
        )

    # La dirección salió de la ficha, no del chat: al cliente ya se le mostró
    # en el resumen que confirmó. Si dice que está mal, NO se le pide una
    # corregida por chat — eso lo hace un asesor sobre la ficha.
    instruccion_direccion = (
        " El pedido va a la dirección registrada en su ficha, que ya viste en el "
        "resumen. Si el cliente dice que esa dirección está mal o quiere otra, no "
        "se la pidas ni la cambies: dile que un asesor se la corrige y que lo va a "
        "contactar."
    )

    if config.pago == "wompi":
        instruccion_pago = (
            "Ya se le envió el link de pago (Nequi, PSE o Bancolombia). "
            "Dile que pague por ese link; en cuanto quede aprobado se le confirma solo, "
            "no necesita mandar ninguna foto."
        )
    else:
        instruccion_pago = (
            "Ya se le envió el comprobante en PDF con los datos de pago. "
            "Dile que cuando pague mande la foto del comprobante por el chat."
        )

    nota_flete = (
        f" El total incluye flete de {config.moneda}{pedido.flete:,.0f}."
        if pedido.flete > 0 else ""
    )

    return (
        f"Pedido {numero} registrado por {config.moneda}{pedido.total:,.0f} ({detalle})."
        + nota_flete + " "
        + instruccion_pago
        + " No repitas el detalle completo, solo confirma en corto."
        + instruccion_direccion,
        salientes,
    )


_ESTADOS_LEGIBLES = {
    EstadoPedido.PENDIENTE_PAGO: "pendiente de pago",
    EstadoPedido.PAGO_EN_REVISION: "pago en revisión",
    EstadoPedido.PAGADO: "pagado",
    EstadoPedido.FACTURADO: "facturado",
    EstadoPedido.CANCELADO: "cancelado",
}


class EntradaConsultarPedido(BaseModel):
    pedido_id: str = Field(
        default="",
        description=(
            "Número del pedido, ej. PED-000004. Vacío para traer el pedido "
            "más reciente del cliente."
        ),
    )


def _consultar_pedido(entrada: EntradaConsultarPedido, ctx: Contexto) -> str:
    falta = ctx.exige_telefono()
    if falta:
        return falta

    pedidos = ctx.backend.listar_pedidos(ctx.telefono)
    if not pedidos:
        return "Este cliente todavía no tiene pedidos registrados."

    if entrada.pedido_id:
        objetivo = entrada.pedido_id.strip().upper()
        pedido = next((p for p in pedidos if p.pedido_id.upper() == objetivo), None)
        if not pedido:
            existentes = ", ".join(p.pedido_id for p in pedidos)
            return (
                f"No encontré el pedido {entrada.pedido_id} de este cliente. "
                f"Los que sí tiene: {existentes}."
            )
    else:
        pedido = max(pedidos, key=lambda p: p.creado_en)

    moneda = ctx.config.moneda
    detalle = ", ".join(
        f"{l.qty} x {l.name} ({l.default_code})" for l in pedido.lineas
    )
    estado = _ESTADOS_LEGIBLES.get(pedido.estado, pedido.estado.value)
    partes = [f"Pedido {pedido.pedido_id} ({estado}): {detalle}. Total {moneda}{pedido.total:,.0f}."]
    if pedido.factura_numero:
        partes.append(f"Factura {pedido.factura_numero}.")
    elif pedido.estado == EstadoPedido.PENDIENTE_PAGO and ctx.config.pago == "wompi":
        # El cliente puede pedir el link de nuevo (se perdió, no le llegó,
        # etc.) — se regenera y se manda el URL real, nunca "ya te lo envié".
        # Referencia NUEVA cada vez (nunca pedido.pedido_id tal cual): Wompi
        # no deja reusar una reference, ni siquiera para el mismo pedido.
        link = generar_link(ctx.config, referencia_unica(pedido.pedido_id), pedido.total)
        partes.append(f"Link de pago: {link}")
    return " ".join(partes)


class EntradaCotizacion(BaseModel):
    nota: str = Field(default="", description="Comentario opcional para el cliente.")


def _cotizar(entrada: EntradaCotizacion, ctx: Contexto):
    falta = ctx.exige_telefono()
    if falta:
        return falta

    carrito = ctx.backend.leer_carrito(ctx.telefono)
    if carrito.vacio:
        return "El carrito está vacío: no hay nada que cotizar. Arma primero el pedido."

    config = ctx.config
    numero = ctx.backend.siguiente_consecutivo(
        "COT", [p.pedido_id for p in ctx.backend.listar_pedidos()]
    )
    pdf, nombre = cotizacion(
        config, numero, ctx.cliente.nombre or ctx.telefono, ctx.telefono, carrito.lineas
    )

    texto = f"Cotización {numero} — Total {config.moneda}{carrito.total:,.0f}"
    if entrada.nota:
        texto += f"\n{entrada.nota}"

    ctx.registro.emitir_de_cliente(
        TipoEvento.COTIZACION_GENERADA,
        ctx.cliente,
        actor="ia",
        pedido_id=numero,
        metadata={
            "total": carrito.total,
            "lineas": [
                {"referencia": l.default_code, "qty": l.qty, "subtotal": l.subtotal}
                for l in carrito.lineas
            ],
        },
    )

    return (
        f"Cotización {numero} enviada al cliente en PDF por "
        f"{config.moneda}{carrito.total:,.0f}. Confírmalo en corto, sin repetir el detalle.",
        [
            Mensaje(
                canal=ctx.canal,
                destino=ctx.destino,
                tipo="documento",
                texto=texto,
                archivo_b64=base64.b64encode(pdf).decode("ascii"),
                archivo_nombre=nombre,
            )
        ],
    )


def herramientas() -> list[Herramienta]:
    return [
        Herramienta(
            nombre="registrar_pedido",
            descripcion=(
                "Cierra la venta: registra el pedido y le manda al cliente el "
                "comprobante en PDF con los datos de pago. Protocolo de DOS pasos: "
                "la primera vez que la llamas para un pedido le manda al cliente el "
                "resumen (productos, cantidades, total y dirección de entrega) SIN "
                "registrar nada — no lo repitas tú, solo espera su respuesta. Cuando "
                "el cliente acepte, vuelve a llamarla y ahí sí registra de verdad. Si "
                "llamas de nuevo sin que el cliente haya aceptado, sigue devolviendo "
                "el resumen, no registra. Toma el carrito guardado si no le pasas "
                "items. La dirección de entrega la pone el sistema desde la ficha del "
                "cliente: no se la preguntes ni se la puedes cambiar. Nunca calcules "
                "el total tú mismo."
            ),
            esquema=EntradaRegistrarPedido,
            ejecutar=_registrar_pedido,
        ),
        Herramienta(
            nombre="consultar_pedido",
            descripcion=(
                "Trae el detalle de un pedido anterior del cliente: productos, "
                "cantidades, estado y factura si ya la tiene. Úsala cuando "
                "pregunten por un pedido puntual (PED-000004) o por 'mi último "
                "pedido'. No respondas de memoria, consulta siempre."
            ),
            esquema=EntradaConsultarPedido,
            ejecutar=_consultar_pedido,
        ),
        Herramienta(
            nombre="cotizacion_pdf",
            descripcion=(
                "Manda una cotización formal en PDF con lo que hay en el carrito. "
                "Úsala si el cliente pide cotización, presupuesto o algo por escrito."
            ),
            esquema=EntradaCotizacion,
            ejecutar=_cotizar,
        ),
    ]
