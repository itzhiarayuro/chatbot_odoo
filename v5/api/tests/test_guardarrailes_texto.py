"""Los correctores deterministas de main.py, contra las respuestas reales
que dieron problemas en producción.

Los tres existen porque el modelo (gratis, sin garantías de fidelidad) miente
sobre estado crítico. Pero comparaban frases contra `texto.lower()` a secas, y
los proveedores gratuitos escriben español SIN tildes muy a menudo: "su pedido
esta confirmado" no coincidía con "está confirmado" y pasaba derecho.
"""

import pytest

from api.main import (
    _corregir_pedido_no_registrado,
    _corregir_reenvio_codigo_no_enviado,
    _quitar_urls_inventadas,
)


# --- pedido que nunca se registró -----------------------------------------

@pytest.mark.parametrize("texto", [
    "Listo, ya registré su pedido",
    "Listo, ya registre su pedido",        # sin tilde
    "Perfecto, su pedido quedó registrado",
    "Perfecto, su pedido quedo registrado",  # sin tilde
    "Quedo apartado su pedido",              # sin tilde
    "Vamos a registrar el pedido ahora",
])
def test_afirmar_pedido_registrado_sin_comprobante_se_corrige(texto):
    assert _corregir_pedido_no_registrado(texto, avisos=[]) != texto


def test_con_comprobante_real_no_se_toca():
    class Aviso:
        tipo = "documento"
    texto = "Listo, ya registré su pedido"
    assert _corregir_pedido_no_registrado(texto, avisos=[Aviso()]) == texto


# --- reenvío de código 2FA -------------------------------------------------

def test_afirmar_codigo_nuevo_sin_reenviar_se_corrige():
    texto = "Le acabo de generar otro código, revíselo."
    assert _corregir_reenvio_codigo_no_enviado(texto, herramientas_usadas=[]) != texto


def test_verificar_codigo_no_es_reenviar():
    """El falso positivo que dejó a un cliente en bucle: el bot estaba
    VERIFICANDO el código que el cliente mandó, no ofreciendo uno nuevo."""
    texto = "Ese código no me coincide. ¿Quiere que le genere un código nuevo?"
    assert _corregir_reenvio_codigo_no_enviado(
        texto, herramientas_usadas=["verificar_codigo_2fa"]
    ) == texto


def test_reenvio_real_no_se_toca():
    texto = "Le envié el código nuevo al correo."
    assert _corregir_reenvio_codigo_no_enviado(
        texto, herramientas_usadas=["reenviar_codigo_2fa"]
    ) == texto


def test_reenviar_la_factura_no_dispara_el_guardarrail():
    texto = "Con gusto le reenvío la factura por acá."
    assert _corregir_reenvio_codigo_no_enviado(texto, herramientas_usadas=[]) == texto


# --- URLs inventadas -------------------------------------------------------

@pytest.mark.parametrize("url", [
    "https://pay.example.com/PED-000001",
    "https://estafa.com/pagar?ref=checkout.wompi.co",   # el dominio bueno, en el path
    "https://checkout.wompi.co.attacker.net/pay",       # sufijo, no subdominio
    "https://google.com.malo.io/x",
    "https://bit.ly-falso.com/abc",
])
def test_urls_de_phishing_se_eliminan(url):
    assert url not in _quitar_urls_inventadas(f"Pague aquí: {url}")


@pytest.mark.parametrize("url", [
    "https://checkout.wompi.co/p/?public-key=pub_test_x&reference=PED-000001",
    "https://bit.ly/politica-dat-per-dispartes",
    "https://www.google.com/maps?q=4.6,-74.1",
])
def test_urls_legitimas_sobreviven(url):
    assert url in _quitar_urls_inventadas(f"Acá va: {url}")
