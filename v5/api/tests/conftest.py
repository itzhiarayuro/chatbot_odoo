"""Fixtures comunes. Corre sin credenciales: todo usa el backend en memoria."""

import os

import pytest

os.environ.setdefault("MODO_SIMULADO", "true")

from ..backends import construir_backend, fijar_backend
from ..backends.memoria import BackendMemoria
from ..config import Config
from ..herramientas.pedidos import _registrar_pedido


@pytest.fixture(scope="session")
def config() -> Config:
    return Config()


@pytest.fixture
def backend(config: Config) -> BackendMemoria:
    b = BackendMemoria()
    fijar_backend(b)
    return b


def confirmar_pedido(entrada, ctx):
    """registrar_pedido es un protocolo de dos pasos: la primera llamada solo
    devuelve el resumen (no registra nada), y hace falta un "sí" determinista
    sobre ESE resumen para que la segunda llamada registre de verdad (ver el
    candado de confirmación en herramientas/pedidos.py). Los tests que
    necesitan un pedido YA registrado usan esto en vez de llamar
    _registrar_pedido directo una sola vez."""
    _registrar_pedido(entrada, ctx)
    ctx.ultima_entrada_afirmativa = True
    resultado = _registrar_pedido(entrada, ctx)
    ctx.ultima_entrada_afirmativa = False
    return resultado
