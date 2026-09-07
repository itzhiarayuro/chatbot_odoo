"""Máquina de estados del cliente — Fase 1: consentimiento + identificación.
Fase 2: tipo de cliente (crédito/contado) + bloqueo por cartera.

El gate de Habeas Data vive en código, no en el prompt: si el cliente no
aceptó, el agente de ventas no corre. Así un modelo despistado no puede
saltar la Ley 1581 ni el opt-in de WhatsApp.

WhatsApp: el mensaje de consentimiento cabe en 2 botones reply (Acepto /
No acepto), dentro del tope de 3. Es el primer mensaje de una conversación
iniciada por el usuario → estamos dentro de la ventana de 24 h; no hace
falta plantilla.
"""

from __future__ import annotations

import re
import unicodedata

from .backends.base import Backend
from .config import Config
from .modelos import (
    Cliente,
    Consentimiento,
    EtapaFlujo,
    FichaCliente,
    TipoDocumento,
    ahora,
)

# Token para que n8n (Fase 8) arme botones nativos. En Telegram se muestra
# como texto; el usuario responde "Acepto" o "No acepto".
TOKEN_BOTONES_CONSENTIMIENTO = "[BOTONES:Acepto|No acepto]"

POLITICA_DATOS_URL = "https://bit.ly/politica-dat-per-dispartes"

MENSAJE_HABEAS = (
    "Para continuar con nuestra conversación es necesario que aceptes la "
    "política de protección de datos, conócela aquí: "
    f"{POLITICA_DATOS_URL}\n\n"
    "¿Autoriza el tratamiento de sus datos?\n"
    "Responda *Acepto* o *No acepto*.\n"
    f"{TOKEN_BOTONES_CONSENTIMIENTO}"
)

# Modo "implicito" (ver Config.habeas_data_modo): aviso, no pregunta — no
# lleva botones de Sí/No porque no espera una respuesta puntual, espera que
# el cliente simplemente siga escribiendo (o rechace explícitamente).
MENSAJE_HABEAS_IMPLICITO = (
    "Antes de continuar: al seguir esta conversación usted autoriza el "
    "tratamiento de sus datos personales, conforme a nuestra política de "
    "protección de datos: " + POLITICA_DATOS_URL + "\n\n"
    "Si no está de acuerdo, escriba *No acepto* y no seguimos."
)

MENSAJE_RECHAZO = (
    "Entendido, sin esa autorización no puedo tomar su pedido por acá.\n\n"
    "Si en realidad sí quiere continuar, ¿le reenvío la autorización de "
    "tratamiento de datos para intentarlo de nuevo?\n"
    "Responda *Sí* o *No*."
)

# Se muestra cada vez que ya rechazó antes y escribe algo que no es un sí/no
# claro a la oferta de reenvío — recuerda la oferta en vez de exigir la
# palabra exacta "Acepto" de la nada.
MENSAJE_YA_RECHAZADO = MENSAJE_RECHAZO


def _mensaje_rechazo_final(telefono: str) -> str:
    return (
        "Entendido, no hay problema. Si más adelante quiere retomar su "
        f"pedido, puede comunicarse al {telefono}."
    )

# --- Fase 2: identificación (cédula/NIT) + tipo de cliente resuelto interno --
#
# El bot NUNCA pregunta "¿maneja crédito o contado?" ni le informa al cliente
# cuál es su tipo: eso lo sabe el negocio (ficha en Clientes_Seguridad), no
# algo que el cliente declare. Se pide un solo dato — la identificación — y
# con eso se busca la ficha puertas adentro. El resultado (crédito/contado,
# cupo, bloqueo) se USA para enrutar el flujo pero no se anuncia, salvo el
# bloqueo por cartera (eso sí hay que decírselo para que sepa qué hacer).

MENSAJE_PEDIR_ID = (
    "Ahora indíqueme su número, **sin dígito de verificación**, "
    "ejemplo: 900123456.\n\n"
    "Con eso reviso su cuenta."
)

# Alias retrocompatible: el NIT es un caso particular de "identificación".
MENSAJE_PEDIR_NIT = MENSAJE_PEDIR_ID

MENSAJE_NIT_INCORRECTO = (
    "Ese número no coincide con nuestra base. Por favor verifique y "
    "envíelo **sin dígito de verificación** (solo números)."
)

_MAX_INTENTOS_NIT = 3

MENSAJE_BLOQUEADO_CARTERA = (
    "Su cuenta está **bloqueada por cartera** (deuda pendiente: "
    "{saldo_deuda:,.0f}).\n\n"
    "No puedo procesar nuevos pedidos hasta que se regularice el saldo "
    "total. Comuníquese con Cartera al {cartera_telefono} para una solución.\n\n"
    "Escríbanos cuando haya hecho el pago total y revisamos."
)

MENSAJE_CUPO_INSUFICIENTE = (
    "Su cupo disponible ({disponible:,.0f}) no alcanza para este pedido "
    "({total_pedido:,.0f}). Ya tiene {comprometido:,.0f} comprometidos en "
    "pedidos pendientes de pago. Comuníquese con Cartera al {cartera_telefono} "
    "para ampliar el cupo, o hagamos el pedido por un valor menor."
)

# Un solo mensaje para ficha encontrada, sea crédito o contado: el tipo no se
# revela al cliente, solo se usa internamente para enrutar el resto del flujo.
MENSAJE_IDENTIFICACION_OK = (
    "Identificación validada.\n\n"
    "¿En qué le ayudo hoy?"
)

# --- Fase 2b: registro — la identificación no está en la base ----------------

