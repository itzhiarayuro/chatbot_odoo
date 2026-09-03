"""Cuando la IA se cae, el cliente no se puede quedar hablando solo.

`ResultadoAgente.degradado` se calculaba desde siempre y NO lo leía nadie:
con los proveedores gratuitos agotados, el bot contestaba "Perdón, se me trabó
acá un momento" turno tras turno, para siempre, sin avisarle a ningún humano.
Verificado en vivo contra la API real: 3 turnos seguidos idénticos, y seguía.
"""

import asyncio

import pytest

from .. import main as main_module
from ..config import Config
from ..eventos import RegistroEventos
from ..eventos.almacenes.memoria import AlmacenMemoria
from ..eventos.modelos import TipoEvento
from ..ia.agente import ResultadoAgente
from ..main import _MENSAJE_ESCALAMIENTO_IA, _degradados_seguidos, _vigilar_degradacion
from ..modelos import Cliente


class NotificadorFalso:
    def __init__(self):
        self.enviados = []

    async def enviar_todos(self, mensajes):
        self.enviados.extend(mensajes)
        return len(mensajes)


@pytest.fixture
def entorno():
    previo_cfg = getattr(main_module, "_config", None)
    previo_not = getattr(main_module, "_notificador", None)
    _degradados_seguidos.clear()

    cfg = Config()
    cfg.vendedor_destino = "573009998877"
    cfg.vendedor_canal = "telegram"
    main_module._config = cfg
    notificador = NotificadorFalso()
    main_module._notificador = notificador

    registro = RegistroEventos(AlmacenMemoria())
    cliente = Cliente(telefono="573001112233", canal="telegram", chat_id="c1",
                      nombre="Itzhe", conversacion_id="conv-1")
    yield cliente, registro, notificador

    _degradados_seguidos.clear()
    main_module._config = previo_cfg
    main_module._notificador = previo_not


async def _espera_evento(registro, tipo, timeout: float = 2.0) -> bool:
    limite = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < limite:
        tipos = [e.tipo for e in registro.almacen.listar_por_conversacion("conv-1")]
        if tipo in tipos:
            return True
        await asyncio.sleep(0.01)
    return False


async def _turno(cliente, registro, degradado: bool) -> ResultadoAgente:
    r = ResultadoAgente(texto="Perdón, se me trabó acá un momento.", degradado=degradado)
    await _vigilar_degradacion("573001112233", cliente, r, registro)
    return r


@pytest.mark.asyncio
async def test_dos_fallos_seguidos_todavia_no_escalan(entorno):
    cliente, registro, notificador = entorno
    for _ in range(2):
        r = await _turno(cliente, registro, degradado=True)
    assert r.texto != _MENSAJE_ESCALAMIENTO_IA
    assert not notificador.enviados


@pytest.mark.asyncio
async def test_al_tercer_fallo_seguido_escala_a_un_humano(entorno):
    cliente, registro, notificador = entorno
    for _ in range(3):
        r = await _turno(cliente, registro, degradado=True)

    assert r.texto == _MENSAJE_ESCALAMIENTO_IA
    assert len(notificador.enviados) == 1
    assert notificador.enviados[0].destino == "573009998877"
    assert "573001112233" in notificador.enviados[0].texto

    # El registro de eventos escribe en segundo plano (create_task + to_thread,
    # ver eventos/registro.py::_entregar), así que se espera a que aterrice en
    # vez de asumir que ya está — un sleep fijo hace la prueba intermitente.
    assert await _espera_evento(registro, TipoEvento.ESCALAMIENTO_HUMANO)


@pytest.mark.asyncio
async def test_un_turno_bueno_reinicia_la_racha(entorno):
    """Solo importan las rachas: un bache aislado no molesta al vendedor."""
    cliente, registro, notificador = entorno
    await _turno(cliente, registro, degradado=True)
    await _turno(cliente, registro, degradado=True)
    await _turno(cliente, registro, degradado=False)   # se recuperó
    r = await _turno(cliente, registro, degradado=True)

    assert r.texto != _MENSAJE_ESCALAMIENTO_IA
    assert not notificador.enviados


@pytest.mark.asyncio
async def test_no_se_inunda_al_vendedor_en_una_caida_larga(entorno):
    cliente, registro, notificador = entorno
    for _ in range(9):
        await _turno(cliente, registro, degradado=True)
    assert len(notificador.enviados) == 3  # turnos 3, 6 y 9
