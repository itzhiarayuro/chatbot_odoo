"""El link de pago tiene que llegarle intacto al cliente."""

from api.canales.formato_chat import escapar_html, para_canal

LINK = (
    "https://checkout.wompi.co/p/?public-key=pub_test_skTxXE5heocsnFZ8euKve48HxuqjGFYJ"
    "&currency=COP&amount-in-cents=652288185&reference=PED-000001-x5df1d96d3b"
)


def test_los_guiones_bajos_de_la_llave_sobreviven():
    salida = para_canal(f"Para pagar: {LINK}", "telegram")
    assert "pub_test_skTxXE5heocsnFZ8euKve48HxuqjGFYJ" in salida
    assert "pubtestsk" not in salida


def test_los_ampersands_de_la_url_van_escapados():
    salida = para_canal(f"Para pagar: {LINK}", "telegram")
    assert "&amp;currency=COP" in salida
    assert "&currency" not in salida.replace("&amp;currency", "")


def test_el_nombre_del_cliente_no_puede_inyectar_html():
    salida = para_canal("Hola <b>Juan</b> <script>alert(1)</script>", "telegram")
    assert "<b>" not in salida and "<script>" not in salida
    assert "&lt;b&gt;" in salida


def test_whatsapp_va_crudo():
    assert para_canal(f"Pague en {LINK}", "whatsapp") == f"Pague en {LINK}"


def test_escapar_html_es_idempotente_en_texto_sin_marcas():
    assert escapar_html("Su pedido PED-000001 quedó registrado") == (
        "Su pedido PED-000001 quedó registrado"
    )