MENSAJE_CONFIRMAR_NUEVO = (
    "No encontré ese número de identificación en nuestra base.\n\n"
    "¿Es usted cliente nuevo? Responda *Sí* o *No*."
)

# Se pregunta ANTES de pedir el número (no reactivamente): cédula y NIT son
# identificadores independientes que pueden compartir el mismo número entre
# dos clientes distintos (ver TipoDocumento), así que saber el tipo de
# antemano es lo que permite buscar la ficha sin ambigüedad.
MENSAJE_PEDIR_TIPO_DOCUMENTO = (
    "Antes de continuar, indíqueme: ¿va a identificarse con **cédula** o con "
    "**NIT**?"
)

MENSAJE_REGISTRO_NOMBRE = (
    "No encontré ese número de identificación en nuestra base. Vamos a "
    "crear su perfil, son solo un par de preguntas.\n\n"
    "¿Cuál es su nombre completo o la razón social?"
)

MENSAJE_REGISTRO_CIUDAD = "¿En qué ciudad recibe los pedidos?"

MENSAJE_REGISTRO_CORREO = "¿Cuál es su correo electrónico?"

MENSAJE_REGISTRO_LISTO = (
    "Listo, quedó registrado.\n\n"
    "¿En qué le ayudo hoy?"
)

# Lista determinística y auditable de aceptación (Habeas Data va a un contrato
# de alto perfil: se prefiere la certeza de una lista fija sobre la variabilidad
# de un LLM). Las entradas se comparan contra el texto YA normalizado (sin
# tildes, minúsculas), así que se escriben normalizadas. NO hace falta incluir
# frases con "acepto"/"autorizo": esas ya las captura interpretar_consentimiento
# por subcadena. Aquí van solo los "sí" cortos y coloquiales que no contienen
# esas palabras. Si algo no calza, el gate NO acepta por error: vuelve a pedir.
_ACEPTA = frozenset({
    # afirmaciones base
    "si", "ok", "okay", "oka", "okey", "de acuerdo", "estoy de acuerdo",
    "claro", "claro que si", "dale", "dale pues", "listo", "listo pues",
    "yes", "yep", "yeah", "sip", "sipi",
    # coloquial colombiano
    "sisas", "sisaz", "sisa", "vale", "bueno", "obvio", "de una", "de once",
    "por supuesto", "correcto", "afirmativo", "confirmo", "confirmado",
    "si senor", "si claro", "si ok", "ok si",
    # errores de tecleo frecuentes de "acepto" (no empiezan por "acept")
    "aceto", "acepro", "acpto", "azepto",
})
_RECHAZA = frozenset({
    "no acepto", "no", "rechazo", "no autorizo", "no quiero", "nunca",
    "nel", "negativo", "para nada", "no gracias", "no senor", "jamas",
    "no deseo", "no estoy de acuerdo", "nope", "no no", "nah",
})


def _normalizar(texto: str) -> str:
    texto = (texto or "").strip().lower()
    texto = "".join(
        c for c in unicodedata.normalize("NFD", texto)
        if unicodedata.category(c) != "Mn"
    )
    texto = re.sub(r"[^a-z0-9\s]", " ", texto)
    return re.sub(r"\s+", " ", texto).strip()


def interpretar_consentimiento(texto: str) -> bool | None:
    """True = acepta, False = rechaza, None = no se entiende."""
    n = _normalizar(texto)
    if not n:
        return None
    if n in _RECHAZA or n.startswith("no acept"):
        return False
    if n in _ACEPTA or n.startswith("acept"):
        return True
    # Frases un poco más largas: "sí, acepto el tratamiento", "sí aceptamos".
    # El stem "acept" (no solo "acepto") cubre las conjugaciones — "aceptamos"
    # no es substring de "acepto" (difieren en la 6a letra), así que un
    # cliente que escribía "si aceptamos" no quedaba reconocido y el bot
    # repetía la pregunta de Habeas Data en bucle.
    if "no acept" in n or "no autoriz" in n:
        return False
    if "acept" in n or "autoriz" in n:
        return True
    return None


def interpretar_si_no(texto: str) -> bool | None:
    """Sí/no genérico para confirmaciones que NO son Habeas Data (ej. '¿es
    cliente nuevo?'). Reusa el mismo vocabulario coloquial de
    interpretar_consentimiento, pero sin su fallback "acepto/autorizo"
    (específico de esa pregunta) — en su lugar reconoce una negación/
    afirmación clara dentro de una frase más larga.

    Bug reportado: confirmar_nuevo reusaba interpretar_consentimiento tal
    cual, así que "nope" o "para nada, no soy cliente nuevo" no calzaban con
    nada de esa lista (pensada para "acepto"/"autorizo") y quedaban en None
    — el bot repetía la pregunta sin salida."""
    n = _normalizar(texto)
    if not n:
        return None
    if n in _RECHAZA or n.startswith("no "):
        return False
    if n in _ACEPTA or n.startswith("si "):
        return True
    if any(neg in n for neg in ("no soy", "no es", "para nada")):
        return False
    return None


_TIPO_DOC_CEDULA = frozenset({
    "cedula", "cc", "c c", "cedula de ciudadania", "persona natural", "natural",
})
_TIPO_DOC_NIT = frozenset({
    "nit", "empresa", "compania", "persona juridica", "juridica",
})


