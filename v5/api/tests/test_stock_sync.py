"""Prueba la mezcla de catálogo que usa el flush de /stock/sync.

El flush colapsa la ráfaga de webhooks de Odoo (uno por producto) en una sola
escritura. `_mezclar_catalogo` es la parte pura: une el catálogo actual con lo
pendiente, deduplicando por default_code. Aquí se prueba sin async ni Sheets.
"""

from ..main import _mezclar_catalogo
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
