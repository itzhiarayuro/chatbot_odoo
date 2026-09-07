"""Prueba el rotador de proveedores de IA sin llamadas reales a Internet.

Simula el error exacto que tumbó la demo: Groq 400 failed_generation.
"""

from __future__ import annotations

import asyncio
import time

import pytest

from ..config import Config, ProveedorIA
from ..ia.rotador import (
    FalloProveedor, Rotador, Salud, TipoFallo, TodosLosProveedoresFallaron,
)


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


# --- presupuesto total de la rotación --------------------------------------
#
# Reproduce el bug real: el nodo HTTP de n8n que llama /chat espera como
# máximo 60s (n8n/v2/01 — Canal de entrada.json). Sin un techo de tiempo para
# TODA la rotación, cada proveedor puede agotar su propio ia_timeout_s antes
# de rotar, y con varios proveedores en IA_ORDEN más el intento de reparación
# y el último intento sin herramientas, el peor caso supera los 60s con
# holgura: n8n se rinde y el cliente se queda sin respuesta, aunque el bot
# sí termine componiendo una — le llega tarde a nadie.


@pytest.mark.asyncio
async def test_presupuesto_total_corta_la_rotacion_a_tiempo(monkeypatch):
    config = Config()
    config.ia_presupuesto_total_s = 0.3
    config.ia_timeout_s = 5  # sin presupuesto, 3 proveedores agotarían 15s
    proveedores = [_proveedor("a"), _proveedor("b"), _proveedor("c")]
    rotador = Rotador(config=config, proveedores=proveedores)

    async def _lento(proveedor, mensajes, herramientas, *, timeout=None):
        await asyncio.sleep(0.2)
        raise FalloProveedor(proveedor.nombre, TipoFallo.TIMEOUT, "simulado")

    monkeypatch.setattr(rotador, "_llamar", _lento)

    inicio = time.monotonic()
    with pytest.raises(TodosLosProveedoresFallaron):
        await rotador.completar([{"role": "user", "content": "hola"}], [])
    transcurrido = time.monotonic() - inicio

    # Sin el techo, 3 proveedores × 5s de ia_timeout_s habrían tomado ~15s.
    # Con el techo de 0.3s, el peor caso es ese techo más UNA llamada en
    # vuelo (0.2s aquí) — muy por debajo de los 60s que espera n8n.
    assert transcurrido < 1.0


@pytest.mark.asyncio
async def test_presupuesto_acota_el_timeout_de_la_ultima_llamada(monkeypatch):
    """La llamada que arranca cerca del límite no puede tomar el timeout
    completo del proveedor — se le pasa lo que queda de presupuesto, no
    Config.ia_timeout_s."""
    config = Config()
    config.ia_presupuesto_total_s = 0.2
    config.ia_timeout_s = 30
    rotador = Rotador(config=config, proveedores=[_proveedor("a")])

    timeouts_usados = []

    async def _capturar(proveedor, mensajes, herramientas, *, timeout=None):
        timeouts_usados.append(timeout)
        raise FalloProveedor(proveedor.nombre, TipoFallo.TIMEOUT, "simulado")

    monkeypatch.setattr(rotador, "_llamar", _capturar)

    with pytest.raises(TodosLosProveedoresFallaron):
        await rotador.completar([{"role": "user", "content": "hola"}], [])

    assert timeouts_usados
    for usado in timeouts_usados:
        assert usado <= config.ia_presupuesto_total_s


@pytest.mark.asyncio
async def test_presupuesto_no_afecta_una_respuesta_rapida():
    """El caso feliz — un proveedor sano responde rápido — no cambia."""
    config = Config()
    proveedores = [_proveedor("a")]
    rotador = Rotador(config=config, proveedores=proveedores)

    async def _rapido(proveedor, mensajes, herramientas, *, timeout=None):
        return {"content": "hola"}

    rotador._llamar = _rapido  # type: ignore[method-assign]

    respuesta = await rotador.completar([{"role": "user", "content": "hola"}], [])
    assert respuesta.mensaje == {"content": "hola"}
    assert respuesta.proveedor == "a"
