"""Fase 1: Habeas Data + identificación.
Fase 2: Tipo de cliente (crédito/contado) + bloqueo por cartera.
"""

from ..backends.memoria import BackendMemoria, FICHAS_SEMILLA
from ..flujo import (
    MENSAJE_HABEAS,
    MENSAJE_RECHAZO,
    MENSAJE_BLOQUEADO_CARTERA,
    MENSAJE_CREDITO_ACTIVO,
    MENSAJE_CONTADO,
    MENSAJE_NIT_INCORRECTO,
    MENSAJE_PEDIR_NIT,
    MENSAJE_TIPO,
    gate_consentimiento,
    gate_nit,
    gate_tipo,
    identificar,
    interpretar_consentimiento,
    interpretar_tipo,
    validar_nit,
)
from ..herramientas.clientes import (
    EntradaConsultarCliente,
    EntradaRegistrarCliente,
    _consultar,
    _registrar,
)
from ..herramientas.registro import Contexto
from ..modelos import Cliente, EstadoCliente, TipoCliente


def test_semilla_tiene_cinco_y_mix_credito():
    assert len(FICHAS_SEMILLA) == 5
    tipos = [f["tipo"] for f in FICHAS_SEMILLA]
    estados = [f["estado"] for f in FICHAS_SEMILLA]
    assert tipos.count(TipoCliente.CREDITO) == 2
    assert tipos.count(TipoCliente.CONTADO) == 3
    assert estados.count(EstadoCliente.BLOQUEADO) == 1
    bloqueado = next(f for f in FICHAS_SEMILLA if f["estado"] == EstadoCliente.BLOQUEADO)
    assert bloqueado["tipo"] == TipoCliente.CREDITO
    assert bloqueado["saldo_deuda"] > 0


def test_interpretar_consentimiento():
    assert interpretar_consentimiento("Acepto") is True
    assert interpretar_consentimiento("sí") is True
    assert interpretar_consentimiento("autorizo") is True
    assert interpretar_consentimiento("No acepto") is False
    assert interpretar_consentimiento("no") is False
    assert interpretar_consentimiento("hola, busco balatas") is None


def test_sin_consentimiento_no_avanza(backend):
    cliente = Cliente(canal="telegram", chat_id="99")
    r = gate_consentimiento(backend, cliente, "hola, quiero un filtro")
    assert r.bloquear
    assert "1581" in r.texto or "Acepto" in r.texto
    assert r.texto == MENSAJE_HABEAS
    assert not cliente.consentimiento_aceptado


def test_rechazo_cierra(backend):
    cliente = Cliente(canal="telegram", chat_id="100")
    r = gate_consentimiento(backend, cliente, "No acepto")
    assert r.bloquear
    assert r.texto == MENSAJE_RECHAZO
    cons = backend.listar_consentimientos()
    assert len(cons) == 1
    assert cons[0].aceptado is False
    # Un segundo mensaje de venta sigue bloqueado
    r2 = gate_consentimiento(backend, cliente, "entonces véndame balatas")
    assert r2.bloquear


def test_acepta_y_reconoce_por_nombre(backend):
    cliente = Cliente(
        canal="telegram", chat_id="101", telefono="3105551001", nombre="Carlos Mendoza"
    )
    r = gate_consentimiento(backend, cliente, "Acepto")
    assert not r.bloquear
    assert cliente.consentimiento_aceptado
    cliente = identificar(backend, cliente)
    assert cliente.id_cliente == "CLI-000001"
    assert cliente.nombre == "Carlos Mendoza"
    assert cliente.tipo == TipoCliente.CREDITO
    assert cliente.estado_cliente == EstadoCliente.ACTIVO


def test_acepta_y_reconoce_por_celular(backend):
    cliente = Cliente(canal="telegram", chat_id="102", telefono="3105551002")
    gate_consentimiento(backend, cliente, "Acepto")
    cliente = identificar(backend, cliente)
    assert cliente.nombre == "Lucía Restrepo"
    assert cliente.estado_cliente == EstadoCliente.BLOQUEADO