def interpretar_tipo_documento(texto: str) -> TipoDocumento | None:
    """Misma idea de lista fija y determinística que interpretar_consentimiento
    (nunca adivina): así se puede auditar por qué el bot adoptó una ficha y no
    otra cuando el número era ambiguo entre cédula y NIT."""
    n = _normalizar(texto)
    if not n:
        return None
    if n in _TIPO_DOC_NIT or n.startswith("nit"):
        return TipoDocumento.NIT
    if n in _TIPO_DOC_CEDULA or n.startswith("cedul") or n == "cc":
        return TipoDocumento.CEDULA
    if "nit" in n:
        return TipoDocumento.NIT
    if "cedul" in n:
        return TipoDocumento.CEDULA
    return None


def clave_consentimiento(canal: str, destino: str, id_cliente: str = "") -> tuple[str, str]:
    return (id_cliente or "", f"{canal}:{destino}")


def consentimiento_de(backend: Backend, cliente: Cliente) -> Consentimiento | None:
    destino = cliente.chat_id or cliente.telefono
    mejor: Consentimiento | None = None
    for c in backend.listar_consentimientos():
        if cliente.id_cliente and c.id_cliente == cliente.id_cliente:
            return c
        if c.canal == cliente.canal and c.destino == destino:
            mejor = c
        elif cliente.telefono and c.destino == cliente.telefono:
            mejor = c
    return mejor


def aplicar_ficha(cliente: Cliente, ficha: FichaCliente) -> Cliente:
    # Portazo único: si el KYC ya se agotó en esta conversación, no se adopta
    # NINGUNA ficha más — ni por `identificar`, ni por `gate_nit`, ni por las
    # herramientas que el modelo puede llamar (consultar_cliente /
    # registrar_cliente). Sin esto, desadoptar la ficha en gate_kyc sería
    # inútil: bastaba con volver a dar el mismo número para recuperarla.
    if cliente.kyc_fallido:
        return cliente
    cliente.id_cliente = ficha.id_cliente
    cliente.nombre = ficha.nombre or cliente.nombre
    cliente.telefono = ficha.celular or cliente.telefono
    cliente.nit = ficha.nit
    cliente.tipo = ficha.tipo
    cliente.estado_cliente = ficha.estado
    cliente.saldo_deuda = ficha.saldo_deuda
    cliente.correo = ficha.correo
    cliente.direccion = ficha.direccion or cliente.direccion
    cliente.ciudad = ficha.ciudad
    cliente.placa = ficha.placa
    cliente.ref_ultimo_pedido = ficha.ref_ultimo_pedido
    cliente.cupo_credito = ficha.cupo_credito
    return cliente


def resolver_ficha(backend: Backend, cliente: Cliente) -> FichaCliente | None:
    if cliente.telefono:
        ficha = backend.obtener_ficha_por_celular(cliente.telefono)
        if ficha:
            return ficha
    if cliente.nombre:
        return backend.obtener_ficha_por_nombre(cliente.nombre)
    return None


def registrar_consentimiento(
    backend: Backend, cliente: Cliente, aceptado: bool
) -> Consentimiento:
    destino = cliente.chat_id or cliente.telefono
    registro = Consentimiento(
        id_cliente=cliente.id_cliente,
        canal=cliente.canal,
        destino=destino,
        aceptado=aceptado,
        fecha=ahora(),
    )
    backend.guardar_consentimiento(registro)
    cliente.consentimiento_aceptado = aceptado
    cliente.etapa = (
        EtapaFlujo.IDENTIFICACION if aceptado else EtapaFlujo.CONSENTIMIENTO
    )
    return registro


class ResultadoGate:
    """Si `bloquear` es True, el chat no llama al agente de ventas."""

    def __init__(self, bloquear: bool, texto: str = "", cliente: Cliente | None = None):
        self.bloquear = bloquear
        self.texto = texto
        self.cliente = cliente


def _telefono_contacto(config: Config | None) -> str:
    if not config:
        return "nuestro número de atención"
    return config.negocio_telefono or config.cartera_telefono or "nuestro número de atención"


def gate_consentimiento(
    backend: Backend, cliente: Cliente, texto_usuario: str, config: Config | None = None
) -> ResultadoGate:
    """Primer filtro de cada turno. Idempotente.

    Un rechazo no cierra la puerta de una: se le ofrece reenviar la
    autorización (por si fue un error o cambió de opinión) antes de
    remitirlo a un número de contacto. `oferta_reenvio_habeas` distingue esa
    pregunta de sí/no ("¿se la reenvío?") de la pregunta real de Habeas Data
    ("¿autoriza el tratamiento?") — sin la bandera, un "sí" a la primera se
    confundiría con aceptar los términos sin haberlos vuelto a mostrar.

    Esta es la rama EXPLÍCITA (Config.habeas_data_modo == "explicito", el
    default). El modo implícito vive aparte, en
    `_gate_consentimiento_implicito` — separado a propósito, para que activar
    el modo implícito no pueda tocar por accidente un flujo que ya se probó y
    endureció varias veces en producción. Ver ADR-0001."""
    existente = consentimiento_de(backend, cliente)
    if existente and existente.aceptado:
        cliente.consentimiento_aceptado = True
        cliente.oferta_reenvio_habeas = False
        if cliente.etapa == EtapaFlujo.CONSENTIMIENTO:
            cliente.etapa = EtapaFlujo.IDENTIFICACION
        return ResultadoGate(bloquear=False, cliente=cliente)

    if config and config.habeas_data_modo == "implicito":
        return _gate_consentimiento_implicito(backend, cliente, texto_usuario, existente, config)

    decision = interpretar_consentimiento(texto_usuario)

    if cliente.oferta_reenvio_habeas:
        if decision is True:
            cliente.oferta_reenvio_habeas = False
            return ResultadoGate(bloquear=True, texto=MENSAJE_HABEAS, cliente=cliente)
        if decision is False:
            cliente.oferta_reenvio_habeas = False
            texto = _mensaje_rechazo_final(_telefono_contacto(config))
            return ResultadoGate(bloquear=True, texto=texto, cliente=cliente)
        return ResultadoGate(bloquear=True, texto=MENSAJE_RECHAZO, cliente=cliente)

    if existente and not existente.aceptado:
        if decision is True:
            registrar_consentimiento(backend, cliente, True)
            return ResultadoGate(bloquear=False, cliente=cliente)
        # Cualquier otra cosa (incluido un "No" explícito) abre la oferta de
        # reenvío en vez de cerrar de una: puede haber sido un error.
        cliente.oferta_reenvio_habeas = True
        return ResultadoGate(bloquear=True, texto=MENSAJE_RECHAZO, cliente=cliente)

    # Sin registro todavía
    if decision is True:
        registrar_consentimiento(backend, cliente, True)
        return ResultadoGate(bloquear=False, cliente=cliente)
    if decision is False:
        registrar_consentimiento(backend, cliente, False)
        cliente.oferta_reenvio_habeas = True
        return ResultadoGate(bloquear=True, texto=MENSAJE_RECHAZO, cliente=cliente)
    return ResultadoGate(bloquear=True, texto=MENSAJE_HABEAS, cliente=cliente)


