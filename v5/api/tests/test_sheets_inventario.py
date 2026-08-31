"""Mapeo de columnas del export de Odoo al inventario (backend Sheets).

Todo esto es lógica pura (sin llamar a la API de Google), así que se prueba
directo sobre las funciones de mapeo.
"""

from ..backends.sheets import (
    ALIAS_STOCK,
    _indice_alias,
    _norm_encabezado,
    _num,
    producto_desde_fila,
)


def test_normaliza_tildes_y_mayusculas():
    assert _norm_encabezado("Categoría del Producto") == "categoria del producto"
    assert _norm_encabezado("  Código de Barras  ") == "codigo de barras"


def test_indice_alias_reconoce_columnas_de_odoo():
    """Encabezados tal cual los pidió el usuario: Nombre, Código de Barras,
    Marca, Referencia Interna, Precio de venta, Costo, Categoría del Producto."""
    cabecera_hoja = [
        "Nombre", "Código de Barras", "Marca", "Referencia Interna",
        "Precio de venta", "Costo", "Categoría del Producto", "Existencias",
    ]
    normalizada = {_norm_encabezado(c): c for c in cabecera_hoja}
    mapa = _indice_alias(normalizada)

    assert mapa["name"] == "Nombre"
    assert mapa["codigo_barras"] == "Código de Barras"
    assert mapa["marca"] == "Marca"
    assert mapa["default_code"] == "Referencia Interna"
    assert mapa["list_price"] == "Precio de venta"
    assert mapa["categoria"] == "Categoría del Producto"
    assert mapa["stock_real"] == "Existencias"
    # "Costo" no tiene alias definido: no debe colarse en ningún campo.
    assert "Costo" not in mapa.values()


def test_producto_desde_fila_export_odoo_real():
    cabecera_hoja = [
        "Nombre", "Código de Barras", "Marca", "Referencia Interna",
        "Precio de venta", "Costo", "Categoría del Producto", "Existencias",
    ]
    normalizada = {_norm_encabezado(c): c for c in cabecera_hoja}
    mapa = _indice_alias(normalizada)

    fila = {
        "Nombre": "Balata delantera Nissan Versa",
        "Código de Barras": "7701234567890",
        "Marca": "Nissan",
        "Referencia Interna": "BAL-NV-01",
        "Precio de venta": "320000",
        "Costo": "210000",
        "Categoría del Producto": "Frenos",
        "Existencias": "45",
    }
    p = producto_desde_fila(fila, mapa)
    assert p is not None
    assert p.default_code == "BAL-NV-01"
    assert p.name == "Balata delantera Nissan Versa"
    assert p.marca == "Nissan"
    assert p.categoria == "Frenos"
    assert p.list_price == 320000
    assert p.stock_real == 45
    assert p.codigo_barras == "7701234567890"


def test_producto_desde_fila_con_encabezados_canonicos():
    """Regresión: los alias canónicos con guion bajo (default_code, list_price,
    stock_real...) son los que el propio bot escribe al sincronizar stock. Si
    _indice_alias no normaliza el alias en el momento de comparar (guion bajo
    vs espacio), esta fila no calza con nada y el catálogo se lee vacío."""
    cabecera_hoja = [
        "default_code", "name", "list_price", "stock_real",
        "marca", "modelo", "categoria", "anio_desde", "anio_hasta",
        "imagen_url", "codigo_barras",
    ]
    normalizada = {_norm_encabezado(c): c for c in cabecera_hoja}
    mapa = _indice_alias(normalizada)
    assert mapa["default_code"] == "default_code"
    assert mapa["list_price"] == "list_price"
    assert mapa["stock_real"] == "stock_real"

    fila = {
        "default_code": "BAL-NV-01", "name": "Balata Versa", "list_price": "320",
        "stock_real": "45", "marca": "Nissan", "modelo": "Versa",
        "categoria": "Frenos", "anio_desde": "2012", "anio_hasta": "2019",
        "imagen_url": "https://x/img.jpg", "codigo_barras": "",
    }
    p = producto_desde_fila(fila, mapa)
    assert p is not None
    assert p.default_code == "BAL-NV-01"
    assert p.list_price == 320
    assert p.stock_real == 45


def test_producto_desde_fila_sin_referencia_no_se_incluye():
    mapa = _indice_alias({"nombre": "Nombre"})
    fila = {"Nombre": "Algo sin referencia"}
    assert producto_desde_fila(fila, mapa) is None


# --- _num: parseo de números con locale de la hoja -----------------------
#
# Bug real reportado en producción: un stock de 3113 unidades en la hoja se
# lee como "3.113" (Sheets sin valueRenderOption devuelve el texto ya
# formateado con el locale español/colombiano — punto de miles). Antes _num
# solo limpiaba comas, así que "3.113" se leía como el float 3.113 y quedaba
# truncado a 3 unidades ("Solo tengo 3 unidades" en vez de 3113).


def test_num_punto_como_separador_de_miles():
    assert _num("3.113") == 3113
    assert _num("1.234.567") == 1234567


def test_num_stock_real_con_punto_de_miles_no_se_trunca():
    cabecera_hoja = ["Referencia Interna", "Existencias"]
    normalizada = {_norm_encabezado(c): c for c in cabecera_hoja}
    mapa = _indice_alias(normalizada)
    fila = {"Referencia Interna": "S791002325R", "Existencias": "3.113"}
    p = producto_desde_fila(fila, mapa)
    assert p.stock_real == 3113  # no 3


def test_num_decimal_con_punto_no_se_confunde_con_miles():
    assert _num("85.5") == 85.5
    assert _num("294.4") == 294.4


def test_num_coma_como_separador_de_miles():
    assert _num("1,234.56") == 1234.56


def test_num_coma_decimal_estilo_colombiano():
    assert _num("1.234,56") == 1234.56
    assert _num("3,5") == 3.5


def test_num_sin_separadores():
    assert _num("3113") == 3113
    assert _num("") == 0.0
    assert _num(None) == 0.0


def test_alias_cubre_variantes_de_encabezado_de_stock():
    # Cada alias debe quedar estable al normalizarlo de nuevo (sin tildes,
    # minúsculas, espacios colapsados) para que la comparación funcione. Los
    # alias canónicos con guion bajo (p.ej. "default_code") normalizan a
    # espacio, y eso es intencional: así también reconocen el encabezado que
    # el propio bot escribe al sincronizar stock.
    for campo, alias in ALIAS_STOCK.items():
        for a in alias:
            normalizado = _norm_encabezado(a)
            assert normalizado == _norm_encabezado(normalizado), (
                f"alias inestable al normalizar: {campo}={a!r}"
            )