def test_cliente_nuevo_se_crea(config, backend):
    cliente = Cliente(
        canal="telegram", chat_id="103", telefono="3209990001", consentimiento_aceptado=True
    )
    ctx = Contexto(config=config, backend=backend, cliente=cliente)
    salida = _registrar(
        EntradaRegistrarCliente(
            nombre="Pedro Nuevo",
            direccion="Cl 1 #1-1",
            correo="pedro.nuevo.demo@gmail.com",
            ciudad="Bogotá",
        ),
        ctx,
    )
    assert "CLI-" in salida
    ficha = backend.obtener_ficha_por_celular("3209990001")
    assert ficha is not None
    assert ficha.nombre == "Pedro Nuevo"
    assert ficha.tipo == TipoCliente.CONTADO


def test_no_crea_sin_consentimiento(config, backend):
    cliente = Cliente(canal="telegram", chat_id="104", telefono="3209990002")
    ctx = Contexto(config=config, backend=backend, cliente=cliente)
    salida = _registrar(EntradaRegistrarCliente(nombre="Intruso"), ctx)
    assert "autorización" in salida.lower() or "habeas" in salida.lower()
    assert backend.obtener_ficha_por_celular("3209990002") is None


def test_consultar_por_nombre(config, backend):
    cliente = Cliente(canal="telegram", chat_id="105", consentimiento_aceptado=True)
    ctx = Contexto(config=config, backend=backend, cliente=cliente)
    salida = _consultar(EntradaConsultarCliente(nombre="María Fernanda"), ctx)
    assert "CLI-000004" in salida
    assert "María Fernanda" in salida


def test_no_duplica_ficha_existente(config, backend):
    n = len(backend.listar_fichas())
    cliente = Cliente(
        canal="telegram", chat_id="106", telefono="3105551003", consentimiento_aceptado=True
    )
    ctx = Contexto(config=config, backend=backend, cliente=cliente)
    _registrar(EntradaRegistrarCliente(nombre="Andrés Quintero"), ctx)
    assert len(backend.listar_fichas()) == n


# --- Fase 2: Tipo de cliente + bloqueo por cartera ---

def test_interpretar_tipo():
    assert interpretar_tipo("Crédito") == "credito"
    assert interpretar_tipo("crédito") == "credito"
    assert interpretar_tipo("fiado") == "credito"
    assert interpretar_tipo("Contado") == "contado"
    assert interpretar_tipo("efectivo") == "contado"
    assert interpretar_tipo("pago") == "contado"
    assert interpretar_tipo("hola") is None
    assert interpretar_tipo("") is None


def test_validar_nit(backend):
    # Cliente Carlos Mendoza (CLI-000001) tiene NIT 900123456
    cliente = Cliente(canal="telegram", chat_id="200", telefono="3105551001")
    gate_consentimiento(backend, cliente, "Acepto")
    identificar(backend, cliente)
    assert cliente.nit == "900123456"
    assert validar_nit(backend, "900123456", cliente) is True
    assert validar_nit(backend, "9001234567", cliente) is False  # con dígito
    assert validar_nit(backend, "123", cliente) is False
    assert validar_nit(backend, "", cliente) is False


def test_gate_tipo_credito_activo(backend):
    """Carlos Mendoza: crédito ACTIVO → pide NIT, valida, avanza a ASESORIA."""
    cliente = Cliente(canal="telegram", chat_id="201", telefono="3105551001")
    gate_consentimiento(backend, cliente, "Acepto")
    identificar(backend, cliente)
    assert cliente.tipo == TipoCliente.CREDITO
    assert cliente.estado_cliente == EstadoCliente.ACTIVO

    # Primera llamada: pregunta tipo
    r = gate_tipo(backend, cliente, "hola")
    assert r.bloquear
    assert r.texto == MENSAJE_TIPO
    assert cliente.etapa.value == "TIPO"

    # Responde "Crédito" → pide NIT
    r = gate_tipo(backend, cliente, "Crédito")
    assert r.bloquear
    assert r.texto == MENSAJE_PEDIR_NIT
    # cliente.tipo queda en None como flag de "esperando NIT"

    # Envía NIT correcto → valida y avanza
    r = gate_nit(backend, cliente, "900123456")
    assert not r.bloquear
    assert "cupo de crédito disponible" in r.texto
    assert "5,000,000" in r.texto.replace(".", ",")  # cupo de Carlos
    assert cliente.etapa.value == "ASESORIA"


