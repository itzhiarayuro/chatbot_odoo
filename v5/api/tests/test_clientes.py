"""Fase 1: Habeas Data + identificación.
Fase 2: Tipo de cliente (crédito/contado) + bloqueo por cartera.
"""

import pytest

from ..backends.memoria import BackendMemoria, FICHAS_SEMILLA
from ..flujo import (
    MENSAJE_HABEAS,
    MENSAJE_RECHAZO,
    MENSAJE_BLOQUEADO_CARTERA,
    MENSAJE_CONFIRMAR_NUEVO,
    MENSAJE_IDENTIFICACION_OK,
    MENSAJE_NIT_INCORRECTO,
    MENSAJE_PEDIR_ID,
    MENSAJE_PEDIR_TIPO_DOCUMENTO,
    MENSAJE_REGISTRO_CIUDAD,
    MENSAJE_REGISTRO_CORREO,
    MENSAJE_REGISTRO_LISTO,
    MENSAJE_REGISTRO_NOMBRE,
    gate_consentimiento,
    gate_identificacion,
    gate_nit,
    gate_registro,
    identificar,
    interpretar_consentimiento,
    interpretar_tipo_documento,
    validar_nit,
)
from ..config import Config
from ..herramientas.clientes import (
    EntradaConsultarCliente,
    EntradaRegistrarCliente,
    _consultar,
    _registrar,
)
from ..herramientas.registro import Contexto
from ..modelos import Cliente, EstadoCliente, FichaCliente, TipoCliente, TipoDocumento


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
    assert interpretar_consentimiento("si") is True
    assert interpretar_consentimiento("autorizo") is True
    assert interpretar_consentimiento("No acepto") is False
    assert interpretar_consentimiento("no") is False
    assert interpretar_consentimiento("hola, busco balatas") is None


def test_interpretar_consentimiento_coloquial_y_typos():
    # Bug 2: variantes coloquiales/typos que deben contar como aceptación.
    for t in ["yes", "ok", "OK!", "sisas", "sisaz", "dale", "listo", "vale",
              "bueno", "de una", "claro que sí", "sip", "aceto", "acepro",
              "Sí, acepto el tratamiento", "confirmo"]:
        assert interpretar_consentimiento(t) is True, t


def test_interpretar_consentimiento_conjugaciones_plurales():
    """Bug reportado: 'si aceptamos' (plural, 'nosotros') no se reconocía —
    solo se comparaba contra 'acepto' (singular, 'yo') como substring, y
    'acepto' NO es substring de 'aceptamos' (difieren en la 6a letra). El bot
    repetía la pregunta de Habeas Data en bucle aunque el cliente ya había
    aceptado."""
    assert interpretar_consentimiento("si aceptamos") is True
    assert interpretar_consentimiento("si, aceptamos") is True
    assert interpretar_consentimiento("aceptamos") is True
    assert interpretar_consentimiento("autorizamos el tratamiento") is True
    assert interpretar_consentimiento("no aceptamos") is False
    assert interpretar_consentimiento("no, no aceptamos") is False


def test_interpretar_consentimiento_no_acepta_ambiguos_ni_rechazos():
    # Nunca acepta por error: lo ambiguo queda en None (el gate re-pregunta) y
    # los rechazos, aunque contengan un "sí" adentro, se leen como rechazo.
    assert interpretar_consentimiento("no gracias") is False
    assert interpretar_consentimiento("negativo") is False
    assert interpretar_consentimiento("no estoy de acuerdo") is False
    assert interpretar_consentimiento("tal vez") is None
    assert interpretar_consentimiento("qué es eso") is None
    assert interpretar_consentimiento("") is None


def test_sin_consentimiento_no_avanza(backend):
    cliente = Cliente(canal="telegram", chat_id="99")
    r = gate_consentimiento(backend, cliente, "hola, quiero un filtro")
    assert r.bloquear
    assert "1581" in r.texto or "Acepto" in r.texto
    assert r.texto == MENSAJE_HABEAS
    assert not cliente.consentimiento_aceptado


def test_si_acepta_tratamiento_datos(backend):
    cliente = Cliente(canal="telegram", chat_id="99-si")

    gate_consentimiento(backend, cliente, "hola")
    r = gate_consentimiento(backend, cliente, "si")

    assert not r.bloquear
    assert cliente.consentimiento_aceptado is True


