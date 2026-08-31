"""Demo de extremo a extremo sin Telegram, sin Sheets y sin llaves de IA.

Corre desde la raíz de v4/:
    MODO_SIMULADO=true python -m api.demo_local

Simula un cliente que pregunta, arma el carrito, confirma, "paga" y ve
el pedido llegar. El reloj se comprime a segundos para que quepa en pantalla.
"""

from __future__ import annotations

import asyncio
import os
import time
from datetime import timedelta

os.environ["MODO_SIMULADO"] = "true"
os.environ["PAGO_AUTOVALIDAR"] = "true"
os.environ["DEMO_MINUTOS_ENTREGA"] = "0.2"  # ~12 segundos de reloj comprimido


from .backends import construir_backend, obtener_backend
from .backends.memoria import BackendMemoria
from .ciclo import pedido_pendiente_de_pago, procesar_pago
from .config import Config
from .flujo import interpretar_si_no
from .herramientas import todas as todas_las_herramientas
from .herramientas.carrito import EntradaCarrito, _carrito as fn_carrito
from .herramientas.envios import EntradaConfirmarEntrega, _confirmar_entrega as fn_confirmar
from .herramientas.pedidos import EntradaRegistrarPedido, _registrar_pedido as fn_pedido
from .herramientas.registro import Contexto
from .ia.agente import Agente, MemoriaConversaciones
from .ia.persona import construir_sistema
from .ia.rotador import Rotador
from .logistica.simulador import avanzar
from .modelos import Cliente, EstadoEnvio, ahora

RESET = "\033[0m"
BOLD = "\033[1m"
CYAN = "\033[36m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
RED = "\033[31m"


def _hdr(texto: str, color: str = CYAN) -> None:
    largo = 62
    print(f"\n{color}{BOLD}{'─' * largo}{RESET}")
    print(f"{color}{BOLD}  {texto}{RESET}")
    print(f"{color}{BOLD}{'─' * largo}{RESET}")


def _cli(texto: str) -> None:
    print(f"{YELLOW}👤 Cliente: {texto}{RESET}")


def _bot(texto: str) -> None:
    print(f"{GREEN}🤖 Andrés:  {texto}{RESET}")


def _sys(texto: str) -> None:
    print(f"{CYAN}⚙  Sistema: {texto}{RESET}")


# ---------------------------------------------------------------------------
# Demo sin IA (backend directo, útil sin llaves de proveedor)
# ---------------------------------------------------------------------------