def test_gate_tipo_credito_bloqueado(backend):
    """Lucía Restrepo: crédito BLOQUEADO → pide NIT, valida, BLOQUEA con mensaje Cartera."""
    cliente = Cliente(canal="telegram", chat_id="202", telefono="3105551002")
    gate_consentimiento(backend, cliente, "Acepto")
    identificar(backend, cliente)
    assert cliente.tipo == TipoCliente.CREDITO
    assert cliente.estado_cliente == EstadoCliente.BLOQUEADO
    assert cliente.saldo_deuda > 0

    # Primera llamada: pregunta tipo
    r = gate_tipo(backend, cliente, "hola")
    assert r.bloquear
    assert r.texto == MENSAJE_TIPO
    assert cliente.etapa.value == "TIPO"

    # Responde "Crédito" → pide NIT
    r = gate_tipo(backend, cliente, "Crédito")
    assert r.bloquear
    assert r.texto == MENSAJE_PEDIR_NIT

    # Envía NIT correcto → valida pero está BLOQUEADO
    r = gate_nit(backend, cliente, "901987654")
    assert r.bloquear
    assert "bloqueada por cartera" in r.texto.lower()
    assert "2,800,000" in r.texto.replace(".", ",")  # saldo de Lucía
    assert "Cartera" in r.texto
    # Se queda en TIPO bloqueado, no avanza a ASESORIA


def test_gate_tipo_contado(backend):
    """Andrés Quintero: CONTADO → avanza directo a ASESORIA sin pedir NIT."""
    cliente = Cliente(canal="telegram", chat_id="203", telefono="3105551003")
    gate_consentimiento(backend, cliente, "Acepto")
    identificar(backend, cliente)
    assert cliente.tipo == TipoCliente.CONTADO

    # Primera llamada: pregunta tipo
    r = gate_tipo(backend, cliente, "hola")
    assert r.bloquear
    assert r.texto == MENSAJE_TIPO
    assert cliente.etapa.value == "TIPO"

    # Responde "Contado" → avanza directo a ASESORIA
    r = gate_tipo(backend, cliente, "Contado")
    assert not r.bloquear
    assert r.texto == MENSAJE_CONTADO
    assert cliente.etapa.value == "ASESORIA"


def test_gate_nit_invalido(backend):
    """NIT incorrecto → pide de nuevo."""
    cliente = Cliente(canal="telegram", chat_id="204", telefono="3105551001")
    gate_consentimiento(backend, cliente, "Acepto")
    identificar(backend, cliente)
    gate_tipo(backend, cliente, "hola")  # entra a TIPO, pregunta crédito/contado
    gate_tipo(backend, cliente, "Crédito")  # ahora sí pide NIT
    assert cliente.esperando_nit is True
    r = gate_nit(backend, cliente, "111111111")
    assert r.bloquear
    assert r.texto == MENSAJE_NIT_INCORRECTO
    assert cliente.esperando_nit is True  # sigue esperando, no se limpia con NIT malo


def test_gate_nit_escape_tras_max_intentos(backend):
    """Tras 3 NITs malos no se queda en bucle: sale de contado y no bloquea."""
    cliente = Cliente(canal="telegram", chat_id="207", telefono="3105551001")
    gate_consentimiento(backend, cliente, "Acepto")
    identificar(backend, cliente)
    gate_tipo(backend, cliente, "hola")
    gate_tipo(backend, cliente, "Crédito")
    assert cliente.esperando_nit is True

    r1 = gate_nit(backend, cliente, "111111111")
    assert r1.bloquear and cliente.esperando_nit is True
    r2 = gate_nit(backend, cliente, "222222222")
    assert r2.bloquear and cliente.esperando_nit is True
    r3 = gate_nit(backend, cliente, "333333333")
    # Tercer fallo: salida del bucle
    assert not r3.bloquear
    assert cliente.esperando_nit is False
    assert cliente.tipo.value == "contado"
    assert cliente.etapa.value == "ASESORIA"