def _gate_consentimiento_implicito(
    backend: Backend, cliente: Cliente, texto_usuario: str,
    existente: Consentimiento | None, config: Config | None,
) -> ResultadoGate:
    """Habeas Data en modo TÁCITO (Config.habeas_data_modo == "implicito").

    No es una pregunta de sí/no: es un aviso, mostrado UNA vez, seguido de
    "si continúa, autoriza". El siguiente mensaje del cliente —cualquiera,
    salvo un rechazo explícito— se interpreta como haber continuado la
    conversación, y por tanto como autorización.

    OJO — riesgo legal, no técnico: la Ley 1581 de 2012 (Colombia) exige
    autorización PREVIA, EXPRESA e INFORMADA para tratar datos personales.
    El consentimiento tácito ("si sigues, aceptas") ha sido objetado por la
    SIC en varios casos — no es zona gris cómoda. Si el destino final es
    WhatsApp Business (Meta Cloud API), esa plataforma exige opt-in propio,
    aparte de Ley 1581. Esta función implementa exactamente el diseño que
    pidió el negocio; la validez legal de ese diseño es una decisión del
    negocio, no algo que este código pueda garantizar. Ver ADR-0001.

    Llamada solo desde `gate_consentimiento` cuando el modo está activo — el
    flujo explícito (default, ya endurecido varias veces en producción) no
    pasa por acá ni se modifica por esto.
    """
    # Rechazo EXPLÍCITO siempre se respeta, incluso en modo implícito — "si
    # continúas, aceptas" no puede leerse al revés como "aunque digas que no,
    # igual sigues".
    if interpretar_consentimiento(texto_usuario) is False:
        registrar_consentimiento(backend, cliente, False)
        texto = _mensaje_rechazo_final(_telefono_contacto(config))
        return ResultadoGate(bloquear=True, texto=texto, cliente=cliente)

    if existente is None:
        # Primer contacto: se muestra el aviso SIEMPRE, sin importar qué haya
        # escrito el cliente — tiene que verlo antes de que cualquier otra
        # cosa cuente como "continuar". Se deja constancia de que se mostró
        # (aceptado=False todavía; se sube a True en el turno siguiente).
        registrar_consentimiento(backend, cliente, False)
        return ResultadoGate(bloquear=True, texto=MENSAJE_HABEAS_IMPLICITO, cliente=cliente)

    # El aviso ya se mostró (existe un registro, aceptado o no) y el cliente
    # volvió a escribir sin rechazar explícitamente: eso ES la autorización.
    if not existente.aceptado:
        registrar_consentimiento(backend, cliente, True)
    else:
        cliente.consentimiento_aceptado = True
    if cliente.etapa == EtapaFlujo.CONSENTIMIENTO:
        cliente.etapa = EtapaFlujo.IDENTIFICACION
    return ResultadoGate(bloquear=False, cliente=cliente)


def _normalizar_nit(texto: str) -> str:
    """Deja solo dígitos del NIT."""
    return re.sub(r"\D", "", texto or "")


def validar_nit(backend: Backend, nit: str, cliente: Cliente) -> bool:
    """Valida que el NIT coincida con la ficha del cliente."""
    if not cliente.id_cliente:
        return False
    nit_limpio = _normalizar_nit(nit)
    ficha_nit = _normalizar_nit(cliente.nit)
    return nit_limpio == ficha_nit and bool(nit_limpio)