def _demo_sin_ia(config: Config, backend: BackendMemoria) -> None:
    _hdr("DEMO DIRECTA (sin LLM)", GREEN)

    telefono = "3001234567"
    cliente = Cliente(telefono=telefono, nombre="Juan Prueba", canal="telegram")
    ctx = Contexto(config=config, backend=backend, cliente=cliente)

    # 1. Catálogo
    _hdr("1 — CATÁLOGO")
    productos = backend.listar_productos()
    for p in productos[:5]:
        print(f"   {p.default_code:12s}  {p.name:<35s}  {config.moneda}{p.list_price:>8,.0f}  stock:{p.stock_real}")

    p1 = next((p for p in productos if "balata" in p.name.lower()), productos[0])
    p2 = next((p for p in productos if "buj" in p.name.lower()), None)

    # 2. Carrito
    _hdr("2 — CARRITO")
    _cli(f"Quiero 2 {p1.name}")
    res = fn_carrito(EntradaCarrito(accion="agregar", default_code=p1.default_code, qty=2), ctx)
    _bot(res)

    if p2:
        _cli(f"Y 4 {p2.name}")
        res = fn_carrito(EntradaCarrito(accion="agregar", default_code=p2.default_code, qty=4), ctx)
        _bot(res)

    carrito = backend.leer_carrito(telefono)
    print(f"\n   Total en carrito: {config.moneda}{carrito.total:,.0f}")

    # 3. Pedido — registrar_pedido es un protocolo de dos pasos: la primera
    # llamada solo muestra el resumen (productos, cantidades, total) y NO
    # registra nada; hace falta un "sí" explícito sobre ese resumen exacto.
    _hdr("3 — PEDIDO Y COMPROBANTE")
    _cli("Listo, confirmo. Manden a Cra 45 #12-30")
    entrada_pedido = EntradaRegistrarPedido(direccion_entrega="Cra 45 #12-30, Bogotá")
    resumen = fn_pedido(entrada_pedido, ctx)
    _bot(str(resumen))

    _cli("Sí")
    ctx.ultima_entrada_afirmativa = True
    resultado = fn_pedido(entrada_pedido, ctx)
    ctx.ultima_entrada_afirmativa = False
    if isinstance(resultado, tuple):
        texto_res, mensajes_res = resultado
        _bot(texto_res)
        for m in mensajes_res:
            if m.tipo == "documento":
                _sys(f"PDF enviado al cliente: {m.archivo_nombre}")
    else:
        _bot(str(resultado))

    # 4. Pago y factura
    _hdr("4 — PAGO Y FACTURA")
    _cli("(Envía foto del comprobante de pago)")

    pedido = pedido_pendiente_de_pago(backend, telefono)
    if not pedido:
        print(f"{RED}No se encontró pedido pendiente.{RESET}")
        return

    loop = asyncio.new_event_loop()
    pedido_pagado, mensajes_pago = loop.run_until_complete(
        procesar_pago(config, backend, pedido, referencia="NEQUI-TEST-001", aprobado=True)
    )
    loop.close()

    for m in mensajes_pago:
        if m.tipo == "documento":
            _sys(f"Factura enviada: {m.archivo_nombre}")
            _bot(m.texto)
        else:
            _bot(m.texto)

    # 5. Logística simulada
    _hdr("5 — LOGÍSTICA (reloj comprimido)", GREEN)
    envio = backend.obtener_envio(pedido_pagado.pedido_id)
    if not envio:
        print(f"{RED}No se encontró el envío.{RESET}")
        return

    total_s = config.demo_minutos_entrega * 60
    _sys(f"Ventana de entrega: {total_s:.0f} s de reloj comprimido")

    pasos = [0.0, 0.12, 0.28, 0.78, 1.05]
    estados_notificados: set[EstadoEnvio] = set()
    for fraccion in pasos:
        envio.creado_en = ahora() - timedelta(seconds=total_s * fraccion)
        envio, aviso = avanzar(envio, config)
        backend.guardar_envio(envio)
        if aviso and envio.estado not in estados_notificados:
            estados_notificados.add(envio.estado)
            _bot(aviso)

    # 6. Confirmación de entrega
    _hdr("6 — CONFIRMACIÓN")
    _cli("Sí, lo recibí, todo bien")
    res2 = fn_confirmar(
        EntradaConfirmarEntrega(recibido=True, pedido_id=pedido_pagado.pedido_id),
        ctx,
    )
    if isinstance(res2, tuple):
        _bot(res2[0])
    else:
        _bot(str(res2))

    _hdr("✅  FIN DE LA DEMO", GREEN)
    print(f"\n   Ciclo completo. Pedido {pedido_pagado.pedido_id} cerrado.\n")


# ---------------------------------------------------------------------------
# Demo con IA real
# ---------------------------------------------------------------------------

async def _demo_con_ia(config: Config, backend: BackendMemoria) -> None:
    rotador = Rotador(config=config)
    memoria = MemoriaConversaciones(turnos_max=config.ia_turnos_memoria)
    herramientas = todas_las_herramientas()
    agente = Agente(rotador, herramientas, memoria, config)

    telefono = "3001234567"
    cliente = Cliente(telefono=telefono, nombre="Juan Demo", canal="telegram")

    guion = [
        "Hola, necesito balatas para mi Nissan Versa 2020",
        "Las delanteras. ¿También tienen aceite de motor?",
        "Bueno, deme 2 balatas delanteras. Mande a Cra 45 #12-30",
        "Sí confirmo, así está bien.",
        "¿Cuándo llega mi pedido?",
    ]

    _hdr("DEMO CON IA REAL")
    for mensaje in guion:
        _cli(mensaje)

        carrito = backend.leer_carrito(telefono)
        sistema = construir_sistema(config, cliente, carrito)
        ctx = Contexto(config=config, backend=backend, cliente=cliente)
        ctx.ultima_entrada_afirmativa = interpretar_si_no(mensaje) is True

        resultado = await agente.responder(
            identidad=telefono,
            texto_usuario=mensaje,
            sistema=sistema,
            contexto=ctx,
        )
        _bot(resultado.texto)
        if resultado.proveedor:
            _sys(f"({resultado.proveedor}, degradado={resultado.degradado})")
        if ctx.avisos:
            for aviso in ctx.avisos:
                _sys(f"→ {aviso.texto[:80]}")

        time.sleep(0.4)

    _hdr("✅  FIN DE LA DEMO CON IA")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    config = Config()
    construir_backend(config)
    backend = obtener_backend()

    proveedores = config.proveedores
    if proveedores:
        print(f"{GREEN}Proveedores disponibles: {[p.nombre for p in proveedores]}{RESET}")
        asyncio.run(_demo_con_ia(config, backend))
    else:
        print(f"{YELLOW}Sin llaves de IA → demo directa sin LLM.{RESET}")
        _demo_sin_ia(config, backend)


if __name__ == "__main__":
    main()
