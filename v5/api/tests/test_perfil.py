"""Fase 4: memoria dinámica por cliente."""

from ..herramientas.perfil import EntradaActualizarPerfil, _actualizar, obtener_perfil, tocar_perfil
from ..herramientas.registro import Contexto
from ..modelos import Cliente


def test_tocar_perfil_crea_registro(backend, config):
    cliente = Cliente(id_cliente="CLI-000001", nombre="Carlos Mendoza")
    tocar_perfil(backend, cliente)
    perfil = obtener_perfil(backend, "CLI-000001")
    assert perfil is not None
    assert perfil.nombre_preferido == "Carlos Mendoza"
    assert perfil.ultima_interaccion is not None


def test_actualizar_perfil_acumula_vehiculos(backend, config):
    cliente = Cliente(id_cliente="CLI-000001", nombre="Carlos Mendoza")
    ctx = Contexto(config=config, backend=backend, cliente=cliente)

    _actualizar(EntradaActualizarPerfil(vehiculo="Hyundai Accent 2019"), ctx)
    _actualizar(EntradaActualizarPerfil(vehiculo="Kia Rio 2020"), ctx)

    perfil = obtener_perfil(backend, "CLI-000001")
    assert "Hyundai Accent 2019" in perfil.vehiculos
    assert "Kia Rio 2020" in perfil.vehiculos


def test_actualizar_perfil_sin_ficha_no_falla(backend, config):
    cliente = Cliente()  # sin id_cliente
    ctx = Contexto(config=config, backend=backend, cliente=cliente)
    resultado = _actualizar(EntradaActualizarPerfil(nota="cliente amable"), ctx)
    assert "ficha" in resultado.lower()