def test_rechazo_cierra(backend):
    cliente = Cliente(canal="telegram", chat_id="100")
    r = gate_consentimiento(backend, cliente, "No acepto")
    assert r.bloquear
    assert r.texto == MENSAJE_RECHAZO
    cons = backend.listar_consentimientos()
    assert len(cons) == 1
    assert cons[0].aceptado is False
    assert cliente.oferta_reenvio_habeas is True
    # Un segundo mensaje de venta sigue bloqueado (recuerda la oferta)
    r2 = gate_consentimiento(backend, cliente, "entonces véndame balatas")
    assert r2.bloquear


def test_rechazo_luego_reenvio_muestra_habeas_de_nuevo(backend):
    """Tras rechazar, un 'Sí' a la oferta de reenvío muestra el Habeas Data
    real (no acepta a ciegas solo por haber dicho 'sí' a la oferta)."""
    cliente = Cliente(canal="telegram", chat_id="108")
    gate_consentimiento(backend, cliente, "No acepto")
    assert cliente.oferta_reenvio_habeas is True

    r = gate_consentimiento(backend, cliente, "Sí")
    assert r.bloquear
    assert r.texto == MENSAJE_HABEAS
    assert cliente.oferta_reenvio_habeas is False
    assert cliente.consentimiento_aceptado is False  # todavía no aceptó los términos

    r2 = gate_consentimiento(backend, cliente, "Acepto")
    assert not r2.bloquear
    assert cliente.consentimiento_aceptado is True


def test_rechazo_luego_declina_reenvio_remite_a_telefono(backend):
    """Un 'No' a la oferta de reenvío cierra con el teléfono de contacto."""
    config = Config(negocio_telefono="3001234567")
    cliente = Cliente(canal="telegram", chat_id="109")
    gate_consentimiento(backend, cliente, "No acepto", config)
    assert cliente.oferta_reenvio_habeas is True

    r = gate_consentimiento(backend, cliente, "No", config)
    assert r.bloquear
    assert "3001234567" in r.texto
    assert cliente.oferta_reenvio_habeas is False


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


def test_consultar_no_adopta_la_ficha_de_otro_por_nombre(config, backend):
    """Agujero de seguridad real: `_consultar` caía a buscar por el nombre que
    proponía el MODELO cuando el teléfono no daba ficha —el caso normal de un
    desconocido— y `obtener_ficha_por_nombre` hace match por substring en
    ambas direcciones más difuso. Un "búscame, soy Mendoza" por WhatsApp
    adoptaba la ficha completa de Carlos Mendoza (nombre, correo, dirección,
    cupo de crédito, historial) saltándose los cuatro gates deterministas.

    Ahora, sin teléfono en el contexto, no se mira la base: se pide el número.
    """
    cliente = Cliente(canal="telegram", chat_id="105", consentimiento_aceptado=True)
    ctx = Contexto(config=config, backend=backend, cliente=cliente)

    salida = _consultar(EntradaConsultarCliente(), ctx)

    assert "PEDIR_TELEFONO" in salida
    assert "CLI-000004" not in salida, "no se puede filtrar el id de otro cliente"
    assert not cliente.id_cliente, "no se puede adoptar la ficha de otro"
    assert not cliente.correo and cliente.cupo_credito == 0.0


def test_consultar_si_encuentra_la_ficha_del_telefono_del_canal(config, backend):
    """El camino legítimo sigue intacto: el celular por el que escribe."""
    cliente = Cliente(canal="telegram", chat_id="105", telefono="3105551001",
                      consentimiento_aceptado=True)
    ctx = Contexto(config=config, backend=backend, cliente=cliente)

    salida = _consultar(EntradaConsultarCliente(), ctx)

    assert "Cliente conocido" in salida
    assert cliente.id_cliente


def test_no_duplica_ficha_existente(config, backend):
    n = len(backend.listar_fichas())
    cliente = Cliente(
        canal="telegram", chat_id="106", telefono="3105551003", consentimiento_aceptado=True
    )
    ctx = Contexto(config=config, backend=backend, cliente=cliente)
    _registrar(EntradaRegistrarCliente(nombre="Andrés Quintero"), ctx)
    assert len(backend.listar_fichas()) == n


# --- Fase 2: identificación (cédula/NIT) + tipo resuelto internamente ---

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


