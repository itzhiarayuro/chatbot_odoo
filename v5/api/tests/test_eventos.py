"""Trazabilidad: los eventos nunca rompen el turno y la atribución reconstruye
de verdad de dónde vino una venta.
"""

from __future__ import annotations

import asyncio

import pytest

from ..ciclo import procesar_pago
from ..eventos.almacenes.base import AlmacenEventos
from ..eventos.almacenes.memoria import AlmacenMemoria
from ..eventos.modelos import Atribucion, Evento, TipoAtribucion, TipoEvento
from ..eventos.registro import RegistroEventos
from ..herramientas.carrito import EntradaCarrito, _carrito
from ..herramientas.catalogo import EntradaConsultarStock, _consultar_stock
from ..herramientas.pedidos import EntradaRegistrarPedido, _registrar_pedido
from ..herramientas.recomendaciones import EntradaRecomendaciones, _recomendar
from ..herramientas.registro import Contexto
from ..modelos import Cliente, EstadoPedido, LineaPedido, Pedido, Producto


class _AlmacenQueSiempreFalla(AlmacenEventos):
    """Simula Firestore caído: cualquier operación revienta."""

    nombre = "roto"

    def registrar(self, evento: Evento) -> None:
        raise RuntimeError("Firestore no responde")

    def guardar_atribucion(self, atribucion: Atribucion) -> None:
        raise RuntimeError("Firestore no responde")

    def listar_por_conversacion(self, conversacion_id: str) -> list[Evento]:
        raise RuntimeError("Firestore no responde")

    def listar_por_pedido(self, pedido_id: str) -> list[Evento]:
        raise RuntimeError("Firestore no responde")

    def consultar(self, **kwargs) -> list[Evento]:
        raise RuntimeError("Firestore no responde")

    def listar_atribuciones(self, **kwargs) -> list[Atribucion]:
        raise RuntimeError("Firestore no responde")

    def listar_atribuciones_por_pedido(self, pedido_id: str) -> list[Atribucion]:
        raise RuntimeError("Firestore no responde")


def test_registro_nunca_rompe_si_el_almacen_falla():
    """Sin loop corriendo (el caso de este test): se escribe en el acto, y si
    el almacén revienta, emitir() se traga el error en vez de propagarlo."""
    registro = RegistroEventos(_AlmacenQueSiempreFalla())
    registro.emitir(TipoEvento.PRODUCTO_BUSCADO, telefono="300", metadata={"q": "balatas"})
    registro.guardar_atribucion(
        Atribucion(pedido_id="PED-1", tipo=TipoAtribucion.DESCONOCIDA, monto=1000)
    )
    # Si llegamos hasta acá sin excepción, la garantía se cumple.


@pytest.mark.asyncio
async def test_registro_nunca_rompe_el_turno_con_loop_corriendo():
    """Con loop corriendo, el fallo ocurre en la tarea de fondo — tampoco debe
    propagarse ni tumbar quien llamó a emitir()."""
    registro = RegistroEventos(_AlmacenQueSiempreFalla())
    registro.emitir(TipoEvento.PRODUCTO_BUSCADO, telefono="300")
    await asyncio.sleep(0.05)  # deja correr la tarea de fondo que falla


def test_almacen_memoria_filtra_por_conversacion_y_pedido():
    almacen = AlmacenMemoria()
    almacen.registrar(Evento(tipo=TipoEvento.MENSAJE_RECIBIDO, conversacion_id="c1"))
    almacen.registrar(Evento(tipo=TipoEvento.MENSAJE_RECIBIDO, conversacion_id="c2"))
    almacen.registrar(Evento(tipo=TipoEvento.PEDIDO_CREADO, conversacion_id="c1", pedido_id="P1"))

    assert len(almacen.listar_por_conversacion("c1")) == 2
    assert len(almacen.listar_por_conversacion("c2")) == 1
    assert len(almacen.listar_por_pedido("P1")) == 1
    assert almacen.listar_por_pedido("inexistente") == []


