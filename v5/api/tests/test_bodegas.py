"""Asignación de bodega por texto (heurística, no distancia real)."""

from ..logistica.bodegas import BODEGA_POR_DEFECTO, resolver_bodega


def test_direccion_medellin_va_a_girardota():
    b = resolver_bodega("Cra 50 #10-20, Medellín")
    assert b.id_bodega == "MED"


def test_direccion_cali_va_a_cali():
    b = resolver_bodega("Av 6N #23-40, Cali, Valle del Cauca")
    assert b.id_bodega == "CAL"


def test_direccion_bogota_va_a_bogota():
    b = resolver_bodega("Cra 15 #85-20, Bogotá")
    assert b.id_bodega == "BOG"


def test_direccion_sin_pista_usa_default():
    b = resolver_bodega("Calle sin nombre 123")
    assert b.id_bodega == BODEGA_POR_DEFECTO.id_bodega


def test_direccion_vacia_usa_default():
    b = resolver_bodega("")
    assert b.id_bodega == BODEGA_POR_DEFECTO.id_bodega