def test_gate_identificacion_credito_activo(backend):
    """Carlos Mendoza: crédito ACTIVO — se pide un solo dato (identificación),
    se valida contra la ficha y se avanza a ASESORIA sin anunciar el tipo."""
    cliente = Cliente(canal="telegram", chat_id="201", telefono="3105551001")
    gate_consentimiento(backend, cliente, "Acepto")
    identificar(backend, cliente)
    assert cliente.tipo == TipoCliente.CREDITO
    assert cliente.estado_cliente == EstadoCliente.ACTIVO

    # Primera llamada: pide la identificación (no pregunta crédito/contado)
    r = gate_identificacion(backend, cliente, "hola")
    assert r.bloquear
    assert r.texto == MENSAJE_PEDIR_ID
    assert cliente.etapa.value == "TIPO"
    assert cliente.esperando_nit is True

    # Envía el NIT correcto → valida y avanza, sin mencionar "crédito"
    r = gate_nit(backend, cliente, "900123456")
    assert not r.bloquear
    assert r.texto == MENSAJE_IDENTIFICACION_OK
    assert "credito" not in r.texto.lower() and "crédito" not in r.texto.lower()
    assert cliente.etapa.value == "ASESORIA"
    assert cliente.tipo == TipoCliente.CREDITO  # conocido internamente
    assert cliente.cupo_credito == 5_000_000


def test_gate_identificacion_credito_bloqueado(backend):
    """Lucía Restrepo: crédito BLOQUEADO → valida el NIT pero BLOQUEA con
    mensaje de Cartera (este sí se le informa, es operativo)."""
    cliente = Cliente(canal="telegram", chat_id="202", telefono="3105551002")
    gate_consentimiento(backend, cliente, "Acepto")
    identificar(backend, cliente)
    assert cliente.tipo == TipoCliente.CREDITO
    assert cliente.estado_cliente == EstadoCliente.BLOQUEADO
    assert cliente.saldo_deuda > 0

    r = gate_identificacion(backend, cliente, "hola")
    assert r.bloquear
    assert r.texto == MENSAJE_PEDIR_ID
    assert cliente.etapa.value == "TIPO"

    r = gate_nit(backend, cliente, "901987654")
    assert r.bloquear
    assert "bloqueada por cartera" in r.texto.lower()
    assert "2,800,000" in r.texto.replace(".", ",")  # saldo de Lucía
    assert "Cartera" in r.texto


def test_gate_identificacion_contado(backend):
    """Andrés Quintero: CONTADO — mismo flujo de una sola pregunta, mismo
    mensaje genérico de salida (no revela el tipo)."""
    cliente = Cliente(canal="telegram", chat_id="203", telefono="3105551003")
    gate_consentimiento(backend, cliente, "Acepto")
    identificar(backend, cliente)
    assert cliente.tipo == TipoCliente.CONTADO

    r = gate_identificacion(backend, cliente, "hola")
    assert r.bloquear
    assert r.texto == MENSAJE_PEDIR_ID
    assert cliente.etapa.value == "TIPO"

    r = gate_nit(backend, cliente, "800111222")
    assert not r.bloquear
    assert r.texto == MENSAJE_IDENTIFICACION_OK
    assert cliente.etapa.value == "ASESORIA"


def test_gate_nit_invalido_con_identidad_conocida(backend):
    """Cliente ya identificado por teléfono, escribe un número que no es el
    suyo → se trata como typo y se reintenta (no arranca registro)."""
    cliente = Cliente(canal="telegram", chat_id="204", telefono="3105551001")
    gate_consentimiento(backend, cliente, "Acepto")
    identificar(backend, cliente)
    gate_identificacion(backend, cliente, "hola")  # entra a TIPO, pide identificación
    assert cliente.esperando_nit is True
    r = gate_nit(backend, cliente, "111111111")
    assert r.bloquear
    assert r.texto == MENSAJE_NIT_INCORRECTO
    assert cliente.esperando_nit is True  # sigue esperando, no se limpia con NIT malo
    assert cliente.etapa.value == "TIPO"  # no arrancó registro


def test_gate_nit_escape_tras_max_intentos(backend):
    """Tras 3 números malos (identidad ya conocida) no se queda en bucle."""
    cliente = Cliente(canal="telegram", chat_id="207", telefono="3105551001")
    gate_consentimiento(backend, cliente, "Acepto")
    identificar(backend, cliente)
    gate_identificacion(backend, cliente, "hola")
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


