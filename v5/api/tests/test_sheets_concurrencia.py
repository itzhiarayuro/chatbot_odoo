"""Dos turnos simultáneos no pueden pisarse el estado en la hoja.

Cada escritor de BackendSheets lee la pestaña ENTERA, cambia una fila y la
reescribe entera. El candado cubría `_leer` y `_escribir_todo` por SEPARADO,
así que entre la lectura y la escritura quedaba una ventana: dos turnos
simultáneos leían la misma versión, cada uno modificaba su copia, y el segundo
en escribir borraba el trabajo del primero.

Al cliente eso le llega como el bot repitiéndole la pregunta de seguridad que
ya contestó, o como un carrito que se vacía solo.

OJO: esto protege dentro de UN proceso. Con varias instancias de Cloud Run
cada una tiene su propio candado — ver DESPLIEGUE.md.
"""

import threading
import time

import pytest

from ..backends.sheets import BackendSheets
from ..modelos import Cliente, EtapaFlujo


class _Ejecutable:
    def __init__(self, fn):
        self._fn = fn

    def execute(self, num_retries=0):
        return self._fn()


class HojaFalsa:
    """Google Sheets de mentira: mismo contrato (values().get/update/clear)
    sobre un dict compartido, con la latencia que hace visible la carrera."""

    def __init__(self, latencia: float = 0.005):
        self.datos: dict[str, list[list[str]]] = {}
        self.latencia = latencia

    def spreadsheets(self):
        return self

    def values(self):
        return self

    def batchUpdate(self, **kw):
        return _Ejecutable(lambda: {})

    def get(self, spreadsheetId=None, range=None, **kw):
        def _f():
            time.sleep(self.latencia)
            return {"values": [list(f) for f in self.datos.get(range, [])]}
        return _Ejecutable(_f)

    def update(self, spreadsheetId=None, range=None, body=None, **kw):
        def _f():
            time.sleep(self.latencia)
            self.datos[range.split("!")[0]] = [list(f) for f in body["values"]]
            return {}
        return _Ejecutable(_f)

    def clear(self, spreadsheetId=None, range=None, **kw):
        return _Ejecutable(lambda: {})


@pytest.fixture
def backend():
    b = BackendSheets(documento_id="doc-de-prueba")
    hoja = HojaFalsa()
    b._servicio = hoja
    b._api = lambda: hoja
    b._asegurar_capacidad = lambda *a, **k: None
    return b


def _cliente(n: int, avanzado: bool = False) -> Cliente:
    c = Cliente(telefono=f"3000000{n:03d}", chat_id=f"chat-{n}", canal="telegram")
    if avanzado:
        c.nombre = f"Cliente {n}"
        c.etapa = EtapaFlujo.ASESORIA
        c.kyc_verificado = True
    return c


def test_turnos_simultaneos_no_se_pisan_el_estado(backend):
    """El caso del negocio: varios clientes escribiéndole al bot a la vez."""
    total = 8
    for n in range(total):
        backend.guardar_cliente(_cliente(n))

    hilos = [
        threading.Thread(target=backend.guardar_cliente, args=(_cliente(n, avanzado=True),))
        for n in range(total)
    ]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()

    backend._cache.clear()
    guardados = {c.telefono: c for c in backend.listar_clientes()}
    assert len(guardados) == total, "se perdieron filas enteras"

    perdidos = [
        n for n in range(total)
        if not (guardados[f"3000000{n:03d}"].kyc_verificado
                and guardados[f"3000000{n:03d}"].nombre == f"Cliente {n}")
    ]
    assert not perdidos, (
        f"clientes que perdieron su turno: {perdidos}. Dos escrituras "
        "simultáneas se pisaron: el ciclo leer-modificar-escribir no fue atómico."
    )


