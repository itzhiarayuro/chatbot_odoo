"""Fixtures comunes. Corre sin credenciales: todo usa el backend en memoria."""

import os

import pytest

os.environ.setdefault("MODO_SIMULADO", "true")

from ..backends import construir_backend, fijar_backend
from ..backends.memoria import BackendMemoria
from ..config import Config


@pytest.fixture(scope="session")
def config() -> Config:
    return Config()


@pytest.fixture
def backend(config: Config) -> BackendMemoria:
    b = BackendMemoria()
    fijar_backend(b)
    return b
