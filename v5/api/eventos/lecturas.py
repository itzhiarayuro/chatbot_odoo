"""Las consultas que alimentan el panel comercial.

Todo lo que expone `/analitica/*` en `main.py` vive acá — el endpoint HTTP es
solo el pegamento (auth + parseo de fechas); la reconstrucción de negocio pasa
por estas funciones, igual que `panel.py` separa el HTML de `main.py`.

Sobre el rendimiento: estas consultas leen el rango pedido directo del
almacén y agregan en Python. Para el volumen de este canal (unos pocos miles
de eventos al día) es correcto y suficientemente rápido; si el panel empieza
a pedir rangos grandes con frecuencia, el siguiente paso es precomputar
rollups diarios (ver la nota en `almacenes/firestore.py`) — no antes, para no
construir esa infraestructura antes de que el volumen real la justifique.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from .almacenes.base import AlmacenEventos
from .modelos import Evento, TipoAtribucion, TipoEvento


def _resolver_conversacion(eventos: list[Evento]) -> dict[str, str]:
    """pedido_id -> conversacion_id, a partir de los PEDIDO_CREADO del lote.

    Los eventos posteriores al pedido (pago, factura, despacho) no llevan
    conversacion_id — se enlazan por pedido_id, igual que hace la atribución
    (ver el porqué en `atribucion.py`)."""
    return {
        e.pedido_id: e.conversacion_id
        for e in eventos
        if e.tipo == TipoEvento.PEDIDO_CREADO and e.pedido_id and e.conversacion_id
    }


def agrupar_por_conversacion(eventos: list[Evento]) -> dict[str, list[Evento]]:
    pedido_a_conv = _resolver_conversacion(eventos)
    agrupado: dict[str, list[Evento]] = {}
    for e in eventos:
        conv_id = e.conversacion_id or pedido_a_conv.get(e.pedido_id, "")
        if conv_id:
            agrupado.setdefault(conv_id, []).append(e)
    for conv_id in agrupado:
        agrupado[conv_id].sort(key=lambda e: e.ocurrido_en)
    return agrupado


def calcular_embudo(almacen: AlmacenEventos, desde: datetime | None,
                    hasta: datetime | None) -> dict:
    eventos = almacen.consultar(desde=desde, hasta=hasta, limite=50_000)
    conversaciones = {e.conversacion_id for e in eventos if e.conversacion_id}

    def _pedidos_con(tipo: TipoEvento) -> set[str]:
        return {e.pedido_id for e in eventos if e.tipo == tipo and e.pedido_id}

    return {
        "conversaciones": len(conversaciones),
        "cotizaciones": len({e.conversacion_id for e in eventos
                             if e.tipo == TipoEvento.COTIZACION_GENERADA and e.conversacion_id}),
        "pedidos": len(_pedidos_con(TipoEvento.PEDIDO_CREADO)),
        "pagos_confirmados": len(_pedidos_con(TipoEvento.PAGO_CONFIRMADO)),
        "ventas": len(_pedidos_con(TipoEvento.VENTA_CONFIRMADA)),
        "despachos": len(_pedidos_con(TipoEvento.DESPACHO_LIBERADO)),
    }


def calcular_atribucion_agregada(almacen: AlmacenEventos, desde: datetime | None,
                                 hasta: datetime | None) -> dict:
    atribuciones = almacen.listar_atribuciones(desde=desde, hasta=hasta, limite=50_000)
    por_tipo: dict[str, float] = {t.value: 0.0 for t in TipoAtribucion}
    for a in atribuciones:
        por_tipo[a.tipo.value] = round(por_tipo[a.tipo.value] + a.monto, 2)
    por_tipo = {k: v for k, v in por_tipo.items() if v > 0}
    return {"total": round(sum(por_tipo.values()), 2), "por_tipo": por_tipo}


def calcular_cross_sell(almacen: AlmacenEventos, desde: datetime | None,
                        hasta: datetime | None) -> dict:
    eventos = almacen.consultar(
        desde=desde, hasta=hasta,
        tipos=[TipoEvento.CROSS_SELL_OFRECIDO, TipoEvento.CARRITO_ACTUALIZADO],
        limite=50_000,
    )
    ofrecidas_por_conv: dict[str, set[str]] = {}
    ofrecidas_por_ref: dict[str, int] = {}
    for e in eventos:
        if e.tipo != TipoEvento.CROSS_SELL_OFRECIDO:
            continue
        refs = {o.get("referencia") for o in (e.metadata.get("ofrecidos") or []) if o.get("referencia")}
        ofrecidas_por_conv.setdefault(e.conversacion_id, set()).update(refs)
        for r in refs:
            ofrecidas_por_ref[r] = ofrecidas_por_ref.get(r, 0) + 1

    aceptadas_por_ref: dict[str, int] = {}
    for e in eventos:
        if e.tipo != TipoEvento.CARRITO_ACTUALIZADO or e.metadata.get("accion") != "agregar":
            continue
        ref = e.metadata.get("referencia")
        if ref and ref in ofrecidas_por_conv.get(e.conversacion_id, set()):
            aceptadas_por_ref[ref] = aceptadas_por_ref.get(ref, 0) + 1

    ofrecidas = sum(ofrecidas_por_ref.values())
    aceptadas = sum(aceptadas_por_ref.values())
    valor_incremental = sum(
        a.monto for a in almacen.listar_atribuciones(desde=desde, hasta=hasta, limite=50_000)
        if a.tipo == TipoAtribucion.CROSS_SELL_IA
    )
    return {
        "ofrecidas": ofrecidas,
        "aceptadas": aceptadas,
        "conversion": round(aceptadas / ofrecidas, 4) if ofrecidas else 0.0,
        "valor_incremental": round(valor_incremental, 2),
        "top_ofrecidas": sorted(ofrecidas_por_ref.items(), key=lambda kv: -kv[1])[:10],
    }


def calcular_serie_diaria(almacen: AlmacenEventos, desde: datetime | None,
                          hasta: datetime | None) -> list[dict]:
    """Serie por día del canal: monto vendido (de las atribuciones), pedidos
    creados y conversaciones iniciadas. Alimenta la gráfica de tendencia del
    dashboard.

    Rellena los días sin actividad con ceros entre el primer y el último día
    con datos (o el rango pedido, si se dio), para que la línea no tenga
    huecos. Misma estrategia de "leer el rango y agregar en Python" que el
    resto de este módulo — ver la nota de rendimiento arriba."""
    eventos = almacen.consultar(
        desde=desde, hasta=hasta,
        tipos=[TipoEvento.CONVERSACION_INICIADA, TipoEvento.PEDIDO_CREADO],
        limite=50_000,
    )
    atribuciones = almacen.listar_atribuciones(desde=desde, hasta=hasta, limite=50_000)

    monto: dict[str, float] = {}
    pedidos: dict[str, set[str]] = {}
    convs: dict[str, set[str]] = {}

    for a in atribuciones:
        d = a.creada_en.date().isoformat()
        monto[d] = round(monto.get(d, 0.0) + a.monto, 2)
    for e in eventos:
        d = e.ocurrido_en.date().isoformat()
        if e.tipo == TipoEvento.PEDIDO_CREADO and e.pedido_id:
            pedidos.setdefault(d, set()).add(e.pedido_id)
        elif e.tipo == TipoEvento.CONVERSACION_INICIADA and e.conversacion_id:
            convs.setdefault(d, set()).add(e.conversacion_id)

    con_datos = set(monto) | set(pedidos) | set(convs)
    if not con_datos and not (desde and hasta):
        return []

    inicio = desde.date() if desde else datetime.fromisoformat(min(con_datos)).date()
    fin = hasta.date() if hasta else datetime.fromisoformat(max(con_datos)).date()

    salida = []
    dia = inicio
    while dia <= fin:
        d = dia.isoformat()
        salida.append({
            "fecha": d,
            "ventas_monto": monto.get(d, 0.0),
            "pedidos": len(pedidos.get(d, ())),
            "conversaciones": len(convs.get(d, ())),
        })
        dia += timedelta(days=1)
    return salida


def listar_conversaciones(almacen: AlmacenEventos, desde: datetime | None,
                          hasta: datetime | None, limite: int = 200) -> list[dict]:
    eventos = almacen.consultar(desde=desde, hasta=hasta, limite=50_000)
    agrupado = agrupar_por_conversacion(eventos)

    salida = []
    for conv_id, evs in agrupado.items():
        tipos = {e.tipo for e in evs}
        pedidos = sorted({e.pedido_id for e in evs if e.pedido_id})
        salida.append({
            "conversacion_id": conv_id,
            "telefono": next((e.telefono for e in evs if e.telefono), ""),
            "canal": next((e.canal for e in evs if e.canal), ""),
            "cliente_id": next((e.cliente_id for e in evs if e.cliente_id), ""),
            "iniciada_en": evs[0].ocurrido_en.isoformat(),
            "ultimo_evento_en": evs[-1].ocurrido_en.isoformat(),
            "tiene_pedido": TipoEvento.PEDIDO_CREADO in tipos,
            "tiene_venta": TipoEvento.VENTA_CONFIRMADA in tipos,
            "escalada": TipoEvento.ESCALAMIENTO_HUMANO in tipos,
            "pedidos": pedidos,
        })
    salida.sort(key=lambda c: c["ultimo_evento_en"], reverse=True)
    return salida[:limite]


def detalle_conversacion(almacen: AlmacenEventos, conversacion_id: str) -> dict | None:
    eventos = almacen.listar_por_conversacion(conversacion_id)
    if not eventos:
        return None

    pedidos_ids = sorted({e.pedido_id for e in eventos if e.pedido_id})
    todos = list(eventos)
    for pedido_id in pedidos_ids:
        todos.extend(almacen.listar_por_pedido(pedido_id))
    # Un evento con pedido_id puede salir tanto de listar_por_conversacion
    # (si tenía conversacion_id) como de listar_por_pedido — se deduplica por id.
    todos = sorted({e.evento_id: e for e in todos}.values(), key=lambda e: e.ocurrido_en)

    atribuciones = [
        a for pedido_id in pedidos_ids
        for a in almacen.listar_atribuciones_por_pedido(pedido_id)
    ]

    return {
        "conversacion_id": conversacion_id,
        "cliente_id": next((e.cliente_id for e in todos if e.cliente_id), ""),
        "telefono": next((e.telefono for e in todos if e.telefono), ""),
        "canal": next((e.canal for e in todos if e.canal), ""),
        "pedidos": pedidos_ids,
        "eventos": [
            {
                "evento_id": e.evento_id,
                "tipo": e.tipo.value,
                "ocurrido_en": e.ocurrido_en.isoformat(),
                "actor": e.actor,
                "pedido_id": e.pedido_id,
                "metadata": e.metadata,
            }
            for e in todos
        ],
        "atribuciones": [
            {"tipo": a.tipo.value, "monto": a.monto, "motivo": a.motivo, "pedido_id": a.pedido_id}
            for a in atribuciones
        ],
    }


def detalle_cliente(backend, cliente_id: str) -> dict | None:
    """Historial comercial de un cliente. No toca eventos: sale directo del
    backend (clientes + pedidos), igual que los endpoints /admin/* actuales."""
    cliente = next(
        (c for c in backend.listar_clientes() if c.id_cliente == cliente_id), None
    )
    if not cliente:
        return None

    pedidos = backend.listar_pedidos(cliente.telefono)
    conteo: dict[str, int] = {}
    for p in pedidos:
        for l in p.lineas:
            conteo[l.default_code] = conteo.get(l.default_code, 0) + l.qty
    habituales = sorted(conteo.items(), key=lambda kv: -kv[1])[:5]

    return {
        "cliente_id": cliente.id_cliente,
        "nombre": cliente.nombre,
        "telefono": cliente.telefono,
        "canal": cliente.canal,
        "tipo": cliente.tipo.value if cliente.tipo else "",
        "total_pedidos": len(pedidos),
        "valor_total": round(sum(p.total for p in pedidos), 2),
        "productos_habituales": [{"referencia": r, "veces": n} for r, n in habituales],
        "ultimo_pedido_en": (
            max(p.creado_en for p in pedidos).isoformat() if pedidos else None
        ),
    }