def test_gate_identificacion_sin_consentimiento_no_ejecuta(backend):
    """Sin consentimiento, gate_identificacion no debe ejecutarse (lo bloquea
    gate_consentimiento)."""
    cliente = Cliente(canal="telegram", chat_id="205", telefono="3105551001")
    r = gate_consentimiento(backend, cliente, "900123456")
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

    gate_identificacion(backend, cliente, "hola")  # entra a TIPO, pregunta tipo de documento
    assert cliente.esperando_tipo_documento is True
    gate_identificacion(backend, cliente, "nit")  # declara y ahora sí pide el número
    assert cliente.esperando_nit is True

    # NIT de CLI-000001 (Carlos Mendoza, crédito activo, cupo 5.000.000)
    r = gate_nit(backend, cliente, "900123456")
    assert not r.bloquear
    assert r.texto == MENSAJE_IDENTIFICACION_OK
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

    gate_identificacion(backend, cliente, "hola")
    # Intenta con el NIT de OTRO cliente sembrado (CLI-000002).
    r = gate_nit(backend, cliente, "901987654")
    assert r.bloquear
    assert r.texto == MENSAJE_NIT_INCORRECTO
    assert cliente.id_cliente == "CLI-000001"  # no cambió de identidad


def test_gate_identificacion_idempotente_ya_en_asesoria(backend):
    """Si ya está en ASESORIA, gate_identificacion no vuelve a preguntar."""
    cliente = Cliente(canal="telegram", chat_id="206", telefono="3105551001")
    gate_consentimiento(backend, cliente, "Acepto")
    identificar(backend, cliente)
    gate_identificacion(backend, cliente, "hola")  # entra a TIPO
    gate_nit(backend, cliente, "900123456")
    assert cliente.etapa.value == "ASESORIA"

    # Segunda llamada no debe bloquear
    r = gate_identificacion(backend, cliente, "lo que sea")
    assert not r.bloquear
    assert r.texto == ""


# --- Fase 2b: registro cuando la identificación no está en la base ---

def test_gate_nit_no_encontrado_pregunta_si_es_nuevo(backend):
    """Número nuevo, identificación que no está en la base → pregunta si es
    cliente nuevo en vez de asumirlo (puede ser un typo)."""
    cliente = Cliente(canal="telegram", chat_id="400", telefono="3001112222")
    gate_consentimiento(backend, cliente, "Acepto")
    identificar(backend, cliente)
    gate_identificacion(backend, cliente, "hola")
    assert cliente.esperando_tipo_documento is True
    gate_identificacion(backend, cliente, "cedula")
    assert cliente.esperando_nit is True

    r = gate_nit(backend, cliente, "1234567890")
    assert r.bloquear
    assert r.texto == MENSAJE_CONFIRMAR_NUEVO
    assert cliente.confirmar_nuevo is True
    assert cliente.etapa.value != "REGISTRO"  # todavía no arranca el registro


def test_gate_nit_confirma_nuevo_arranca_registro(backend):
    cliente = Cliente(canal="telegram", chat_id="403", telefono="3001114444")
    gate_consentimiento(backend, cliente, "Acepto")
    identificar(backend, cliente)
    gate_identificacion(backend, cliente, "hola")
    gate_identificacion(backend, cliente, "cedula")
    gate_nit(backend, cliente, "1234567890")
    assert cliente.confirmar_nuevo is True

    r = gate_nit(backend, cliente, "Sí")
    assert r.bloquear
    assert r.texto == MENSAJE_REGISTRO_NOMBRE
    assert cliente.etapa.value == "REGISTRO"
    assert cliente.registro_paso == "nombre"
    assert cliente.confirmar_nuevo is False


def test_gate_nit_confirmar_nuevo_reconoce_negacion_coloquial(backend):
    """Bug reportado: al preguntar '¿es cliente nuevo?', respuestas como
    'nope' o 'para nada, no soy cliente nuevo' no se reconocían (esa
    pregunta reusaba interpretar_consentimiento, pensado para '¿acepta el
    tratamiento de datos?' — esas frases no contienen 'acepto'/'autorizo')
    y el bot repetía la pregunta sin salida."""
    cliente = Cliente(canal="telegram", chat_id="405", telefono="3001115556")
    gate_consentimiento(backend, cliente, "Acepto")
    identificar(backend, cliente)
    gate_identificacion(backend, cliente, "hola")
    gate_identificacion(backend, cliente, "nit")
    gate_nit(backend, cliente, "1234567890")
    assert cliente.confirmar_nuevo is True

    r = gate_nit(backend, cliente, "para nada no soy cliente nuevo")
    assert cliente.confirmar_nuevo is False
    assert r.texto == MENSAJE_PEDIR_TIPO_DOCUMENTO