def gate_identificacion(
    backend: Backend, cliente: Cliente, texto_usuario: str, config: Config | None = None
) -> ResultadoGate:
    """Segundo filtro: pide la identificación. Si el teléfono YA resolvió una
    ficha (`identificar` la cargó — producción/WhatsApp), no hay ambigüedad
    de cédula/NIT que resolver: se pide el número directo, para reconfirmar
    contra esa misma ficha. Si no, se pregunta primero el tipo de documento
    (cédula/NIT) y luego el número — el tipo ANTES del número, no
    reactivamente, porque el mismo número puede pertenecer a la cédula de un
    cliente y al NIT de otro (ver TipoDocumento): sabiéndolo de antemano, la
    búsqueda en `gate_nit` nunca es ambigua. No se pregunta crédito/contado —
    eso lo resuelve la ficha internamente, una vez se valida el número en
    `gate_nit` (bandera `esperando_nit`)."""
    if cliente.etapa in (EtapaFlujo.ASESORIA, EtapaFlujo.KYC, EtapaFlujo.REGISTRO):
        return ResultadoGate(bloquear=False, cliente=cliente)

    if cliente.esperando_tipo_documento:
        tipo_doc = interpretar_tipo_documento(texto_usuario)
        if tipo_doc is None:
            return ResultadoGate(bloquear=True, texto=MENSAJE_PEDIR_TIPO_DOCUMENTO, cliente=cliente)
        cliente.esperando_tipo_documento = False
        cliente.tipo_documento_declarado = tipo_doc
        cliente.esperando_nit = True
        return ResultadoGate(bloquear=True, texto=MENSAJE_PEDIR_ID, cliente=cliente)

    if cliente.esperando_nit:
        # Le toca el turno a gate_nit, no se vuelve a pedir la identificación.
        return ResultadoGate(bloquear=False, cliente=cliente)

    # Primera vez en etapa TIPO (viene de IDENTIFICACION).
    if cliente.etapa != EtapaFlujo.TIPO:
        cliente.etapa = EtapaFlujo.TIPO
        cliente.tipo = None  # limpiar tipo de ficha; se resuelve al validar el número
        if cliente.id_cliente:
            # Ya lo identificó el teléfono: no hay ambigüedad que resolver.
            cliente.esperando_nit = True
            return ResultadoGate(bloquear=True, texto=MENSAJE_PEDIR_ID, cliente=cliente)
        cliente.esperando_tipo_documento = True
        return ResultadoGate(bloquear=True, texto=MENSAJE_PEDIR_TIPO_DOCUMENTO, cliente=cliente)

    # Caso edge: cliente ya identificado por teléfono con tipo conocido y
    # gate_identificacion llamado sin pasar por la pregunta (p.ej. recarga de
    # ficha). No se le anuncia el tipo, solo se enruta.
    return _resultado_ficha_adoptada(cliente, config)


def _resultado_ficha_adoptada(cliente: Cliente, config: Config | None) -> ResultadoGate:
    """Ya se cargó una ficha (por NIT o por teléfono). Enruta según su estado
    — bloqueado por cartera o no — sin anunciar el tipo (crédito/contado) al
    cliente: eso es información interna, solo determina el flujo."""
    cliente.esperando_nit = False
    cliente.nit_intentos = 0
    cliente.etapa = EtapaFlujo.ASESORIA
    if cliente.estado_cliente.value == "bloqueado":
        texto = MENSAJE_BLOQUEADO_CARTERA.format(
            saldo_deuda=cliente.saldo_deuda,
            cartera_telefono=(config.cartera_telefono if config else "555 55 55"),
        )
        # El bloqueo sí frena la venta hasta regularizar; se mantiene la etapa
        # avanzada pero se bloquea el turno con el aviso.
        return ResultadoGate(bloquear=True, texto=texto, cliente=cliente)
    return ResultadoGate(bloquear=False, texto=MENSAJE_IDENTIFICACION_OK, cliente=cliente)


def gate_nit(
    backend: Backend, cliente: Cliente, texto_usuario: str, config: Config | None = None
) -> ResultadoGate:
    """Tercer filtro: valida el número de identificación enviado.

    Dos caminos para reconocer el NIT:
      1. Coincide con la ficha ya cargada por teléfono (producción/WhatsApp: el
         número identifica al cliente).
      2. El cliente aún no está identificado por teléfono y el NIT coincide con
         alguna ficha de la base → se adopta esa ficha. Esto es lo que permite,
         en la demo por Telegram desde un solo número, 'ser' distintos clientes
         según el NIT que se escriba. La verificación de identidad la hace luego
         el gate de KYC (pregunta de seguridad), así que adoptar por NIT no salta
         ningún control.

    Si no hay ficha con ese número Y el cliente todavía no está identificado
    por teléfono, no se asume nada: puede ser un typo o puede ser un cliente
    nuevo, así que se pregunta explícitamente (`confirmar_nuevo`) antes de
    arrancar `gate_registro` — si dice que no es nuevo, se le deja reintentar
    el número en vez de forzarlo a un registro que no le corresponde. Si el
    cliente SÍ está identificado por teléfono pero el número no coincide con
    su propia ficha, ahí sí se reintenta directo (es un typo de su propio NIT,
    no hay ambigüedad sobre si es nuevo).
    """
    if cliente.confirmar_nuevo:
        decision = interpretar_si_no(texto_usuario)
        if decision is True:
            cliente.confirmar_nuevo = False
            cliente.esperando_nit = False
            cliente.nit_intentos = 0
            cliente.etapa = EtapaFlujo.REGISTRO
            cliente.registro_paso = "nombre"
            return ResultadoGate(bloquear=True, texto=MENSAJE_REGISTRO_NOMBRE, cliente=cliente)
        if decision is False:
            cliente.confirmar_nuevo = False
            # No basta con dejarlo reintentar el NÚMERO: si lo que estaba mal
            # era el TIPO declarado antes (dijo NIT y era cédula, o al revés),
            # reintentar el mismo número con el mismo tipo equivocado nunca
            # iba a encontrar la ficha — quedaba atrapado en el error para
            # siempre. Se reinicia también la pregunta de tipo de documento.
            cliente.esperando_nit = False
            cliente.tipo_documento_declarado = None
            cliente.esperando_tipo_documento = True
            return ResultadoGate(bloquear=True, texto=MENSAJE_PEDIR_TIPO_DOCUMENTO, cliente=cliente)
        return ResultadoGate(bloquear=True, texto=MENSAJE_CONFIRMAR_NUEVO, cliente=cliente)

    if not cliente.esperando_nit:
        return ResultadoGate(bloquear=False, cliente=cliente)

    nit = _normalizar_nit(texto_usuario)
    if not nit:
        return ResultadoGate(bloquear=True, texto=MENSAJE_PEDIR_ID, cliente=cliente)

    ficha = None
    if validar_nit(backend, nit, cliente):
        ficha = resolver_ficha(backend, cliente)
    elif not cliente.id_cliente:
        # El tipo ya se preguntó en gate_identificacion (esperando_nit solo se
        # activa después de declararlo) — la búsqueda con ambos datos nunca es
        # ambigua, a diferencia de buscar solo por número.
        ficha = backend.obtener_ficha_por_numero_y_tipo(nit, cliente.tipo_documento_declarado)

    if ficha:
        aplicar_ficha(cliente, ficha)
        return _resultado_ficha_adoptada(cliente, config)

    if not cliente.id_cliente:
        # No es un reintento de una cuenta conocida: puede ser un typo o un
        # cliente nuevo — se pregunta antes de decidir, no se asume.
        cliente.nit = nit
        cliente.confirmar_nuevo = True
        return ResultadoGate(bloquear=True, texto=MENSAJE_CONFIRMAR_NUEVO, cliente=cliente)

    cliente.nit_intentos += 1
    if cliente.nit_intentos >= _MAX_INTENTOS_NIT:
        # Escape del bucle: se abandona la validación y se sigue de contado
        # para no dejar al cliente repitiendo el número indefinidamente.
        from .modelos import TipoCliente

        cliente.esperando_nit = False
        cliente.nit_intentos = 0
        cliente.tipo = TipoCliente.CONTADO
        cliente.etapa = EtapaFlujo.ASESORIA
        return ResultadoGate(bloquear=False, texto=MENSAJE_IDENTIFICACION_OK, cliente=cliente)
    # esperando_nit sigue True: el siguiente turno vuelve a intentar el NIT.
    return ResultadoGate(bloquear=True, texto=MENSAJE_NIT_INCORRECTO, cliente=cliente)


