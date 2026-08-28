"""Backstop determinista: el modelo no debe poder inventar links en su texto.

Bug reportado: el cliente pidió el link de pago y el bot le respondió con
"pay.example.com/PED-000001" — una URL de juguete que no existe en ningún
lugar del código. El link real de pago/factura se manda por un canal aparte
(documento vía notificador), nunca escrito a mano por el modelo en el texto
del chat; cuando el modelo "completa" ese hueco, inventa un dominio."""

from ..main import _quitar_urls_inventadas


def test_quita_url_inventada_que_no_es_de_ningun_dominio_real():
    texto = "Claro, puede pagar aquí: https://pay.example.com/PED-000001"
    corregido = _quitar_urls_inventadas(texto)
    assert "pay.example.com" not in corregido


def test_no_toca_el_link_real_de_wompi():
    texto = "Pague por este link: https://checkout.wompi.co/p/?ref=PED-1&amount-in-cents=100"
    corregido = _quitar_urls_inventadas(texto)
    assert "checkout.wompi.co" in corregido


def test_no_toca_el_link_de_politica_de_datos():
    texto = "Conozca la política aquí: https://bit.ly/politica-dat-per-dispartes"
    corregido = _quitar_urls_inventadas(texto)
    assert "bit.ly" in corregido


def test_no_toca_el_link_de_google_maps():
    texto = "Confirme el pin: https://www.google.com/maps/search/?api=1&query=Cra+1"
    corregido = _quitar_urls_inventadas(texto)
    assert "google.com" in corregido


def test_no_toca_texto_sin_urls():
    texto = "Su pedido PED-000001 quedó registrado por $125.650."
    assert _quitar_urls_inventadas(texto) == texto


def test_quita_varios_dominios_inventados_a_la_vez():
    texto = (
        "Puede pagar en https://pagos-fake.com/x o en "
        "http://wompi-falso.net/y, como prefiera."
    )
    corregido = _quitar_urls_inventadas(texto)
    assert "pagos-fake.com" not in corregido
    assert "wompi-falso.net" not in corregido