def test_un_cliente_nuevo_no_borra_a_los_demas(backend):
    """Alta concurrente: la fila nueva y las existentes tienen que sobrevivir
    todas — es el mismo ciclo leer-modificar-escribir."""
    for n in range(5):
        backend.guardar_cliente(_cliente(n))

    hilos = [
        threading.Thread(target=backend.guardar_cliente, args=(_cliente(100 + n),))
        for n in range(5)
    ]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()

    backend._cache.clear()
    assert len(backend.listar_clientes()) == 10


def test_carritos_simultaneos_no_se_pisan(backend):
    """Mismo patrón en otra pestaña: el carrito de un cliente no puede
    desaparecer porque otro guardó el suyo al mismo tiempo."""
    from ..modelos import Carrito, LineaPedido

    def _guardar(n: int):
        backend.escribir_carrito(Carrito(
            telefono=f"3000000{n:03d}",
            lineas=[LineaPedido(default_code=f"REF-{n}", name=f"Repuesto {n}",
                                qty=1, precio_unitario=1000.0)],
        ))

    hilos = [threading.Thread(target=_guardar, args=(n,)) for n in range(6)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()

    backend._cache.clear()
    vacios = [n for n in range(6)
              if not backend.leer_carrito(f"3000000{n:03d}").lineas]
    assert not vacios, f"carritos que se perdieron: {vacios}"


def test_dos_instancias_sobre_la_misma_hoja_pierden_datos():
    """Documenta POR QUÉ el despliegue exige `--max-instances 1`.

    El candado vive en el proceso. Dos instancias de Cloud Run sobre la misma
    hoja tienen candados distintos, y como cada escritura reescribe la pestaña
    ENTERA, la segunda borra la fila que acababa de escribir la primera.

    En pedidos es todavía peor: `siguiente_consecutivo` deriva el número de lo
    que hay en la hoja, así que las dos instancias generan el MISMO pedido_id y
    el pedido de un cliente desaparece — con su link de pago ya enviado. Cuando
    ese cliente pague, el webhook de Wompi encontrará el pedido del otro.

    Esta prueba fija la limitación por escrito: si algún día deja de fallar es
    porque se salió de Sheets como almacén de escritura, y entonces se puede
    revisar el `--max-instances 1` de DESPLIEGUE.md.
    """
    from ..modelos import EstadoPedido, LineaPedido, Pedido

    hoja = HojaFalsa(latencia=0)

    def _instancia() -> BackendSheets:
        b = BackendSheets(documento_id="doc-de-prueba")
        b._servicio = hoja
        b._api = lambda: hoja
        b._asegurar_capacidad = lambda *a, **k: None
        return b

    uno, dos = _instancia(), _instancia()
    assert uno._candado is not dos._candado, "cada proceso trae su propio candado"

    # Interleave determinista: las dos instancias leen antes de que alguna
    # escriba, que es lo que pasa cuando dos peticiones llegan a la vez.
    pedidos_uno = uno.listar_pedidos()
    pedidos_dos = dos.listar_pedidos()
    id_uno = uno.siguiente_consecutivo("PED", [p.pedido_id for p in pedidos_uno])
    id_dos = dos.siguiente_consecutivo("PED", [p.pedido_id for p in pedidos_dos])
    assert id_uno == id_dos, "las dos instancias generan el mismo consecutivo"

    linea = [LineaPedido(default_code="ULT-1", name="última unidad", qty=1,
                         precio_unitario=500_000.0)]
    uno.guardar_pedido(Pedido(pedido_id=id_uno, telefono="cliente-A",
                              estado=EstadoPedido.PENDIENTE_PAGO, lineas=linea))
    dos.guardar_pedido(Pedido(pedido_id=id_dos, telefono="cliente-B",
                              estado=EstadoPedido.PENDIENTE_PAGO, lineas=linea))

    uno._cache.clear()
    quedaron = uno.listar_pedidos()
    assert len(quedaron) == 1 and quedaron[0].telefono == "cliente-B", (
        "el pedido de cliente-A tenía que haberse perdido: es justo la razón "
        "por la que el despliegue exige --max-instances 1"
    )