def test_gate_tipo_sin_consentimiento_no_ejecuta(backend):
    """Sin consentimiento, gate_tipo no debe ejecutarse (lo bloquea gate_consentimiento)."""
    cliente = Cliente(canal="telegram", chat_id="205", telefono="3105551001")
    r = gate_consentimiento(backend, cliente, "Crédito")
    assert r.bloquear
    assert "1581" in r.texto or "Acepto" in r.texto


def test_gate_nit_adopta_ficha_por_nit_desde_numero_no_identificado(backend):
    """Autoregistro para demo: un número NUEVO (no en la base) que escribe el
    NIT de un cliente ya sembrado 'se convierte' en ese cliente. Es lo que
    permite, desde un solo Telegram, vivir distintos casos según el NIT que se
    escriba — sin esto, un número desconocido nunca podría probar crédito."""
    numero_nuevo = "3009998888"  # no está en FICHAS_SEMILLA
    cliente = Cliente(canal="telegram", chat_id="300", telefono=numero_nuevo)
    gate_consentimiento(backend, cliente, "Acepto")
    identificar(backend, cliente)  # sin ficha por teléfono: sigue anónimo
    assert cliente.id_cliente == ""

    gate_tipo(backend, cliente, "hola")       # entra a TIPO
    gate_tipo(backend, cliente, "Crédito")    # pide NIT
    assert cliente.esperando_nit is True

    # NIT de CLI-000001 (Carlos Mendoza, crédito activo, cupo 5.000.000)
    r = gate_nit(backend, cliente, "900123456")
    assert not r.bloquear
    assert cliente.id_cliente == "CLI-000001"
    assert cliente.tipo.value == "credito"
    assert cliente.cupo_credito == 5_000_000
    assert cliente.etapa.value == "ASESORIA"


def test_gate_nit_no_adopta_ficha_si_ya_esta_identificado_por_telefono(backend):
    """Producción/WhatsApp: si el teléfono YA resolvió una ficha (identificar
    ya la cargó), un NIT ajeno no debe poder 'robar' otra identidad — solo se
    valida contra el NIT de la ficha ya cargada."""
    cliente = Cliente(canal="telegram", chat_id="301", telefono="3105551001")  # CLI-000001
    gate_consentimiento(backend, cliente, "Acepto")
    identificar(backend, cliente)
    assert cliente.id_cliente == "CLI-000001"

    gate_tipo(backend, cliente, "hola")
    gate_tipo(backend, cliente, "Crédito")
    # Intenta con el NIT de OTRO cliente sembrado (CLI-000002).
    r = gate_nit(backend, cliente, "901987654")
    assert r.bloquear
    assert r.texto == MENSAJE_NIT_INCORRECTO
    assert cliente.id_cliente == "CLI-000001"  # no cambió de identidad


def test_gate_tipo_idempotente_ya_en_asesoria(backend):
    """Si ya está en ASESORIA, gate_tipo no vuelve a preguntar."""
    cliente = Cliente(canal="telegram", chat_id="206", telefono="3105551001")
    gate_consentimiento(backend, cliente, "Acepto")
    identificar(backend, cliente)
    gate_tipo(backend, cliente, "hola")  # entra a TIPO
    gate_tipo(backend, cliente, "Crédito")  # pide NIT
    gate_nit(backend, cliente, "900123456")
    assert cliente.etapa.value == "ASESORIA"

    # Segunda llamada a gate_tipo no debe bloquear
    r = gate_tipo(backend, cliente, "lo que sea")
    assert not r.bloquear
    assert r.texto == ""