def gate_registro(backend: Backend, cliente: Cliente, texto_usuario: str) -> ResultadoGate:
    """Cuarto filtro: crea el perfil de un cliente cuyo número de
    identificación no estaba en la base. Nunca puede quedar con crédito (eso
    lo aprueba Cartera aparte) — se registra de contado."""
    if cliente.etapa != EtapaFlujo.REGISTRO:
        return ResultadoGate(bloquear=False, cliente=cliente)

    from .modelos import EstadoCliente, TipoCliente

    texto = (texto_usuario or "").strip()

    if cliente.registro_paso == "nombre":
        if not texto:
            return ResultadoGate(bloquear=True, texto=MENSAJE_REGISTRO_NOMBRE, cliente=cliente)
        cliente.nombre = texto
        cliente.registro_paso = "ciudad"
        return ResultadoGate(bloquear=True, texto=MENSAJE_REGISTRO_CIUDAD, cliente=cliente)

    if cliente.registro_paso == "ciudad":
        if not texto:
            return ResultadoGate(bloquear=True, texto=MENSAJE_REGISTRO_CIUDAD, cliente=cliente)
        cliente.ciudad = texto
        cliente.registro_paso = "correo"
        return ResultadoGate(bloquear=True, texto=MENSAJE_REGISTRO_CORREO, cliente=cliente)

    if cliente.registro_paso == "correo":
        if not texto:
            return ResultadoGate(bloquear=True, texto=MENSAJE_REGISTRO_CORREO, cliente=cliente)
        cliente.correo = texto
        cliente.id_cliente = f"AUTO-{cliente.nit or cliente.telefono}"
        cliente.tipo = TipoCliente.CONTADO
        cliente.estado_cliente = EstadoCliente.ACTIVO
        # Los datos los acaba de dar el mismo cliente: no hay ficha previa
        # contra la cual verificarlos, así que no hay nada que preguntar.
        cliente.kyc_verificado = True
        cliente.registro_paso = ""
        cliente.etapa = EtapaFlujo.ASESORIA
        return ResultadoGate(bloquear=False, texto=MENSAJE_REGISTRO_LISTO, cliente=cliente)

    # Estado inconsistente (no debería pasar): reinicia el registro.
    cliente.registro_paso = "nombre"
    return ResultadoGate(bloquear=True, texto=MENSAJE_REGISTRO_NOMBRE, cliente=cliente)


# --- Fase 3: preguntas de seguridad (KYC) ------------------------------------

_MAX_INTENTOS_KYC = 3

_ETIQUETAS_CAMPO = {
    "ciudad": "¿En qué ciudad recibe los pedidos?",
    "placa": "¿Cuál es la placa del vehículo que tiene registrado con nosotros?",
    "ref_ultimo_pedido": "¿Cuál fue la referencia de su último pedido con nosotros?",
}

MENSAJE_KYC_FALLIDO = (
    "No pude validar sus datos de seguridad. Para protegerlo, lo paso con un "
    "asesor humano que lo verifica por otro medio. Un momento."
)

# Saludo tras validar identidad. "Su identidad fue validada correctamente"
# es lenguaje de sistema, no de mostrador: el cliente acaba de pasar un
# control de seguridad y lo que sigue debe sonar a que lo atiende alguien.
# Se personaliza con el PRIMER nombre de la ficha (que ya tenemos: es el
# cliente que se acaba de identificar), y se presenta el asesor.
MENSAJE_KYC_OK = "Gracias. Su identidad fue validada correctamente. ¿En qué le puedo ayudar?"


