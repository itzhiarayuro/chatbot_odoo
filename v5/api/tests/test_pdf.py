"""Prueba que el PDF se genera y es un PDF válido."""

import pytest

from ..config import Config
from ..documentos.generador import cotizacion, comprobante_pedido, factura
from ..modelos import LineaPedido, Pedido


LINEAS_DEMO = [
    LineaPedido(default_code="BAL-D", name="Balata delantera", qty=2, precio_unitario=45_000),
    LineaPedido(default_code="BUJ-NGK", name="Bujía NGK", qty=4, precio_unitario=18_500),
]


@pytest.fixture
def pedido_test() -> Pedido:
    return Pedido(
        pedido_id="PED-000001",
        telefono="3001234567",
        canal="telegram",
        destino="3001234567",
        cliente="María García",
        direccion_entrega="Cra 45 #12-30, Bogotá",
        lineas=LINEAS_DEMO,
    )


def _es_pdf(datos: bytes) -> bool:
    return datos[:4] == b"%PDF"


def test_cotizacion_genera_pdf(config):
    pdf, nombre = cotizacion(
        config, "COT-000001", "Carlos López", "3009876543", LINEAS_DEMO
    )
    assert _es_pdf(pdf), f"Primeros bytes: {pdf[:8]}"
    assert nombre.endswith(".pdf")
    assert len(pdf) > 500


def test_comprobante_genera_pdf(config, pedido_test):
    pdf, nombre = comprobante_pedido(config, pedido_test)
    assert _es_pdf(pdf)
    assert nombre.endswith(".pdf")
    assert len(pdf) > 500


def test_factura_genera_pdf(config, pedido_test):
    pdf, nombre = factura(config, pedido_test, "FAC-000001")
    assert _es_pdf(pdf)
    assert nombre.endswith(".pdf")
    assert len(pdf) > 500


def test_cotizacion_con_muchas_lineas(config):
    lineas_largas = [
        LineaPedido(
            default_code=f"REF-{i:03d}",
            name=f"Producto de prueba número {i} con nombre largo",
            qty=i + 1,
            precio_unitario=10_000 + i * 1_000,
        )
        for i in range(40)  # más que una página
    ]
    pdf, _ = cotizacion(config, "COT-000002", "Cliente Largo", "3001234567", lineas_largas)
    assert _es_pdf(pdf)
    assert len(pdf) > 1000  # debería ser multi-página → más grande
