"""Bug reportado en vivo: "la referencia ya ha sido usada" en Wompi.

Causa real: `generar_link` mandaba `pedido_id` (PED-000001, PED-000002…) tal
cual como `reference`. Wompi no deja reutilizar una `reference` JAMÁS — pero
`pedido_id` se reinicia con cada reset de demo (`/admin/reiniciar-
conversaciones`) o con el backend en memoria, así que el primer pedido de
cualquier demo nueva choca con un pago viejo que ya usó ese mismo número.
"""

import hashlib
import os

from fastapi.testclient import TestClient

from .. import main as main_module
from ..backends import fijar_backend
from ..backends.memoria import BackendMemoria
from ..config import Config
from ..modelos import EstadoPedido, LineaPedido, Pedido, ahora
from ..pagos.wompi import generar_link, pedido_id_desde_referencia, referencia_unica

SECRETO_EVENTOS = "secreto-de-prueba"


def test_referencia_unica_incluye_el_pedido_id_pero_nunca_se_repite():
    r1 = referencia_unica("PED-000001")
    r2 = referencia_unica("PED-000001")
    assert r1 != r2
    assert r1.startswith("PED-000001-")
    assert r2.startswith("PED-000001-")


def test_pedido_id_desde_referencia_recupera_el_original():
    referencia = referencia_unica("PED-000042")
    assert pedido_id_desde_referencia(referencia) == "PED-000042"


def test_referencia_vieja_sin_sufijo_pasa_intacta():
    """Compatibilidad: un link generado ANTES de este fix no debe romperse
    si su webhook llega después del deploy."""
    assert pedido_id_desde_referencia("PED-000001") == "PED-000001"


def test_generar_link_con_el_mismo_pedido_id_dos_veces_da_referencias_distintas():
    """Simula exactamente el bug reportado: dos "primeros pedidos" con el
    mismo pedido_id (por un reset de demo entre medias) no deben producir
    la misma reference — Wompi los rechazaría por reference duplicada."""
    config = Config()
    config.wompi_public_key = "pub_test_x"
    config.wompi_integrity_secret = "secreto"
    config.wompi_checkout_url = "https://checkout.wompi.co/p/"

    link_1 = generar_link(config, referencia_unica("PED-000001"), 100_000)
    link_2 = generar_link(config, referencia_unica("PED-000001"), 100_000)
    assert link_1 != link_2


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


def test_webhook_encuentra_el_pedido_con_referencia_sufijada():
    """El webhook real de Wompi llega con la referencia CON sufijo (la que de
    verdad se le mandó al checkout) — debe ubicar igual el pedido real."""
    os.environ["WOMPI_EVENTS_SECRET"] = SECRETO_EVENTOS
    backend = BackendMemoria()
    backend.guardar_pedido(Pedido(
        pedido_id="PED-000001", telefono="300", canal="telegram", destino="1",
        lineas=[LineaPedido(default_code="X1", name="Balata", qty=1, precio_unitario=100_000)],
        estado=EstadoPedido.PENDIENTE_PAGO, creado_en=ahora(),
    ))
    fijar_backend(backend)
    main_module._config = Config()
    main_module._buffer_lock = None
    client = TestClient(main_module.app)

    referencia_real = referencia_unica("PED-000001")
    r = client.post("/pagos/webhook", json=_evento_wompi(referencia_real, 10_000_000, "tx-1"))

    assert r.status_code == 200
    assert r.json()["procesado"] is True
    assert backend.obtener_pedido("PED-000001").estado in (
        EstadoPedido.PAGADO, EstadoPedido.FACTURADO,
    )
