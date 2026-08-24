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


def test_guardar_cliente_no_duplica_cuando_el_telefono_llega_despues():
    """Regresión: Telegram/n8n no siempre reenvía el teléfono en cada
    mensaje. Si el primer turno se guarda sin teléfono (solo chat_id) y un
    turno posterior sí trae teléfono, debe ACTUALIZAR esa misma fila, no
    crear una fila nueva — si no, la fila vieja queda huérfana y un turno
    futuro sin teléfono puede volver a levantarla, haciendo que el bot
    'olvide' el progreso (p.ej. vuelva a pedir la identificación)."""
    almacen = _FalsoAlmacen()
    b = _backend_con_almacen(almacen)

    # Primer turno: n8n no mandó teléfono todavía.
    cliente = Cliente(telefono="", canal="telegram", chat_id="55")
    cliente.etapa = EtapaFlujo.TIPO
    cliente.esperando_nit = True
    b.guardar_cliente(cliente)
    assert len(almacen.tablas["Clientes"]) == 1

    # Turno siguiente: mismo chat, ahora SÍ llega el teléfono, y el cliente ya
    # avanzó (identificación validada).
    cliente2 = Cliente(telefono="3105559999", canal="telegram", chat_id="55")
    cliente2.etapa = EtapaFlujo.ASESORIA
    cliente2.esperando_nit = False
    cliente2.id_cliente = "CLI-000099"
    b.guardar_cliente(cliente2)

    assert len(almacen.tablas["Clientes"]) == 1  # no se duplicó
    fila = almacen.tablas["Clientes"][0]
    assert fila["telefono"] == "3105559999"
    assert fila["etapa"] == "ASESORIA"
    assert fila["id_cliente"] == "CLI-000099"

    # Y ahora un turno SIN teléfono (n8n lo omitió de nuevo) debe encontrar
    # la MISMA fila avanzada por chat_id, no una vieja fila atascada en TIPO.
    recargado = b.obtener_cliente_por_chat("telegram", "55")
    assert recargado is not None
    assert recargado.etapa == EtapaFlujo.ASESORIA
    assert recargado.esperando_nit is False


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


def test_reiniciar_conversaciones_vacia_solo_pestanas_de_conversacion():
    """Borra Clientes/Consentimientos/Carritos/Pedidos/Envios/Perfil_Cliente/
    Pagos_Parciales, pero NUNCA Stock_Real ni Clientes_Seguridad ni
    Condiciones_Comerciales — esas son catálogo y base de negocio, no estado
    de conversación."""
    almacen = _FalsoAlmacen()
    almacen.tablas["Clientes"] = [{"telefono": "300"}]
    almacen.tablas["Consentimientos"] = [{"id_cliente": "CLI-1"}]
    almacen.tablas["Carritos"] = [{"telefono": "300"}]
    almacen.tablas["Pedidos"] = [{"pedido_id": "PED-1"}]
    almacen.tablas["Envios"] = [{"pedido_id": "PED-1"}]
    almacen.tablas["Perfil_Cliente"] = [{"id_cliente": "CLI-1"}]
    almacen.tablas["Pagos_Parciales"] = [{"pedido_id": "PED-1"}]
    almacen.tablas["Stock_Real"] = [{"default_code": "X1"}]
    almacen.tablas["Clientes_Seguridad"] = [{"id_cliente": "CLI-1"}]
    almacen.tablas["Condiciones_Comerciales"] = [{"id_cliente": "CLI-1"}]

    b = _backend_con_almacen(almacen)
    borrados = b.reiniciar_conversaciones()

    assert borrados == {
        "Clientes": 1, "Consentimientos": 1, "Carritos": 1, "Pedidos": 1,
        "Envios": 1, "Perfil_Cliente": 1, "Pagos_Parciales": 1,
    }
    for pestana in borrados:
        assert almacen.tablas[pestana] == []
    # Intactos: catálogo y base de negocio.
    assert almacen.tablas["Stock_Real"] == [{"default_code": "X1"}]
    assert almacen.tablas["Clientes_Seguridad"] == [{"id_cliente": "CLI-1"}]
    assert almacen.tablas["Condiciones_Comerciales"] == [{"id_cliente": "CLI-1"}]


def test_reiniciar_conversaciones_no_para_si_una_pestana_falla():
    almacen = _FalsoAlmacen()
    almacen.tablas["Clientes"] = [{"telefono": "300"}]
    b = _backend_con_almacen(almacen)

    original = b._leer

    def _leer_con_fallo(pestana, usar_cache=True, documento_id=None):
        if pestana == "Carritos":
            raise RuntimeError("pestaña no existe")
        return original(pestana, usar_cache=usar_cache, documento_id=documento_id)

    b._leer = _leer_con_fallo  # type: ignore[method-assign]

    borrados = b.reiniciar_conversaciones()
    assert borrados["Carritos"] == -1
    assert borrados["Clientes"] == 1  # el resto sí se procesó


# --- escritura por lotes (catálogos grandes, p.ej. 50k productos de Odoo) ---

