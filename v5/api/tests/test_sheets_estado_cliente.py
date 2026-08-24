"""El estado de la máquina de estados (etapa, esperando_nit, KYC...) debe
sobrevivir un ciclo guardar→leer en el backend Sheets, si no cada turno HTTP
(que es una llamada nueva) reiniciaría al cliente y los gates entrarían en
bucle — el mismo bug que ya se corrigió para el backend en memoria.

Se prueba sin tocar la API real de Google: se reemplaza el almacén interno
(`_tablas`) para simular lectura/escritura de las pestañas.
"""

from ..backends.sheets import BackendSheets
from ..modelos import Cliente, CondicionesComerciales, EtapaFlujo, TipoCliente


class _FalsoAlmacen:
    """Simula las pestañas de un spreadsheet en un dict de listas de filas."""

    def __init__(self):
        self.tablas: dict[str, list[dict]] = {}


def _backend_con_almacen(almacen: _FalsoAlmacen) -> BackendSheets:
    b = BackendSheets(documento_id="doc-test")

    def _leer(pestana, usar_cache=True, documento_id=None):
        return [dict(r) for r in almacen.tablas.get(pestana, [])]

    def _escribir_todo(pestana, registros, documento_id=None):
        almacen.tablas[pestana] = [dict(r) for r in registros]

    b._leer = _leer  # type: ignore[method-assign]
    b._escribir_todo = _escribir_todo  # type: ignore[method-assign]
    return b


def test_cliente_esperando_nit_sobrevive_guardar_y_leer():
    almacen = _FalsoAlmacen()
    b = _backend_con_almacen(almacen)

    cliente = Cliente(
        telefono="3105559999", canal="telegram", chat_id="1",
        etapa=EtapaFlujo.TIPO, esperando_nit=True, nit_intentos=1,
        tipo=None,  # bandera transitoria: todavía no respondió crédito/contado
    )
    b.guardar_cliente(cliente)

    recargado = b.obtener_cliente_por_telefono("3105559999")
    assert recargado is not None
    assert recargado.etapa == EtapaFlujo.TIPO
    assert recargado.esperando_nit is True
    assert recargado.nit_intentos == 1
    assert recargado.tipo is None  # NO debe colapsar a CONTADO


def test_cliente_credito_activo_sobrevive_round_trip():
    almacen = _FalsoAlmacen()
    b = _backend_con_almacen(almacen)

    cliente = Cliente(
        telefono="3105558888", canal="telegram", chat_id="2",
        id_cliente="CLI-000001", nombre="Carlos", nit="900123456",
        tipo=TipoCliente.CREDITO, cupo_credito=5_000_000,
        etapa=EtapaFlujo.ASESORIA, kyc_verificado=True, perfil_cargado=True,
    )
    b.guardar_cliente(cliente)

    recargado = b.obtener_cliente_por_telefono("3105558888")
    assert recargado.tipo == TipoCliente.CREDITO
    assert recargado.cupo_credito == 5_000_000
    assert recargado.etapa == EtapaFlujo.ASESORIA
    assert recargado.kyc_verificado is True
    assert recargado.perfil_cargado is True


def test_guardar_cliente_actualiza_no_duplica():
    almacen = _FalsoAlmacen()
    b = _backend_con_almacen(almacen)

    cliente = Cliente(telefono="3105557777", canal="telegram", chat_id="3")
    b.guardar_cliente(cliente)
    cliente.etapa = EtapaFlujo.KYC
    b.guardar_cliente(cliente)

    assert len(almacen.tablas["Clientes"]) == 1
    assert almacen.tablas["Clientes"][0]["etapa"] == "KYC"


def test_condiciones_comerciales_se_leen():
    almacen = _FalsoAlmacen()
    almacen.tablas["Condiciones_Comerciales"] = [
        {"id_cliente": "CLI-000001", "bodega_asignada": "bog", "ajuste_precio_pct": "-8"},
    ]
    b = _backend_con_almacen(almacen)

    cond = b.obtener_condiciones("CLI-000001")
    assert cond is not None
    assert cond.bodega_asignada == "BOG"  # normalizado a mayúsculas
    assert cond.ajuste_precio_pct == -8.0


def test_condiciones_comerciales_vacias_no_rompe():
    almacen = _FalsoAlmacen()
    b = _backend_con_almacen(almacen)
    assert b.obtener_condiciones("CLI-999") is None
    assert b.listar_condiciones() == []


def test_reemplazar_productos_escribe_en_el_documento_de_inventario():
    """Odoo alimenta el inventario por webhook a /stock/sync — es el bot quien
    escribe la hoja de inventario (documento y pestaña de inventario), no Odoo
    directamente. La escritura debe apuntar a ESE documento, no al operativo."""
    b = BackendSheets(
        documento_id="doc-operativo",
        inventario_documento_id="doc-inventario-odoo",
        inventario_pestana="Stock_Real",
    )
    escrituras = []
    b._escribir_todo = lambda *a, **k: escrituras.append((a, k))  # type: ignore[method-assign]

    from ..modelos import Producto

    n = b.reemplazar_productos([Producto(default_code="X1", name="Algo")])
    assert n == 1
    assert len(escrituras) == 1
    args, kwargs = escrituras[0]
    assert args[0] == "Stock_Real"  # pestaña de inventario
    assert kwargs.get("documento_id") == "doc-inventario-odoo"


def test_reemplazar_productos_documento_unico():
    """Un solo documento: escribe en Stock_Real de ese mismo documento."""
    b = BackendSheets(documento_id="doc-unico")
    escrituras = []
    b._escribir_todo = lambda *a, **k: escrituras.append((a, k))  # type: ignore[method-assign]

    from ..modelos import Producto

    n = b.reemplazar_productos([Producto(default_code="X1", name="Algo")])
    assert n == 1
    assert len(escrituras) == 1
    args, kwargs = escrituras[0]
    assert args[0] == "Stock_Real"
    assert kwargs.get("documento_id") == "doc-unico"
