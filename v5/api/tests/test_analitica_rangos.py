"""Los filtros de fecha del panel, que no tenían ni una prueba.

Bug real: el panel usa `<input type="date">`, que manda "2026-09-02" pelado.
`datetime.fromisoformat` lo devuelve NAIVE, los eventos se guardan aware
(UTC), y compararlos lanza TypeError -> 500. El vendedor tocaba "Desde" y se
le caía el dashboard entero, en los cuatro endpoints agregados.

Y una fecha pelada se anclaba en UTC: en Colombia (UTC-5) la medianoche UTC es
las 7 p.m. del día anterior, así que el cierre de la jornada comercial caía en
el día equivocado y "Desde hoy / Hasta hoy" devolvía cero.
"""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from .. import main as main_module
from ..config import Config
from ..eventos import RegistroEventos, fijar_registro_eventos
from ..eventos.almacenes.memoria import AlmacenMemoria
from ..eventos.modelos import Evento, TipoEvento
from ..main import _parsear_fecha, app

BOGOTA = ZoneInfo("America/Bogota")


def _evento_a_las(local: datetime) -> Evento:
    """Un evento ocurrido a esa hora LOCAL de Colombia, guardado en UTC."""
    return Evento(
        tipo=TipoEvento.CONVERSACION_INICIADA,
        conversacion_id="conv-1", telefono="573001112233", canal="telegram",
        actor="cliente",
        ocurrido_en=local.replace(tzinfo=BOGOTA).astimezone(timezone.utc),
    )


@pytest.fixture
def entorno():
    previo_cfg = getattr(main_module, "_config", None)
    almacen = AlmacenMemoria()
    fijar_registro_eventos(RegistroEventos(almacen))
    yield almacen
    fijar_registro_eventos(None)
    if previo_cfg is not None:
        main_module._config = previo_cfg


def _config():
    cfg = Config()
    cfg.config_admin_token = "tok-analitica"
    main_module._config = cfg


ENDPOINTS = [
    "/analitica/embudo",
    "/analitica/atribucion",
    "/analitica/cross-sell",
    "/analitica/conversaciones",
]


@pytest.mark.parametrize("ruta", ENDPOINTS)
def test_un_filtro_de_fecha_no_puede_devolver_500(entorno, ruta):
    almacen = entorno
    almacen.registrar(_evento_a_las(datetime(2026, 9, 2, 10, 0)))

    with TestClient(app) as cliente:
        _config()
        r = cliente.get(f"{ruta}?desde=2026-09-01&hasta=2026-09-30",
                        headers={"x-api-key": "tok-analitica"})
    assert r.status_code == 200, r.text


def test_desde_hoy_hasta_hoy_incluye_todo_el_dia(entorno):
    """`hasta` se anclaba a la medianoche del ARRANQUE del día: un vendedor
    que ponía Desde=2-sep / Hasta=2-sep para ver "lo de hoy" obtenía cero."""
    almacen = entorno
    almacen.registrar(_evento_a_las(datetime(2026, 9, 2, 8, 0)))    # mañana
    almacen.registrar(_evento_a_las(datetime(2026, 9, 2, 22, 30)))  # noche

    with TestClient(app) as cliente:
        _config()
        r = cliente.get("/analitica/embudo?desde=2026-09-02&hasta=2026-09-02",
                        headers={"x-api-key": "tok-analitica"})
    assert r.status_code == 200, r.text
    assert r.json()["conversaciones"] == 1  # una sola conversación, pero contada


def test_la_venta_de_la_noche_no_se_cuenta_al_dia_siguiente(entorno):
    """8 p.m. hora Colombia es 1 a.m. UTC del día siguiente. Anclado en UTC,
    todo el cierre de la jornada (7 p.m. a medianoche) caía en el día que no
    era."""
    almacen = entorno
    almacen.registrar(_evento_a_las(datetime(2026, 9, 2, 20, 0)))

    with TestClient(app) as cliente:
        _config()
        dia_2 = cliente.get("/analitica/embudo?desde=2026-09-02&hasta=2026-09-02",
                            headers={"x-api-key": "tok-analitica"}).json()
        dia_3 = cliente.get("/analitica/embudo?desde=2026-09-03&hasta=2026-09-03",
                            headers={"x-api-key": "tok-analitica"}).json()

    assert dia_2["conversaciones"] == 1, "la venta de las 8 p.m. es del día 2"
    assert dia_3["conversaciones"] == 0


def test_fecha_basura_da_400_no_500(entorno):
    with TestClient(app) as cliente:
        _config()
        r = cliente.get("/analitica/embudo?desde=ayer",
                        headers={"x-api-key": "tok-analitica"})
    assert r.status_code == 400


def test_parsear_fecha_siempre_devuelve_aware_en_utc():
    for valor in ("2026-09-02", "2026-09-02T15:30:00", "2026-09-02T15:30:00-05:00"):
        fecha = _parsear_fecha(valor)
        assert fecha is not None and fecha.tzinfo is not None
        assert fecha.utcoffset().total_seconds() == 0
    assert _parsear_fecha(None) is None


def test_una_hora_explicita_se_respeta_tal_cual():
    """`fin_de_dia` solo aplica a fechas peladas: si el llamador dio una hora,
    manda la hora."""
    fecha = _parsear_fecha("2026-09-02T15:30:00", fin_de_dia=True)
    assert fecha.astimezone(BOGOTA).hour == 15
