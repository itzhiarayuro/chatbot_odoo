"""Fase 7: pagos parciales acumulados vía webhook de Wompi hasta completar
el total del pedido."""

import hashlib
import os

from fastapi.testclient import TestClient

from .. import main as main_module
from ..backends import fijar_backend
from ..backends.memoria import BackendMemoria
from ..config import Config
from ..modelos import EstadoPedido, LineaPedido, Pedido, ahora

SECRETO_EVENTOS = "secreto-de-prueba"


def _evento_wompi(referencia: str, monto_centavos: int, evento_id: str) -> dict:
    timestamp = 1_700_000_000
    tx = {
        "id": evento_id, "status": "APPROVED",
        "amount_in_cents": monto_centavos, "reference": referencia,
    }
    props = ["transaction.id", "transaction.status", "transaction.amount_in_cents"]
    cadena = tx["id"] + tx["status"] + str(tx["amount_in_cents"]) + str(timestamp) + SECRETO_EVENTOS
    checksum = hashlib.sha256(cadena.encode()).hexdigest()
    return {
        "data": {"transaction": tx},
        "timestamp": timestamp,
        "signature": {"properties": props, "checksum": checksum},
    }


def _cliente_de_prueba(pedido: Pedido):
    os.environ["WOMPI_EVENTS_SECRET"] = SECRETO_EVENTOS
    backend = BackendMemoria()
    backend.guardar_pedido(pedido)
    fijar_backend(backend)
    main_module._config = Config()
    main_module._buffer_lock = None
    client = TestClient(main_module.app)
    return client, backend


def _pedido_de(total_lineas_qty=2, precio=200_000):
    return Pedido(
        pedido_id="PED-WEB-1", telefono="300", canal="telegram", destino="1",
        lineas=[LineaPedido(default_code="X1", name="Balata", qty=total_lineas_qty,
                            precio_unitario=precio)],
        estado=EstadoPedido.PENDIENTE_PAGO, creado_en=ahora(),
    )


def test_dos_abonos_que_suman_el_total_liberan_el_pedido():
    pedido = _pedido_de()  # total = 400_000
    client, backend = _cliente_de_prueba(pedido)

    r1 = client.post("/pagos/webhook", json=_evento_wompi("PED-WEB-1", 25_000_000, "tx-1"))
    assert r1.json()["completo"] is False
    assert backend.obtener_pedido("PED-WEB-1").estado == EstadoPedido.PENDIENTE_PAGO

    r2 = client.post("/pagos/webhook", json=_evento_wompi("PED-WEB-1", 15_000_000, "tx-2"))
    assert r2.json()["completo"] is True
    assert backend.obtener_pedido("PED-WEB-1").estado == EstadoPedido.FACTURADO


def test_un_solo_abono_parcial_no_libera():
    pedido = _pedido_de()  # total = 400_000
    client, backend = _cliente_de_prueba(pedido)

    client.post("/pagos/webhook", json=_evento_wompi("PED-WEB-1", 10_000_000, "tx-1"))
    actualizado = backend.obtener_pedido("PED-WEB-1")
    assert actualizado.estado == EstadoPedido.PENDIENTE_PAGO
    assert actualizado.saldo_pendiente == 300_000


def test_webhook_duplicado_no_suma_dos_veces():
    pedido = _pedido_de()
    client, backend = _cliente_de_prueba(pedido)

    evento = _evento_wompi("PED-WEB-1", 10_000_000, "tx-repetido")
    client.post("/pagos/webhook", json=evento)
    client.post("/pagos/webhook", json=evento)  # reintento de Wompi

    actualizado = backend.obtener_pedido("PED-WEB-1")
    assert actualizado.total_pagado_confirmado == 100_000  # no 200_000


def test_sobrepago_procesa_pero_marca_excedente():
    """Un abono mayor al total cierra el pedido (queda cubierto) pero el
    excedente no se traga en silencio: el pedido queda FACTURADO y el saldo
    pendiente es 0 (no negativo)."""
    pedido = _pedido_de()  # total = 400_000
    client, backend = _cliente_de_prueba(pedido)

    # Paga 500_000 de una: 100_000 de más.
    r = client.post("/pagos/webhook", json=_evento_wompi("PED-WEB-1", 50_000_000, "tx-over"))
    assert r.json()["completo"] is True
    actualizado = backend.obtener_pedido("PED-WEB-1")
    assert actualizado.estado == EstadoPedido.FACTURADO
    assert actualizado.saldo_pendiente == 0  # nunca negativo
    assert actualizado.total_pagado_confirmado == 500_000
