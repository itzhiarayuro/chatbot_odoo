"""Prueba la máquina de estados del simulador de logística.

Los estados avanzan por tiempo transcurrido, no por contador.
Es idempotente: ticks perdidos no duplican mensajes.
"""

from datetime import timedelta

import pytest

from ..config import Config
from ..logistica.simulador import avanzar, crear_para, estado_por_avance, avance
from ..modelos import EstadoEnvio, Pedido, LineaPedido, ahora


@pytest.fixture
def pedido_base():
    return Pedido(
        pedido_id="PED-000001",
        telefono="3001234567",
        canal="telegram",
        destino="3001234567",
        cliente="Carlos Test",
        direccion_entrega="Cra 45 #12-30",
        lineas=[LineaPedido(default_code="BAL-D", name="Balata delantera", qty=2, precio_unitario=45000)],
    )


def _simular_fraccion(envio, config, fraccion: float):
    """Ajusta creado_en y eta_at para que avance() calcule la fracción dada."""
    total_s = config.demo_minutos_entrega * 60
    now = ahora()
    envio.creado_en = now - timedelta(seconds=total_s * fraccion)
    envio.eta_at = envio.creado_en + timedelta(seconds=total_s)
    return envio


def test_crear_envio_en_confirmado(config, pedido_base):
    envio = crear_para(pedido_base, config)
    assert envio.estado == EstadoEnvio.CONFIRMADO
    assert envio.pedido_id == pedido_base.pedido_id


def test_avanzar_a_preparando(config, pedido_base):
    envio = crear_para(pedido_base, config)
    _simular_fraccion(envio, config, 0.15)
    actualizado, aviso = avanzar(envio, config)
    assert actualizado.estado == EstadoEnvio.PREPARANDO
    assert aviso  # debe haber mensaje


def test_avanzar_a_en_ruta(config, pedido_base):
    envio = crear_para(pedido_base, config)
    _simular_fraccion(envio, config, 0.30)
    actualizado, _ = avanzar(envio, config)
    assert actualizado.estado == EstadoEnvio.EN_RUTA


def test_avanzar_a_cerca(config, pedido_base):
    envio = crear_para(pedido_base, config)
    _simular_fraccion(envio, config, 0.80)
    actualizado, _ = avanzar(envio, config)
    assert actualizado.estado == EstadoEnvio.CERCA


def test_avanzar_a_entregado(config, pedido_base):
    envio = crear_para(pedido_base, config)
    _simular_fraccion(envio, config, 1.05)  # 5% pasada la eta
    actualizado, aviso = avanzar(envio, config)
    assert actualizado.estado == EstadoEnvio.ENTREGADO_PENDIENTE
    assert aviso


def test_idempotente_no_duplica_avisos(config, pedido_base):
    envio = crear_para(pedido_base, config)
    _simular_fraccion(envio, config, 1.05)
    actualizado, aviso1 = avanzar(envio, config)
    assert aviso1  # primer tick → avisa
    actualizado2, aviso2 = avanzar(actualizado, config)
    assert not aviso2  # mismo estado → sin duplicado


def test_avanzar_cerrado_no_genera_aviso(config, pedido_base):
    envio = crear_para(pedido_base, config)
    envio.estado = EstadoEnvio.RECIBIDO_OK
    _, aviso = avanzar(envio, config)
    assert not aviso


def test_estado_nunca_retrocede(config, pedido_base):
    envio = crear_para(pedido_base, config)
    # Simular que ya está EN_RUTA
    envio.estado = EstadoEnvio.EN_RUTA
    envio.estado_notificado = "EN_RUTA"
    # Fracciones pequeñas no deben retroceder
    _simular_fraccion(envio, config, 0.05)  # sugeriría CONFIRMADO
    actualizado, _ = avanzar(envio, config)
    assert ORDEN_ESTADO[actualizado.estado] >= ORDEN_ESTADO[EstadoEnvio.EN_RUTA]


ORDEN_ESTADO = {
    EstadoEnvio.CONFIRMADO: 0,
    EstadoEnvio.PREPARANDO: 1,
    EstadoEnvio.EN_RUTA: 2,
    EstadoEnvio.CERCA: 3,
    EstadoEnvio.ENTREGADO_PENDIENTE: 4,
    EstadoEnvio.RECIBIDO_OK: 5,
    EstadoEnvio.RECIBIDO_NO: 5,
}
