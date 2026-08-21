"""Fase 8: ventana de 24 h de WhatsApp Business."""

from datetime import timedelta

from ..canales.ventana import armar_mensaje_saliente, dentro_de_ventana_24h
from ..modelos import Cliente, ahora


def test_sin_contacto_previo_esta_fuera_de_ventana():
    cliente = Cliente()
    assert dentro_de_ventana_24h(cliente) is False


def test_contacto_reciente_esta_dentro_de_ventana():
    cliente = Cliente(ultimo_contacto=ahora() - timedelta(hours=2))
    assert dentro_de_ventana_24h(cliente) is True


def test_contacto_viejo_esta_fuera_de_ventana():
    cliente = Cliente(ultimo_contacto=ahora() - timedelta(hours=30))
    assert dentro_de_ventana_24h(cliente) is False


def test_whatsapp_fuera_de_ventana_usa_plantilla():
    cliente = Cliente(ultimo_contacto=ahora() - timedelta(hours=30))
    msg = armar_mensaje_saliente(
        cliente, "whatsapp", "573001112233", "Su pedido va en camino",
        plantilla="aviso_envio", plantilla_params=["PED-001"],
    )
    assert msg.tipo == "plantilla"
    assert msg.plantilla == "aviso_envio"


def test_whatsapp_dentro_de_ventana_usa_texto_libre():
    cliente = Cliente(ultimo_contacto=ahora() - timedelta(hours=1))
    msg = armar_mensaje_saliente(
        cliente, "whatsapp", "573001112233", "Su pedido va en camino",
        plantilla="aviso_envio",
    )
    assert msg.tipo == "texto"


def test_telegram_siempre_texto_libre():
    cliente = Cliente(ultimo_contacto=ahora() - timedelta(hours=48))
    msg = armar_mensaje_saliente(cliente, "telegram", "1", "hola", plantilla="algo")
    assert msg.tipo == "texto"
