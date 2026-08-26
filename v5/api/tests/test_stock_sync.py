"""Prueba la mezcla de catálogo que usa el flush de /stock/sync.

El flush colapsa la ráfaga de webhooks de Odoo (uno por producto) en una sola
escritura. `_mezclar_catalogo` es la parte pura: une el catálogo actual con lo
pendiente, deduplicando por default_code. Aquí se prueba sin async ni Sheets.
"""

import asyncio

from fastapi.testclient import TestClient

from .. import main as main_module
from ..backends import fijar_backend
from ..backends.memoria import BackendMemoria
from ..config import Config
from ..main import _mezclar_catalogo, _texto_o_vacio, _texto_relacion
from ..modelos import Producto


def _p(code, stock, name="X", precio=0.0):
    return Producto(default_code=code, name=name, list_price=precio, stock_real=stock)


def test_pendiente_sobrescribe_al_actual():
    actuales = [_p("A", 5), _p("B", 10)]
    pendientes = {"A": _p("A", 99)}
    resultado = {p.default_code: p for p in _mezclar_catalogo(actuales, pendientes)}
    assert resultado["A"].stock_real == 99  # pendiente gana
    assert resultado["B"].stock_real == 10  # el que no vino queda intacto


def test_producto_nuevo_se_agrega():
    actuales = [_p("A", 5)]
    pendientes = {"C": _p("C", 3)}
    codes = {p.default_code for p in _mezclar_catalogo(actuales, pendientes)}
    assert codes == {"A", "C"}


def test_duplicados_en_el_actual_se_colapsan():
    # Simula la hoja con filas duplicadas (el bug que arreglamos): el mismo
    # default_code dos veces. La mezcla debe dejar una sola fila.
    actuales = [_p("A", 5), _p("A", 5), _p("B", 1)]
    resultado = _mezclar_catalogo(actuales, {})
    codes = [p.default_code for p in resultado]
    assert codes.count("A") == 1
    assert len(resultado) == 2


def test_buffer_vacio_devuelve_el_catalogo_tal_cual():
    actuales = [_p("A", 5), _p("B", 10)]
    resultado = _mezclar_catalogo(actuales, {})
    assert len(resultado) == 2


# --- Normalización de campos relacionales de Odoo (marca/categoría/barcode) --

def test_texto_o_vacio():
    assert _texto_o_vacio(False) == ""
    assert _texto_o_vacio(None) == ""
    assert _texto_o_vacio("7701234567890") == "7701234567890"
    assert _texto_o_vacio(123) == "123"


def test_texto_relacion_vacio():
    assert _texto_relacion(False) == ""
    assert _texto_relacion(None) == ""
    assert _texto_relacion([]) == ""


def test_texto_relacion_many2one_par_id_nombre():
    # Forma típica de un many2one exportado por Odoo: [id, "Nombre"].
    assert _texto_relacion([12, "Correas"]) == "Correas"


def test_texto_relacion_many2many_lista_de_nombres():
    # product_tag_ids como lista de nombres: se toma el primero (un producto,
    # una sola marca en el catálogo del bot).
    assert _texto_relacion(["IDEAL", "OTRA"]) == "IDEAL"


def test_texto_relacion_many2many_lista_de_pares():
    assert _texto_relacion([[5, "IDEAL"], [6, "OTRA"]]) == "IDEAL"


def test_texto_relacion_lista_de_dicts():
    assert _texto_relacion([{"id": 5, "name": "IDEAL"}]) == "IDEAL"


def test_texto_relacion_string_simple():
    assert _texto_relacion("IDEAL") == "IDEAL"


# --- /stock/sync: preserva marca/categoría/barcode cuando Odoo manda vacío --

def _cliente_de_prueba():
    backend = BackendMemoria()
    fijar_backend(backend)
    main_module._config = Config()  # MODO_SIMULADO=true en conftest: sin token, pasa
    main_module._buffer_lock = asyncio.Lock()
    main_module._stock_pendiente.clear()
    client = TestClient(main_module.app)
    return client, backend


def test_stock_sync_llena_marca_categoria_barcode():
    client, _backend = _cliente_de_prueba()
    payload = {
        "default_code": "06I011493",
        "name": "TENSOR CORREA REP. HD. ATOS/KIA",
        "list_price": 39500.0,
        "qty_available": 123.0,
        "barcode": "7701234567890",
        "categ_id": [12, "Correas"],
        "product_tag_ids": ["IDEAL"],
    }
    r = client.post("/stock/sync", json={**payload, "name": "TENSOR CORREA PICANTO 2015"})
    assert r.status_code == 200

    p = main_module._stock_pendiente["06I011493"]
    assert p.marca == "IDEAL"
    assert p.categoria == "Correas"
    assert p.codigo_barras == "7701234567890"
    assert p.stock_real == 123
    # modelo/año inferidos del nombre (Odoo no los manda)
    assert p.modelo == "PICANTO"
    assert p.anio_desde == 2015
    assert p.anio_hasta == 2015


def test_stock_sync_no_borra_marca_existente_si_odoo_manda_vacio():
    client, backend = _cliente_de_prueba()
    backend.reemplazar_productos([
        Producto(
            default_code="06I011493", name="Viejo", list_price=1000, stock_real=1,
            marca="IDEAL", categoria="Correas", codigo_barras="7701234567890",
        )
    ])
    # Odoo no siempre resuelve estos campos: llegan en false/[] como en el
    # ejemplo real del cron.
    payload = {
        "default_code": "06I011493",
        "name": "TENSOR CORREA REP. HD. ATOS/KIA",
        "list_price": 39500.0,
        "qty_available": 123.0,
        "barcode": False,
        "categ_id": False,
        "product_tag_ids": [],
    }
    r = client.post("/stock/sync", json=payload)
    assert r.status_code == 200

    p = main_module._stock_pendiente["06I011493"]
    assert p.marca == "IDEAL"  # no se borró
    assert p.categoria == "Correas"
    assert p.codigo_barras == "7701234567890"
    assert p.stock_real == 123  # esto sí se actualizó
    assert p.list_price == 39500.0


def test_stock_sync_lee_x_marca_texto():
    # Odoo (plan gratuito) ahora manda la marca ya resuelta como texto plano en
    # x_marca_texto y dejó de mandar product_tag_ids (ids pelados que la API no
    # sabía traducir). Debe entrar tal cual, sin depender de product_tag_ids.
    client, _backend = _cliente_de_prueba()
    payload = {
        "default_code": "GTI04-068+",
        "name": "EJE HOMOCINETICO CAPTIVA 2012",
        "list_price": 180000.0,
        "qty_available": 8.0,
        "x_marca_texto": "GTI, IDEAL",
    }
    r = client.post("/stock/sync", json=payload)
    assert r.status_code == 200

    p = main_module._stock_pendiente["GTI04-068+"]
    assert p.marca == "GTI, IDEAL"


def test_stock_sync_x_marca_texto_tiene_prioridad_sobre_tag_ids():
    # Si por transición llegaran ambos, gana el texto ya resuelto.
    client, _backend = _cliente_de_prueba()
    payload = {
        "default_code": "06I011493",
        "name": "TENSOR PICANTO 2015",
        "qty_available": 5.0,
        "x_marca_texto": "GTI",
        "product_tag_ids": [5, 20],
    }
    r = client.post("/stock/sync", json=payload)
    assert r.status_code == 200

    p = main_module._stock_pendiente["06I011493"]
    assert p.marca == "GTI"
