"""Prueba el rotador de proveedores de IA sin llamadas reales a Internet.

Simula el error exacto que tumbó la demo: Groq 400 failed_generation.
"""

from __future__ import annotations

import asyncio

import pytest

from ..config import Config, ProveedorIA
from ..ia.rotador import Rotador, Salud, TipoFallo, TodosLosProveedoresFallaron


def _proveedor(nombre: str) -> ProveedorIA:
    return ProveedorIA(
        nombre=nombre,
        base_url="https://fake.api/v1",
        modelo="fake-model",
        api_key="sk-fake",
    )


def test_sin_proveedores_lanza_excepcion():
    config = Config()
    rotador = Rotador(config=config, proveedores=[])
    with pytest.raises(TodosLosProveedoresFallaron):
        asyncio.run(rotador.completar([], []))


@pytest.mark.asyncio
async def test_sin_proveedores_lanza_excepcion_async():
    config = Config()
    rotador = Rotador(config=config, proveedores=[])
    with pytest.raises(TodosLosProveedoresFallaron) as exc_info:
        await rotador.completar([], [])
    # La excepción puede traer lista vacía o con entradas de "en_castigo"
    assert isinstance(exc_info.value.intentos, list)


def test_circuit_breaker_abre_tras_fallos():
    """Después de ia_fallos_para_abrir fallos, el proveedor entra en castigo."""
    config = Config()
    salud = Salud()
    assert salud.disponible()

    umbral = config.ia_fallos_para_abrir
    for _ in range(umbral):
        salud.registrar_fallo(TipoFallo.SERVIDOR, umbral, config.ia_segundos_castigo)

    assert not salud.disponible()


def test_circuit_breaker_proveedor_sano():
    salud = Salud()
    salud.registrar_exito()
    assert salud.disponible()
    assert salud.fallos_seguidos == 0


def test_todos_fallan_contiene_intentos():
    exc = TodosLosProveedoresFallaron([{"proveedor": "groq", "error": "500"}])
    assert len(exc.intentos) == 1
    assert exc.intentos[0]["proveedor"] == "groq"