def test_gate_nit_no_es_nuevo_deja_reintentar(backend):
    """Si dice que NO es cliente nuevo, se le deja reintentar (era un typo)
    en vez de forzarlo a un registro que no le corresponde — y se reinicia
    también la pregunta de tipo de documento, no solo el número: si el typo
    fue el tipo (dijo NIT y era cédula), reintentar el mismo número con el
    mismo tipo equivocado nunca iba a encontrar la ficha."""
    cliente = Cliente(canal="telegram", chat_id="404", telefono="3001115555")
    gate_consentimiento(backend, cliente, "Acepto")
    identificar(backend, cliente)
    gate_identificacion(backend, cliente, "hola")
    gate_identificacion(backend, cliente, "nit")
    gate_nit(backend, cliente, "1234567890")
    assert cliente.confirmar_nuevo is True

    r = gate_nit(backend, cliente, "No")
    assert r.bloquear
    assert r.texto == MENSAJE_PEDIR_TIPO_DOCUMENTO
    assert cliente.confirmar_nuevo is False
    assert cliente.etapa.value != "REGISTRO"
    assert cliente.esperando_nit is False
    assert cliente.esperando_tipo_documento is True
    assert cliente.tipo_documento_declarado is None

    # Esta vez declara el tipo correcto (era cédula, no NIT) y sí acierta el
    # número real de un cliente sembrado por cédula.
    gate_identificacion(backend, cliente, "cedula")
    r2 = gate_nit(backend, cliente, "521234567")
    assert not r2.bloquear
    assert cliente.id_cliente != ""


def test_gate_registro_flujo_completo(backend):
    """Las tres preguntas mínimas, en orden, terminan en ASESORIA de contado
    y sin volver a pedir KYC (no hay ficha contra la cual verificar)."""
    cliente = Cliente(canal="telegram", chat_id="401", telefono="3001113333")
    gate_consentimiento(backend, cliente, "Acepto")
    identificar(backend, cliente)
    gate_identificacion(backend, cliente, "hola")
    gate_identificacion(backend, cliente, "cedula")
    gate_nit(backend, cliente, "9998887770")  # no está en la base
    gate_nit(backend, cliente, "Sí")  # confirma que es cliente nuevo → registro
    assert cliente.etapa.value == "REGISTRO"

    r = gate_registro(backend, cliente, "Taller El Motor SAS")
    assert r.bloquear
    assert r.texto == MENSAJE_REGISTRO_CIUDAD
    assert cliente.nombre == "Taller El Motor SAS"
    assert cliente.registro_paso == "ciudad"

    r = gate_registro(backend, cliente, "Medellín")
    assert r.bloquear
    assert r.texto == MENSAJE_REGISTRO_CORREO
    assert cliente.ciudad == "Medellín"
    assert cliente.registro_paso == "correo"

    r = gate_registro(backend, cliente, "taller@ejemplo.com")
    assert not r.bloquear
    assert r.texto == MENSAJE_REGISTRO_LISTO
    assert cliente.correo == "taller@ejemplo.com"
    assert cliente.registro_paso == ""
    assert cliente.etapa.value == "ASESORIA"
    assert cliente.tipo == TipoCliente.CONTADO  # nunca se autoconcede crédito
    assert cliente.id_cliente != ""
    assert cliente.kyc_verificado is True


