"""Fase 1 del Vigilante: bitácora y almacén en memoria."""

from __future__ import annotations

from ..vigilante.almacenes.memoria import AlmacenIncidentesMemoria
from ..vigilante.bitacora import Bitacora
from ..vigilante.modelos import EstadoIncidente, Incidente, Regla, Severidad


def _incidente(clave: str = "regla:c1", **extra) -> Incidente:
    return Incidente(
        clave=clave, regla=Regla.MENSAJE_SIN_RESPUESTA, severidad=Severidad.ALTA,
        conversacion_id="c1", **extra,
    )


def test_upsert_crea_un_incidente_nuevo():
    almacen = AlmacenIncidentesMemoria()
    guardado = almacen.upsert(_incidente())
    assert guardado.estado == EstadoIncidente.ABIERTO
    assert len(almacen.listar_abiertos()) == 1


def test_upsert_con_misma_clave_no_duplica():
    """Un tick que vuelve a encontrar el mismo incidente abierto lo
    actualiza, no crea una fila nueva por cada minuto que el bot esté caído."""
    almacen = AlmacenIncidentesMemoria()
    primero = almacen.upsert(_incidente(detalle="primer tick"))
    segundo = almacen.upsert(_incidente(detalle="segundo tick"))
    assert primero.incidente_id == segundo.incidente_id
    assert len(almacen.listar_abiertos()) == 1
    assert almacen.obtener(primero.incidente_id).detalle == "segundo tick"


def test_upsert_tras_resolver_crea_uno_nuevo():
    """Si el incidente anterior con esa clave ya se resolvió, uno nuevo no
    reabre el viejo — abre uno propio (pudo ser una recaída distinta)."""
    almacen = AlmacenIncidentesMemoria()
    primero = almacen.upsert(_incidente())
    almacen.resolver(primero.incidente_id)
    segundo = almacen.upsert(_incidente())
    assert segundo.incidente_id != primero.incidente_id
    assert len(almacen.listar_abiertos()) == 1


def test_resolver_incidente_inexistente_devuelve_none():
    almacen = AlmacenIncidentesMemoria()
    assert almacen.resolver("no-existe") is None


def test_bitacora_no_rompe_si_el_almacen_falla():
    """Misma garantía que RegistroEventos: un fallo de la bitácora nunca
    puede tumbar el tick."""
    class AlmacenRoto:
        nombre = "roto"

        def upsert(self, incidente):
            raise RuntimeError("boom")

        def resolver(self, incidente_id):
            raise RuntimeError("boom")

        def listar_abiertos(self):
            raise RuntimeError("boom")

    bitacora = Bitacora(AlmacenRoto())
    assert bitacora.registrar(_incidente()) is None
    assert bitacora.resolver("x") is None
    assert bitacora.listar_abiertos() == []
