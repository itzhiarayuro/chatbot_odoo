"""Bug de seguridad: /pagos/comprobante podía aprobar un pedido sin que Wompi
hubiera cobrado nada, si el negocio corre en modo wompi.

`_config.pago_autovalidar` es True por defecto, y el endpoint llamaba
procesar_pago(aprobado=pago_autovalidar) sin comprobar el medio de pago —
distinto del handler /chat, que sí frena la foto cuando pago == "wompi". Con
Wompi, la única verdad del pago es el webhook firmado; este endpoint debe
rechazar el intento de aprobar por "comprobante", sin importar el valor de
pago_autovalidar."""

from fastapi.testclient import TestClient

from .. import main as main_module
from ..backends import fijar_backend
from ..backends.memoria import BackendMemoria
from ..config import Config
from ..modelos import EstadoPedido, Pedido


def _cliente_de_prueba(pedido: Pedido, pago: str):
    backend = BackendMemoria()
    backend.guardar_pedido(pedido)
    fijar_backend(backend)
    cfg = Config()
    cfg.pago = pago
    cfg.pago_autovalidar = True  # el valor por defecto real — el peor caso
    cfg.modo_simulado = True  # solo para no pelear con el token en el test
    main_module._config = cfg
    main_module._buffer_lock = None
    client = TestClient(main_module.app)
    return client, backend


def _pedido():
    return Pedido(
        pedido_id="PED-000001", telefono="3000000000",
        estado=EstadoPedido.PENDIENTE_PAGO,
    )


def test_comprobante_no_aprueba_pedido_en_modo_wompi_aunque_autovalidar_este_en_true():
    client, backend = _cliente_de_prueba(_pedido(), pago="wompi")

    respuesta = client.post(
        "/pagos/comprobante",
        json={"telefono": "3000000000", "pedido_id": "PED-000001"},
        headers={"x-api-key": main_module._config.api_token or "x"},
    )

    assert respuesta.status_code == 200
    assert respuesta.json()["ok"] is False
    pedido = backend.obtener_pedido("PED-000001")
    assert pedido.estado == EstadoPedido.PENDIENTE_PAGO


def test_comprobante_sigue_aprobando_en_modo_comprobante():
    """El modo comprobante clásico (sin Wompi) no debe verse afectado por
    este freno — solo aplica cuando pago == "wompi"."""
    client, backend = _cliente_de_prueba(_pedido(), pago="comprobante")

    respuesta = client.post(
        "/pagos/comprobante",
        json={"telefono": "3000000000", "pedido_id": "PED-000001"},
        headers={"x-api-key": main_module._config.api_token or "x"},
    )

    assert respuesta.status_code == 200
    assert respuesta.json()["ok"] is True
    pedido = backend.obtener_pedido("PED-000001")
    assert pedido.estado in (EstadoPedido.PAGADO, EstadoPedido.FACTURADO)