@pytest.mark.asyncio
async def test_recorrido_completo_reconstruye_conversacion_y_atribuye(config, backend):
    """Búsqueda → cross-sell ofrecido y aceptado → carrito → pedido → pago →
    venta → atribución, con eventos aislados de cualquier otro test."""
    registro = RegistroEventos(AlmacenMemoria())
    telefono = "3009990000"

    backend.reemplazar_productos([
        Producto(default_code="PROD-A", name="Pastillas de freno", list_price=100_000.0,
                  stock_real=10, disponible=10),
        Producto(default_code="PROD-B", name="Discos de freno", list_price=50_000.0,
                  stock_real=10, disponible=10),
    ])
    # Compra propia anterior (establece "mios" para las recomendaciones) y una
    # compra AJENA que combinó A con B (establece la afinidad A -> B).
    backend.guardar_pedido(Pedido(
        pedido_id="PED-MIA-VIEJA", telefono=telefono, estado=EstadoPedido.PAGADO,
        lineas=[LineaPedido(default_code="PROD-A", name="Pastillas de freno", qty=1, precio_unitario=100_000.0)],
    ))
    backend.guardar_pedido(Pedido(
        pedido_id="PED-AJENO", telefono="OTRO-CLIENTE", estado=EstadoPedido.PAGADO,
        lineas=[
            LineaPedido(default_code="PROD-A", name="Pastillas de freno", qty=1, precio_unitario=100_000.0),
            LineaPedido(default_code="PROD-B", name="Discos de freno", qty=1, precio_unitario=50_000.0),
        ],
    ))

    cliente = Cliente(telefono=telefono, canal="telegram", id_cliente="CLI-TEST",
                       conversacion_id="conv-recorrido-1",
                       direccion="Cra 45 #12-30, Bogotá")
    # main.py guarda el cliente (con su conversacion_id) al final de cada
    # turno — la atribución lee ESTO, no los eventos, para saber a qué
    # conversación pertenece la venta (ver el porqué en atribucion.py).
    backend.guardar_cliente(cliente)
    ctx = Contexto(config=config, backend=backend, cliente=cliente, registro=registro)

    # Cada paso simula un turno de chat real: una llamada HTTP separada, con
    # tiempo real de por medio para que la escritura de eventos del turno
    # anterior (de mejor esfuerzo, en segundo plano) ya haya aterrizado.
    async def _turno():
        await asyncio.sleep(0.02)

    # 1. Búsqueda del producto que el cliente sí vino a pedir.
    _consultar_stock(EntradaConsultarStock(consulta="Pastillas de freno"), ctx)
    await _turno()

    # 2. El bot sugiere algo por afinidad (Discos, porque otros clientes lo
    # llevan junto con Pastillas) y el cliente lo acepta.
    salida_recomendacion = _recomendar(EntradaRecomendaciones(limite=3), ctx)
    assert "Discos de freno" in salida_recomendacion
    await _turno()

    # 3. Carrito: lo que pidió + lo que aceptó de la sugerencia.
    _carrito(EntradaCarrito(accion="agregar", default_code="PROD-A", qty=1), ctx)
    _carrito(EntradaCarrito(accion="agregar", default_code="PROD-B", qty=1), ctx)
    await _turno()

    # 4. Confirmar el pedido (protocolo de dos pasos, igual que en producción).
    entrada_pedido = EntradaRegistrarPedido()
    _registrar_pedido(entrada_pedido, ctx)
    ctx.ultima_entrada_afirmativa = True
    _registrar_pedido(entrada_pedido, ctx)
    ctx.ultima_entrada_afirmativa = False
    await _turno()

    pedido = next(
        p for p in backend.listar_pedidos(telefono) if p.pedido_id != "PED-MIA-VIEJA"
    )
    assert {l.default_code for l in pedido.lineas} == {"PROD-A", "PROD-B"}

    # 5. Pago aprobado -> factura -> despacho -> atribución, todo en un tiro
    # (sin correo en la ficha, no hay 2FA de por medio).
    await procesar_pago(config, backend, pedido, aprobado=True, registro=registro)
    await asyncio.sleep(0.05)  # deja correr las tareas de fondo del registro

    # --- reconstrucción de la conversación ---------------------------------
    eventos_conversacion = registro.almacen.listar_por_conversacion("conv-recorrido-1")
    tipos = [e.tipo for e in eventos_conversacion]
    assert TipoEvento.PRODUCTO_ENCONTRADO in tipos
    assert TipoEvento.CROSS_SELL_OFRECIDO in tipos
    assert tipos.count(TipoEvento.CARRITO_ACTUALIZADO) == 2
    assert TipoEvento.PEDIDO_CREADO in tipos

    # --- reconstrucción por pedido (pago no conoce la conversación, pero el
    # pedido_id es el hilo que los une) -------------------------------------
    eventos_pedido = registro.almacen.listar_por_pedido(pedido.pedido_id)
    tipos_pedido = {e.tipo for e in eventos_pedido}
    assert TipoEvento.PAGO_CONFIRMADO in tipos_pedido
    assert TipoEvento.VENTA_CONFIRMADA in tipos_pedido
    assert TipoEvento.FACTURA_EMITIDA in tipos_pedido

    # --- atribución: la parte que el cliente pidió es directa, la que aceptó
    # por sugerencia es cross-sell, y suman el total real del pedido ---------
    atribuciones = registro.almacen.listar_atribuciones()
    atribuciones = [a for a in atribuciones if a.pedido_id == pedido.pedido_id]
    por_tipo = {a.tipo: a.monto for a in atribuciones}

    assert TipoAtribucion.CROSS_SELL_IA in por_tipo
    assert por_tipo[TipoAtribucion.CROSS_SELL_IA] == pytest.approx(50_000.0)
    assert TipoAtribucion.VENTA_DIRECTA_IA in por_tipo
    assert sum(por_tipo.values()) == pytest.approx(pedido.total)
