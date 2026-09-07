"""Capa 2: la acción de remediar, sin red real."""

from __future__ import annotations

import pytest

from ..config import Config
from ..vigilante import remediacion
from ..vigilante.modelos import Incidente, Regla, Severidad


def _incidente(severidad: Severidad = Severidad.ALTA, **extra) -> Incidente:
    return Incidente(
        clave="mensaje_sin_respuesta:c1", regla=Regla.MENSAJE_SIN_RESPUESTA,
        severidad=severidad, conversacion_id="c1",
        metadata={"edad_segundos": 145}, **extra,
    )


class _RespuestaFalsa:
    def __init__(self, status_code: int = 200, texto: str = "") -> None:
        self.status_code = status_code
        self.text = texto


class _ClienteHttpFalso:
    def __init__(self, status_code: int = 200) -> None:
        self.status_code = status_code
        self.llamadas: list[dict] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, json):
        self.llamadas.append({"url": url, "json": json})
        return _RespuestaFalsa(self.status_code)


def test_elegible_solo_severidad_alta():
    assert remediacion.elegible(_incidente(severidad=Severidad.ALTA))
    assert not remediacion.elegible(_incidente(severidad=Severidad.MEDIA))
    assert not remediacion.elegible(_incidente(severidad=Severidad.BAJA))


@pytest.mark.asyncio
async def test_remediar_usa_telegram_directo_si_esta_configurado(monkeypatch):
    config = Config()
    config.vigilante_alerta_telegram_token = "111:fake-token"
    config.vigilante_alerta_telegram_chat_id = "676905790"

    cliente_falso = _ClienteHttpFalso()
    monkeypatch.setattr(remediacion.httpx, "AsyncClient", lambda **kw: cliente_falso)

    ok = await remediacion.remediar(_incidente(), config, notificador=None)

    assert ok is True
    assert len(cliente_falso.llamadas) == 1
    assert cliente_falso.llamadas[0]["json"]["chat_id"] == "676905790"
    assert "c1" in cliente_falso.llamadas[0]["json"]["text"]


@pytest.mark.asyncio
async def test_remediar_cae_al_notificador_si_telegram_directo_falla(monkeypatch):
    config = Config()
    config.vigilante_alerta_telegram_token = "111:fake-token"
    config.vigilante_alerta_telegram_chat_id = "676905790"
    config.vendedor_destino = "3001234567"

    cliente_falso = _ClienteHttpFalso(status_code=401)  # token inválido
    monkeypatch.setattr(remediacion.httpx, "AsyncClient", lambda **kw: cliente_falso)

    class _NotificadorFalso:
        def __init__(self):
            self.enviados = []

        async def enviar_todos(self, mensajes):
            self.enviados.extend(mensajes)
            return len(mensajes)

    notificador = _NotificadorFalso()
    ok = await remediacion.remediar(_incidente(), config, notificador)

    assert ok is True
    assert len(notificador.enviados) == 1


@pytest.mark.asyncio
async def test_remediar_sin_nada_configurado_no_revienta():
    ok = await remediacion.remediar(_incidente(), Config(), notificador=None)
    assert ok is False