def test_registro_no_se_corrompe_si_nombre_coincide_con_ficha_ajena(backend):
    """Cada turno real (main.py) llama a `identificar` antes de cualquier
    gate. Si durante el registro el cliente escribe un nombre que hace match
    por substring con una ficha YA cargada (ver obtener_ficha_por_nombre,
    p.ej. "Carlos" coincide con "Carlos Mendoza"), `identificar` no debe
    pisarle la identidad a mitad de registro — si no, el bot queda repitiendo
    la misma pregunta (la ficha ajena vuelve a aplicarse en cada turno y
    nunca hay id_cliente propio con el que avanzar)."""
    cliente = Cliente(canal="telegram", chat_id="410", telefono="3001116666")
    gate_consentimiento(backend, cliente, "Acepto")
    identificar(backend, cliente)
    gate_identificacion(backend, cliente, "hola")
    gate_identificacion(backend, cliente, "cedula")
    gate_nit(backend, cliente, "9998887771")  # no está en la base
    gate_nit(backend, cliente, "Sí")
    assert cliente.etapa.value == "REGISTRO"

    # "Carlos" coincide por substring con "Carlos Mendoza" (CLI-000001, ya
    # cargado en FICHAS_SEMILLA) — antes del fix, el siguiente `identificar`
    # adoptaba esa ficha ajena a mitad de registro.
    r = gate_registro(backend, cliente, "Carlos")
    assert r.texto == MENSAJE_REGISTRO_CIUDAD
    cliente = identificar(backend, cliente)  # simula el siguiente turno real
    assert cliente.id_cliente == ""  # sigue sin ficha propia, no adoptó la de Carlos
    assert cliente.telefono == "3001116666"  # no se lo reemplazó el celular de Carlos

    r2 = gate_registro(backend, cliente, "Medellín")
    assert r2.bloquear
    assert r2.texto == MENSAJE_REGISTRO_CORREO  # avanzó, no repitió la ciudad
    assert cliente.ciudad == "Medellín"
    assert cliente.registro_paso == "correo"

    cliente = identificar(backend, cliente)  # otro turno más, sigue sin corromperse
    r3 = gate_registro(backend, cliente, "carlos@ejemplo.com")
    assert not r3.bloquear
    assert r3.texto == MENSAJE_REGISTRO_LISTO
    assert cliente.nombre == "Carlos"  # su propio nombre, no "Carlos Mendoza"
    assert cliente.id_cliente != "CLI-000001"


def test_gate_registro_no_ejecuta_fuera_de_etapa_registro(backend):
    cliente = Cliente(canal="telegram", chat_id="402", telefono="3105551001")
    gate_consentimiento(backend, cliente, "Acepto")
    identificar(backend, cliente)
    gate_identificacion(backend, cliente, "hola")
    gate_nit(backend, cliente, "900123456")  # ficha encontrada, no entra a registro
    assert cliente.etapa.value == "ASESORIA"

    r = gate_registro(backend, cliente, "lo que sea")
    assert not r.bloquear
    assert r.texto == ""


# --- Colisión cédula/NIT: mismo número, dos clientes distintos ---------------


def test_interpretar_tipo_documento():
    assert interpretar_tipo_documento("cedula") is TipoDocumento.CEDULA
    assert interpretar_tipo_documento("CC") is TipoDocumento.CEDULA
    assert interpretar_tipo_documento("es mi cédula") is TipoDocumento.CEDULA
    assert interpretar_tipo_documento("nit") is TipoDocumento.NIT
    assert interpretar_tipo_documento("es el NIT de la empresa") is TipoDocumento.NIT
    assert interpretar_tipo_documento("no sé") is None
    assert interpretar_tipo_documento("") is None


def test_gate_identificacion_pregunta_tipo_documento_antes_del_numero(backend):
    """Cuando el teléfono no identifica al cliente (Telegram, demo), se
    pregunta cédula/NIT ANTES de pedir el número — no reactivamente."""
    cliente = Cliente(canal="telegram", chat_id="500", telefono="3009991111")
    gate_consentimiento(backend, cliente, "Acepto")
    identificar(backend, cliente)  # sin ficha por teléfono: sigue anónimo
    assert cliente.id_cliente == ""

    r = gate_identificacion(backend, cliente, "hola")
    assert r.bloquear
    assert r.texto == MENSAJE_PEDIR_TIPO_DOCUMENTO
    assert cliente.esperando_tipo_documento is True
    assert cliente.esperando_nit is False  # todavía no toca pedir el número

    r2 = gate_identificacion(backend, cliente, "cedula")
    assert r2.bloquear
    assert r2.texto == MENSAJE_PEDIR_ID
    assert cliente.esperando_tipo_documento is False
    assert cliente.esperando_nit is True
    assert cliente.tipo_documento_declarado == TipoDocumento.CEDULA


def test_gate_identificacion_respuesta_ambigua_repregunta_tipo_documento(backend):
    cliente = Cliente(canal="telegram", chat_id="501", telefono="3009992222")
    gate_consentimiento(backend, cliente, "Acepto")
    identificar(backend, cliente)
    gate_identificacion(backend, cliente, "hola")

    r = gate_identificacion(backend, cliente, "no sé")
    assert r.bloquear
    assert r.texto == MENSAJE_PEDIR_TIPO_DOCUMENTO
    assert cliente.esperando_tipo_documento is True  # sigue esperando, no se rinde
    assert cliente.esperando_nit is False


