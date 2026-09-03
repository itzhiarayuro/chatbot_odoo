"""Los eventos no se pueden perder entre el `emitir` y el almacén.

`_entregar` hacía `loop.create_task(...)` sin guardar la referencia. La
documentación de asyncio es explícita: el loop solo guarda una referencia
DÉBIL, así que el recolector de basura puede llevarse la tarea a mitad de
vuelo y el evento desaparece sin un solo log.

Se notaba como intermitencia en test_eventos.py (~1 de cada 5 corridas
completas). En producción son huecos sin explicación en el embudo y en la
atribución de ventas del panel — números que se le enseñan al cliente.
"""

import asyncio
import gc

import pytest

from ..eventos.almacenes.memoria import AlmacenMemoria
from ..eventos.modelos import TipoEvento
from ..eventos.registro import RegistroEventos


@pytest.mark.asyncio
async def test_las_escrituras_en_vuelo_sobreviven_al_recolector():
    registro = RegistroEventos(AlmacenMemoria())

    for i in range(50):
        registro.emitir(TipoEvento.MENSAJE_RECIBIDO, conversacion_id=f"conv-{i}",
                        actor="cliente")

    gc.collect()          # el momento exacto en que se perdían
    await registro.drenar()

    assert len(registro.almacen.consultar(limite=1000)) == 50


@pytest.mark.asyncio
async def test_drenar_espera_a_que_aterricen():
    registro = RegistroEventos(AlmacenMemoria())
    registro.emitir(TipoEvento.PEDIDO_CREADO, conversacion_id="conv-1", actor="ia")

    await registro.drenar()

    assert registro.almacen.consultar(limite=10), "drenar() volvió antes de escribir"


@pytest.mark.asyncio
async def test_drenar_no_se_cuelga_con_tareas_de_otro_loop():
    """El registro es un singleton de proceso y puede arrastrar tareas de un
    loop anterior (cada TestClient levanta el suyo). Esperar una tarea de otro
    loop cuelga para siempre — pasó, y colgó la suite entera."""
    registro = RegistroEventos(AlmacenMemoria())

    otro = asyncio.new_event_loop()
    try:
        pendiente_ajena = otro.create_future()  # nunca se resuelve
        registro._en_vuelo.add(pendiente_ajena)
        await asyncio.wait_for(registro.drenar(), timeout=2)
    finally:
        pendiente_ajena.cancel()
        otro.close()


@pytest.mark.asyncio
async def test_drenar_no_bloquea_el_apagado_si_el_almacen_no_responde():
    """Un evento perdido es malo; un proceso que no termina de apagarse es
    peor."""
    class AlmacenLento(AlmacenMemoria):
        def registrar(self, evento):
            import time
            time.sleep(3)

    registro = RegistroEventos(AlmacenLento())
    registro.emitir(TipoEvento.MENSAJE_RECIBIDO, conversacion_id="conv-1", actor="cliente")

    await asyncio.wait_for(registro.drenar(timeout=0.2), timeout=5)
