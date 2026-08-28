"""Backstop determinista: si el modelo alucina "pedido confirmado/despachado"
sin que el pago real esté aprobado, la respuesta se corrige antes de salir.

Bug reportado: cliente escribió "ya pagué" + su código 2FA (sin webhook de
Wompi ni comprobante real), y el modelo le contestó "el pedido está
confirmado y en ruta" — el pedido seguía PENDIENTE_PAGO en el backend.

El mensaje de corrección se adapta al medio de pago: con Wompi el cobro se
confirma solo por el link, así que NUNCA se le pide una foto de comprobante
al cliente (confunde, sobre todo a quien no maneja bien la tecnología)."""

import pytest

from .. import main as main_module
from ..backends.memoria import BackendMemoria
from ..config import Config
from ..main import _corregir_afirmacion_falsa_de_pago
from ..modelos import EstadoPedido, Pedido


def _pedido(estado: EstadoPedido, telefono: str = "3000000000") -> Pedido:
    return Pedido(pedido_id="PED-000001", telefono=telefono, estado=estado)


@pytest.fixture
def config_original():
    previo = getattr(main_module, "_config", None)
    yield
    if previo is not None:
        main_module._config = previo


def _fijar_pago(modo: str):
    cfg = Config()
    cfg.pago = modo
    main_module._config = cfg


def test_corrige_confirmacion_falsa_en_modo_wompi(config_original):
    _fijar_pago("wompi")
    backend = BackendMemoria()
    backend.guardar_pedido(_pedido(EstadoPedido.PENDIENTE_PAGO))

    texto = (
        "Todo listo, el pedido está confirmado y en ruta. Le envío la "
        "factura en PDF y el número de guía en breve."
    )
    corregido = _corregir_afirmacion_falsa_de_pago(texto, backend, "3000000000")

    assert "PED-000001" in corregido
    assert "en ruta" not in corregido
    # Con Wompi NUNCA se le pide foto ni se le habla de "comprobante".
    assert "foto" not in corregido.lower()
    assert "comprobante" not in corregido.lower()
    assert "link" in corregido.lower()


def test_corrige_confirmacion_falsa_en_modo_comprobante(config_original):
    _fijar_pago("comprobante")
    backend = BackendMemoria()
    backend.guardar_pedido(_pedido(EstadoPedido.PENDIENTE_PAGO))

    texto = "Todo listo, el pedido está confirmado y en ruta."
    corregido = _corregir_afirmacion_falsa_de_pago(texto, backend, "3000000000")

    assert "PED-000001" in corregido
    assert "en ruta" not in corregido
    # Aquí sí aplica: el cliente paga y manda la foto del comprobante.
    assert "foto" in corregido.lower()


def test_no_toca_el_texto_si_el_pedido_ya_esta_pagado(config_original):
    _fijar_pago("wompi")
    backend = BackendMemoria()
    backend.guardar_pedido(_pedido(EstadoPedido.PAGADO))

    texto = "Todo listo, el pedido está confirmado y en ruta."
    corregido = _corregir_afirmacion_falsa_de_pago(texto, backend, "3000000000")

    assert corregido == texto


def test_no_toca_el_texto_si_no_menciona_confirmacion(config_original):
    _fijar_pago("wompi")
    backend = BackendMemoria()
    backend.guardar_pedido(_pedido(EstadoPedido.PENDIENTE_PAGO))

    texto = "¿Le envío la cotización en PDF o preparamos el pedido para pago?"
    corregido = _corregir_afirmacion_falsa_de_pago(texto, backend, "3000000000")

    assert corregido == texto


def test_sin_pedidos_no_corrige_nada(config_original):
    _fijar_pago("wompi")
    backend = BackendMemoria()
    texto = "Todo listo, el pedido está confirmado y en ruta."
    corregido = _corregir_afirmacion_falsa_de_pago(texto, backend, "3000000000")
    assert corregido == texto