def _primer_nombre(nombre: str) -> str:
    """Primer nombre de pila, capitalizado. La ficha trae el nombre completo
    o la razón social; tratear al cliente por el nombre entero suena a
    formulario ("Hola JUAN CARLOS PEREZ GOMEZ")."""
    partes = [p for p in str(nombre or "").strip().split() if p]
    return partes[0].capitalize() if partes else ""


def saludo_identificado(cliente: Cliente, config: "Config | None" = None) -> str:
    """Saludo tras pasar el control de identidad.

    Sin nombre en la ficha no se inventa uno ni se deja un hueco: se saluda
    igual, sin el nombre. El nombre del asesor sale de `ia/persona.py`, para
    que el saludo y la personalidad no se contradigan."""
    from .ia.persona import NOMBRE_ASESOR

    nombre = _primer_nombre(getattr(cliente, "nombre", ""))
    encabezado = f"Hola {nombre}, es un gusto atenderle." if nombre else "Hola, es un gusto atenderle."
    return f"{encabezado} Soy {NOMBRE_ASESOR}. ¿Qué productos busca hoy?"


def _desadoptar_ficha(cliente: Cliente) -> Cliente:
    """Borra del cliente TODO lo que vino de una ficha ajena y lo deja como un
    desconocido de contado. Inversa práctica de `aplicar_ficha`."""
    from .modelos import EstadoCliente, TipoCliente

    cliente.kyc_fallido = True
    cliente.kyc_verificado = False
    cliente.kyc_campo_pendiente = ""
    cliente.kyc_intentos = 0
    cliente.id_cliente = ""
    cliente.nombre = ""
    cliente.nit = ""
    cliente.correo = ""
    cliente.direccion = ""
    cliente.ciudad = ""
    cliente.placa = ""
    cliente.ref_ultimo_pedido = ""
    cliente.cupo_credito = 0.0
    cliente.saldo_deuda = 0.0
    cliente.tipo = TipoCliente.CONTADO
    cliente.estado_cliente = EstadoCliente.ACTIVO
    return cliente


def _campos_kyc_disponibles(cliente: Cliente) -> dict[str, str]:
    crudos = {
        "ciudad": cliente.ciudad,
        "placa": cliente.placa,
        "ref_ultimo_pedido": cliente.ref_ultimo_pedido,
    }
    # Además de vacío, se descartan valores de relleno de 1-2 caracteres
    # (p.ej. placa="0" cuando en realidad nunca se cargó una placa real): la
    # comparación por substring (`esperado in dado`, más abajo) volvía a
    # cualquiera de esos casi cualquier mensaje que contuviera ese carácter
    # — un mensaje con "2010" en el texto ya "contiene" un "0" y pasaba la
    # pregunta de seguridad sin verificar nada.
    return {k: v for k, v in crudos.items() if len((v or "").strip()) >= 3}


def gate_kyc(backend: Backend, cliente: Cliente, texto_usuario: str) -> ResultadoGate:
    """Verifica identidad con un dato de seguridad de la ficha, una sola vez
    por conversación. Clientes sin ficha (nuevos) no tienen nada que verificar
    todavía — no se les bloquea por eso."""
    if cliente.kyc_verificado or not cliente.id_cliente:
        return ResultadoGate(bloquear=False, cliente=cliente)
    if cliente.etapa != EtapaFlujo.ASESORIA:
        # Todavía no resolvió consentimiento/tipo — no es el turno de KYC.
        return ResultadoGate(bloquear=False, cliente=cliente)

    disponibles = _campos_kyc_disponibles(cliente)
    if not disponibles:
        # Ficha sin datos de seguridad cargados: no se puede preguntar nada,
        # no se inventa un requisito que bloquee la venta.
        cliente.kyc_verificado = True
        return ResultadoGate(bloquear=False, cliente=cliente)

    if not cliente.kyc_campo_pendiente:
        import random

        campo = random.choice(list(disponibles))
        cliente.kyc_campo_pendiente = campo
        return ResultadoGate(
            bloquear=True,
            texto=(
                "Antes de seguir, una pregunta rápida de seguridad.\n\n"
                + _ETIQUETAS_CAMPO[campo]
            ),
            cliente=cliente,
        )

    campo = cliente.kyc_campo_pendiente
    esperado = _normalizar(disponibles.get(campo, ""))
    dado = _normalizar(texto_usuario)
    # Coincidencia EXACTA (ya normalizada: minúsculas, sin tildes, sin
    # puntuación). Antes bastaba con que el valor esperado estuviera CONTENIDO
    # en la respuesta, así que un solo mensaje con todas las opciones
    # —"bogota medellin cali barranquilla bucaramanga"— superaba la pregunta
    # de seguridad sin saber la respuesta. Verificado.
    if dado and dado == esperado:
        cliente.kyc_verificado = True
        cliente.kyc_campo_pendiente = ""
        cliente.kyc_intentos = 0
        # bloquear=True (no False): gate_kyc es el ÚLTIMO filtro determinista
        # antes del agente de IA libre. Si se dejara pasar bloquear=False, el
        # mismo texto que el cliente usó para responder la pregunta de
        # seguridad ("ABC123") caería crudo al agente en este mismo turno —
        # que no tiene forma de saber que ya cumplió su propósito y lo
        # interpreta como mensaje normal (búsqueda de producto, "actualizar
        # perfil" con esa placa como si fuera dato del vehículo, etc.). Se
        # corta el turno acá con una confirmación limpia: la respuesta real
        # del cliente al mensaje anterior a la pregunta de seguridad, si la
        # había, se pierde — pero es preferible a filtrar la respuesta de
        # seguridad al modelo de lenguaje.
        return ResultadoGate(bloquear=True, texto=saludo_identificado(cliente), cliente=cliente)

    cliente.kyc_intentos += 1
    if cliente.kyc_intentos >= _MAX_INTENTOS_KYC:
        # Escape del bucle SIN regalar la identidad. Antes esto hacía
        # `kyc_verificado = True`: el único control de identidad del sistema se
        # auto-desactivaba al fallarlo. Como `gate_nit` adopta la ficha de
        # cualquiera que teclee un número de identificación —y un NIT en
        # Colombia es dato público— bastaba con fallar tres veces la pregunta
        # para quedar operando con el nombre, correo, dirección, placa, cupo de
        # crédito e historial de pedidos de otra persona.
        #
        # Ahora se desadopta la ficha: el cliente sigue conversando (no hay
        # bucle — gate_kyc sale temprano sin `id_cliente`, y `identificar` no
        # reaplica en etapa ASESORIA), pero como un desconocido de contado, y
        # `kyc_fallido` impide readoptar cualquier ficha en esta conversación.
        # Un humano queda avisado para verificarlo por otro medio.
        _desadoptar_ficha(cliente)
        return ResultadoGate(bloquear=False, texto=MENSAJE_KYC_FALLIDO, cliente=cliente)
    return ResultadoGate(
        bloquear=True,
        texto=f"Eso no coincide con lo que tengo registrado. {_ETIQUETAS_CAMPO[campo]}",
        cliente=cliente,
    )