def test_gate_nit_colision_adopta_la_ficha_del_tipo_declarado(backend):
    """Un número que, por coincidencia de dígitos, es la cédula de un cliente
    Y el NIT de otro — como el tipo ya se declaró ANTES de pedir el número
    (gate_identificacion), la búsqueda nunca es ambigua: cada tipo adopta
    exactamente su propia ficha."""
    numero = "111222333"
    backend.guardar_ficha(FichaCliente(
        nombre="Persona Natural Demo", celular="3111112222",
        nit=numero, tipo_documento=TipoDocumento.CEDULA,
        tipo=TipoCliente.CONTADO,
    ))
    backend.guardar_ficha(FichaCliente(
        nombre="Empresa Demo SAS", celular="3111113333",
        nit=numero, tipo_documento=TipoDocumento.NIT,
        tipo=TipoCliente.CREDITO, cupo_credito=10_000_000,
    ))

    cliente = Cliente(canal="telegram", chat_id="502", telefono="3009993333")
    gate_consentimiento(backend, cliente, "Acepto")
    identificar(backend, cliente)
    gate_identificacion(backend, cliente, "hola")
    gate_identificacion(backend, cliente, "cedula")

    r = gate_nit(backend, cliente, numero)
    assert not r.bloquear
    assert cliente.nombre == "Persona Natural Demo"
    assert cliente.tipo == TipoCliente.CONTADO

    # Mismo número, pero declarando NIT esta vez: adopta la otra ficha.
    otro = Cliente(canal="telegram", chat_id="503", telefono="3009994444")
    gate_consentimiento(backend, otro, "Acepto")
    identificar(backend, otro)
    gate_identificacion(backend, otro, "hola")
    gate_identificacion(backend, otro, "es el NIT")

    r2 = gate_nit(backend, otro, numero)
    assert not r2.bloquear
    assert otro.nombre == "Empresa Demo SAS"
    assert otro.tipo == TipoCliente.CREDITO
    assert otro.cupo_credito == 10_000_000


def test_registrar_no_adopta_la_ficha_de_un_celular_ajeno(config, backend):
    """El otro agujero: `celular = entrada.celular or ctx.telefono` dejaba que
    el modelo —dictado por el cliente— pasara el celular de otra persona.
    "Registra mi cuenta, mi celular es 310 555 1001" adoptaba esa ficha.

    Ahora el celular sale SIEMPRE del canal. El esquema ya ni ofrece el campo
    —así el modelo no lo pide ni lo inventa— y si aun así llega, pydantic lo
    descarta y nunca toca la ficha."""
    assert "celular" not in EntradaRegistrarCliente.model_fields

    # Aunque el modelo lo mande igual, se ignora: pydantic descarta los extras.
    entrada = EntradaRegistrarCliente(nombre="Pepito", celular="3105551001")
    assert not hasattr(entrada, "celular")

    # Y sin teléfono en el contexto no se mira ni se escribe la base.
    cliente = Cliente(canal="telegram", chat_id="777", consentimiento_aceptado=True)
    ctx = Contexto(config=config, backend=backend, cliente=cliente)
    salida = _registrar(entrada, ctx)

    assert "PEDIR_TELEFONO" in salida
    assert not cliente.id_cliente
    assert cliente.cupo_credito == 0.0


def test_registrar_usa_el_celular_del_canal_aunque_el_modelo_mande_otro(config, backend):
    """El caso que de verdad importa: el atacante SÍ tiene teléfono propio y
    pasa el ajeno. Debe quedarse con el suyo, no adoptar la ficha del otro."""
    cliente = Cliente(canal="telegram", chat_id="778", telefono="3009998877",
                      consentimiento_aceptado=True)
    ctx = Contexto(config=config, backend=backend, cliente=cliente)

    _registrar(EntradaRegistrarCliente(nombre="Pepito", celular="3105551001"), ctx)

    ficha = backend.obtener_ficha_por_celular("3009998877")
    assert ficha is not None and ficha.nombre == "Pepito"
    assert cliente.telefono == "3009998877", "no puede quedarse con el celular ajeno"
    assert cliente.correo != "carlos.mendoza.demo@gmail.com"
    assert cliente.cupo_credito == 0.0, "no puede heredar el cupo de crédito de otro"