def test_lotes_de_escritura_menos_de_un_lote():
    filas = [["a"], ["b"], ["c"]]
    lotes = BackendSheets._lotes_de_escritura(["col"], filas, tam_lote=5000)
    assert lotes == [("A1", [["col"], ["a"], ["b"], ["c"]])]


def test_lotes_de_escritura_sin_filas():
    lotes = BackendSheets._lotes_de_escritura(["col"], [], tam_lote=5000)
    assert lotes == [("A1", [["col"]])]


def test_lotes_de_escritura_exactamente_un_lote():
    filas = [[str(i)] for i in range(5000)]
    lotes = BackendSheets._lotes_de_escritura(["col"], filas, tam_lote=5000)
    assert len(lotes) == 1
    assert lotes[0][0] == "A1"
    assert len(lotes[0][1]) == 5001  # encabezado + 5000 filas


def test_lotes_de_escritura_varios_lotes_cubren_todo_sin_solaparse():
    # 12,345 filas simulando un catálogo grande — verifica que la
    # reconstrucción (ignorando el encabezado) da exactamente las filas
    # originales, en orden, sin huecos ni duplicados, y que los rangos A1
    # de cada lote no se pisan.
    n = 12_345
    filas = [[f"fila-{i}"] for i in range(n)]
    lotes = BackendSheets._lotes_de_escritura(["col"], filas, tam_lote=5000)

    assert len(lotes) == 3  # 5000 + 5000 + 2345
    assert [r for r, _ in lotes] == ["A1", "A5002", "A10002"]

    reconstruido = []
    for rango, valores in lotes:
        cuerpo = valores[1:] if rango == "A1" else valores
        reconstruido.extend(cuerpo)
    assert reconstruido == filas


def test_lotes_de_escritura_producto_real_no_excede_tam_lote():
    """Cada lote (sin contar el encabezado del primero) tiene como máximo
    tam_lote filas — así el payload de cada request de Sheets queda acotado
    sin importar qué tan grande sea el catálogo."""
    filas = [[str(i)] for i in range(50_000)]
    lotes = BackendSheets._lotes_de_escritura(["col"], filas, tam_lote=5000)
    for rango, valores in lotes:
        cuerpo = valores[1:] if rango == "A1" else valores
        assert len(cuerpo) <= 5000
    assert sum(len(v[1:] if r == "A1" else v) for r, v in lotes) == 50_000


# --- agrandar la grilla antes de escribir más allá de su tamaño actual ---
# Regresión de un bug real en vivo: la grilla de Stock_Real tenía 5001 filas
# reservadas; al crecer el catálogo por encima de eso, `values.update` fallaba
# con "exceeds grid limits" en cada flush, sin importar cuántas veces se
# reintentara — nunca se agrandaba la hoja.

class _ApiFalsa:
    """Reemplaza b._api() para simular spreadsheets().get()/batchUpdate()."""

    def __init__(self, sheet_id=42, filas_actuales=5001):
        self.filas_actuales = filas_actuales
        self.sheet_id = sheet_id
        self.batch_update_llamado_con = None
        self._ultima_operacion = ""

    def spreadsheets(self):
        return self

    def get(self, spreadsheetId, fields):
        self._ultima_operacion = "get"
        return self

    def batchUpdate(self, spreadsheetId, body):
        self._ultima_operacion = "batchUpdate"
        self.batch_update_llamado_con = body
        req = body["requests"][0]["updateSheetProperties"]
        self.filas_actuales = req["properties"]["gridProperties"]["rowCount"]
        return self

    def execute(self, num_retries=3):
        if self._ultima_operacion == "batchUpdate":
            return {}
        return {"sheets": [{"properties": {
            "title": "Stock_Real", "sheetId": self.sheet_id,
            "gridProperties": {"rowCount": self.filas_actuales},
        }}]}


def test_asegurar_capacidad_no_agranda_si_ya_alcanza():
    b = BackendSheets(documento_id="doc-test")
    api = _ApiFalsa(filas_actuales=10_000)
    b._api = lambda: api  # type: ignore[method-assign]

    b._asegurar_capacidad("doc-test", "Stock_Real", 5001)
    assert api.batch_update_llamado_con is None  # no hizo falta agrandar


def test_asegurar_capacidad_agranda_cuando_no_alcanza():
    b = BackendSheets(documento_id="doc-test")
    api = _ApiFalsa(filas_actuales=5001)
    b._api = lambda: api  # type: ignore[method-assign]

    b._asegurar_capacidad("doc-test", "Stock_Real", 50_001)
    assert api.batch_update_llamado_con is not None
    nuevo = api.batch_update_llamado_con["requests"][0]["updateSheetProperties"]
    assert nuevo["properties"]["sheetId"] == 42
    assert nuevo["properties"]["gridProperties"]["rowCount"] >= 50_001
    # queda cacheado: una segunda llamada con el mismo tamaño no debe volver
    # a pedir metadata ni agrandar de nuevo.
    api.batch_update_llamado_con = None
    b._asegurar_capacidad("doc-test", "Stock_Real", 50_001)
    assert api.batch_update_llamado_con is None