def identificar(backend: Backend, cliente: Cliente) -> Cliente:
    """Carga la ficha si el celular o el nombre ya están en la base.

    Solo REAPLICA la ficha completa (tipo, estado, cupo…) mientras el cliente
    todavía no pasó de IDENTIFICACION. Una vez que ya está en TIPO/KYC/
    ASESORIA, `gate_identificacion` puede haber puesto `cliente.tipo = None` a propósito
    como bandera de "esperando que el cliente responda" (para exigir el NIT
    incluso si la ficha ya dice crédito) — reaplicar la ficha cada turno
    borraría esa bandera y se saltaría la validación de NIT por completo.
    """
    ficha = resolver_ficha(backend, cliente)
    if not ficha:
        return cliente

    # Basado en ETAPA, no en id_cliente: un cliente autoregistrándose (nunca
    # tuvo ficha) pasa por TIPO/REGISTRO sin id_cliente hasta el último paso
    # (correo). Si esto se atara a id_cliente, cada turno de esos —p.ej. al
    # escribir su propio nombre— podría volver a hacer match (hasta por
    # substring, ver obtener_ficha_por_nombre) contra una ficha AJENA ya
    # cargada y pisarle sus datos con los de otra persona a mitad de registro.
    ya_avanzo = cliente.etapa not in (
        EtapaFlujo.CONSENTIMIENTO, EtapaFlujo.IDENTIFICACION,
    )
    if not ya_avanzo:
        aplicar_ficha(cliente, ficha)
        # Solo avanza CONSENTIMIENTO -> IDENTIFICACION. Nunca retrocede una
        # etapa ya alcanzada (TIPO/KYC/ASESORIA) — si no, cada turno posterior
        # reinicia el flujo y el bot repite la misma pregunta en bucle.
        if cliente.consentimiento_aceptado and cliente.etapa == EtapaFlujo.CONSENTIMIENTO:
            cliente.etapa = EtapaFlujo.IDENTIFICACION

    cons = consentimiento_de(backend, cliente)
    if cons and not cons.id_cliente and cliente.id_cliente:
        cons.id_cliente = cliente.id_cliente
        backend.guardar_consentimiento(cons)
    return cliente


# ---------------------------------------------------------------------------
# Typos de repuesto conocidos
# ---------------------------------------------------------------------------
#
# Reportado en producción: a "quiero una correo para un aveo" el bot buscó
# "cuerpo" (otra palabra real, ninguna relación con lo pedido) — el LLM no
# reparó que "correo" era un typo de "correa". La búsqueda en sí funcionó
# bien sobre la palabra que le pasaron; el error fue de interpretación,
# aguas arriba del catálogo. No es un corrector ortográfico general: es una
# lista curada y acotada de casos reales que ya mordieron en producción.
#
# Solo se corrige cuando un DETERMINANTE FEMENINO precede la palabra ("una
# correo", "la correo", "esa correo"): nadie dice "la correo" o "una correo"
# para referirse al email real — "el correo", "un correo", "mi correo" son
# los tres masculinos. Ese desajuste de concordancia de género ES la señal
# de que es un typo de "correa", no una mención real de correo electrónico:
# "mándame el comprobante a mi correo" nunca dispara esto, porque "mi" no
# está en la lista de determinantes femeninos.
_TYPOS_REPUESTO = {"correo": "correa"}
_DETERMINANTES_FEMENINOS = (
    "una", "la", "las", "esa", "esas", "otra", "otras", "nueva", "misma",
)


def corregir_typos_repuesto(texto: str) -> str:
    """Corrige typos de repuesto conocidos en el texto que ve el LLM.

    No se aplica a lo que queda en el registro de eventos — `main.py` guarda
    el texto CRUDO del cliente para auditoría; esto solo corrige la copia
    que se le pasa al modelo (y a la memoria conversacional, para que el
    contexto de turnos futuros también lea "correa")."""
    if not texto:
        return texto
    resultado = texto
    for malo, bueno in _TYPOS_REPUESTO.items():
        patron = re.compile(
            rf"\b({'|'.join(_DETERMINANTES_FEMENINOS)})\s+{malo}\b",
            re.IGNORECASE,
        )
        resultado = patron.sub(lambda m: f"{m.group(1)} {bueno}", resultado)
    return resultado
