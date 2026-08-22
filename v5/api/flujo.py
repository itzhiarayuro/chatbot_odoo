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

MENSAJE_RECHAZO = (
    "Listo, no hay problema. Sin esa autorización no puedo atenderlo por "
    "acá. Si más adelante cambia de opinión, escríbame y empezamos de cero."
)

MENSAJE_YA_RECHAZADO = (
    "En este chat quedó registrada su decisión de no autorizar el uso de "
    "datos. Si quiere continuar, escriba *Acepto* y retomamos."
)

# --- Fase 2: Tipo de cliente (crédito / contado) ------------------------------

TOKEN_BOTONES_TIPO = "[BOTONES:Crédito|Contado]"

MENSAJE_TIPO = (
    "Perfecto. Para continuar, ¿cómo maneja sus compras con nosotros?\n\n"
    "*Crédito* → facturamos a 30/60 días (requiere NIT y cupo aprobado)\n"
    "*Contado* → paga al confirmar el pedido\n\n"
    "Responda *Crédito* o *Contado*.\n"
    f"{TOKEN_BOTONES_TIPO}"
)

MENSAJE_PEDIR_NIT = (
    "Entendido, maneja *crédito*.\n\n"
    "Necesito su **NIT completo SIN dígito de verificación** "
    "(ejemplo: 900123456).\n\n"
    "Escríbalo y valido su cupo."
)

MENSAJE_NIT_INCORRECTO = (
    "Ese NIT no coincide con nuestra base. Por favor verifique y "
    "envíe el NIT **sin dígito de verificación** (solo números)."
)

# Tras varios intentos fallidos no se deja al cliente atrapado repitiendo el
# NIT para siempre: se ofrece salida por Cartera y se continúa de contado.
MENSAJE_NIT_SIN_CUPO = (
    "No logré validar un cupo de crédito con ese NIT. Si cree que debería "
    "tenerlo, comuníquese con Cartera al {cartera_telefono} para que lo "
    "habiliten.\n\n"
    "Mientras tanto seguimos de *contado* para que no se detenga su pedido. "
    "¿En qué le ayudo hoy?"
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
    "Su cupo disponible ({cupo_credito:,.0f}) no alcanza para este pedido "
    "({total_pedido:,.0f}). Comuníquese con Cartera al {cartera_telefono} "
    "para ampliar el cupo, o hagamos el pedido por un valor menor."
)

MENSAJE_CREDITO_ACTIVO = (
    "NIT validado. Tiene cupo de crédito disponible: "
    "{cupo_credito:,.0f}.\n\n"
    "¿En qué le ayudo hoy?"
)

MENSAJE_CONTADO = (
    "Entendido, maneja *contado*.\n\n"
    "¿En qué le ayudo hoy?"
)

_ACEPTA = frozenset({
    "acepto", "si", "sí", "ok", "okay", "de acuerdo", "autorizo",
    "aceptar", "claro", "dale", "listo", "yes", "si acepto", "sí acepto",
})
_RECHAZA = frozenset({
    "no acepto", "no", "rechazo", "no autorizo", "no quiero", "nunca",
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
    # Frases un poco más largas: "sí, acepto el tratamiento"
    if "no acept" in n or "no autoriz" in n:
        return False
    if "acepto" in n or "autorizo" in n:
        return True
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


def gate_consentimiento(
    backend: Backend, cliente: Cliente, texto_usuario: str
) -> ResultadoGate:
    """Primer filtro de cada turno. Idempotente."""
    existente = consentimiento_de(backend, cliente)
    if existente and existente.aceptado:
        cliente.consentimiento_aceptado = True
        if cliente.etapa == EtapaFlujo.CONSENTIMIENTO:
            cliente.etapa = EtapaFlujo.IDENTIFICACION
        return ResultadoGate(bloquear=False, cliente=cliente)

    decision = interpretar_consentimiento(texto_usuario)

    if existente and not existente.aceptado:
        if decision is True:
            registrar_consentimiento(backend, cliente, True)
            return ResultadoGate(bloquear=False, cliente=cliente)
        if decision is False:
            return ResultadoGate(bloquear=True, texto=MENSAJE_RECHAZO, cliente=cliente)
        return ResultadoGate(bloquear=True, texto=MENSAJE_YA_RECHAZADO, cliente=cliente)

    # Sin registro todavía
    if decision is True:
        registrar_consentimiento(backend, cliente, True)
        return ResultadoGate(bloquear=False, cliente=cliente)
    if decision is False:
        registrar_consentimiento(backend, cliente, False)
        return ResultadoGate(bloquear=True, texto=MENSAJE_RECHAZO, cliente=cliente)
    return ResultadoGate(bloquear=True, texto=MENSAJE_HABEAS, cliente=cliente)


def _normalizar_nit(texto: str) -> str:
    """Deja solo dígitos del NIT."""
    return re.sub(r"\D", "", texto or "")


def interpretar_tipo(texto: str) -> str | None:
    """Devuelve 'credito', 'contado' o None si no se entiende."""
    n = _normalizar(texto)
    if not n:
        return None
    if n in ("credito", "crédito", "cred", "fiado", "cuenta"):
        return "credito"
    if n in ("contado", "efectivo", "pago", "ahora", "ya"):
        return "contado"
    return None


def validar_nit(backend: Backend, nit: str, cliente: Cliente) -> bool:
    """Valida que el NIT coincida con la ficha del cliente."""
    if not cliente.id_cliente:
        return False
    nit_limpio = _normalizar_nit(nit)
    ficha_nit = _normalizar_nit(cliente.nit)
    return nit_limpio == ficha_nit and bool(nit_limpio)


def gate_tipo(
    backend: Backend, cliente: Cliente, texto_usuario: str, config: Config | None = None
) -> ResultadoGate:
    """Segundo filtro: define tipo de cliente. Si elige crédito, pasa la mano
    a `gate_nit` (bandera `esperando_nit`) en vez de validar acá — las dos
    preguntas comparten `etapa=TIPO`, la bandera es lo único que distingue
    "esperando crédito/contado" de "esperando el NIT"."""
    if cliente.etapa in (EtapaFlujo.ASESORIA, EtapaFlujo.KYC):
        return ResultadoGate(bloquear=False, cliente=cliente)

    if cliente.esperando_nit:
        # Le toca el turno a gate_nit, no se vuelve a preguntar tipo.
        return ResultadoGate(bloquear=False, cliente=cliente)

    # Primera vez en etapa TIPO (viene de IDENTIFICACION): preguntar tipo
    if cliente.etapa != EtapaFlujo.TIPO:
        cliente.etapa = EtapaFlujo.TIPO
        cliente.tipo = None  # limpiar tipo de ficha; esperamos respuesta del usuario
        return ResultadoGate(bloquear=True, texto=MENSAJE_TIPO, cliente=cliente)

    # Ya está en TIPO: si cliente.tipo es None, esperamos respuesta del usuario
    if cliente.tipo is None:
        tipo = interpretar_tipo(texto_usuario)
        if tipo is None:
            return ResultadoGate(bloquear=True, texto=MENSAJE_TIPO, cliente=cliente)

        if tipo == "credito":
            cliente.esperando_nit = True
            return ResultadoGate(bloquear=True, texto=MENSAJE_PEDIR_NIT, cliente=cliente)
        else:
            # Contado: avanza directo
            cliente.etapa = EtapaFlujo.ASESORIA
            return ResultadoGate(bloquear=False, texto=MENSAJE_CONTADO, cliente=cliente)

    # Si cliente.tipo NO es None (vino de la ficha y no se preguntó), procesar directo
    # (caso edge: cliente identificado pero gate_tipo llamado sin pasar por la pregunta)
    if cliente.tipo.value == "credito":
        if cliente.estado_cliente.value == "bloqueado":
            texto = MENSAJE_BLOQUEADO_CARTERA.format(
                saldo_deuda=cliente.saldo_deuda,
                cartera_telefono=(config.cartera_telefono if config else "555 55 55"),
            )
            return ResultadoGate(bloquear=True, texto=texto, cliente=cliente)
        # Crédito activo
        texto = MENSAJE_CREDITO_ACTIVO.format(cupo_credito=cliente.cupo_credito)
        cliente.etapa = EtapaFlujo.ASESORIA
        return ResultadoGate(bloquear=False, texto=texto, cliente=cliente)
    else:
        # Contado
        cliente.etapa = EtapaFlujo.ASESORIA
        return ResultadoGate(bloquear=False, texto=MENSAJE_CONTADO, cliente=cliente)


def _resultado_ficha_adoptada(cliente: Cliente, config: Config | None) -> ResultadoGate:
    """Ya se cargó una ficha (por NIT o por teléfono). Enruta según su estado:
    bloqueado por cartera, crédito activo con cupo, o contado."""
    from .modelos import TipoCliente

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
    if cliente.tipo == TipoCliente.CREDITO:
        texto = MENSAJE_CREDITO_ACTIVO.format(cupo_credito=cliente.cupo_credito)
        return ResultadoGate(bloquear=False, texto=texto, cliente=cliente)
    # El NIT correspondía a un cliente de contado.
    return ResultadoGate(bloquear=False, texto=MENSAJE_CONTADO, cliente=cliente)


def gate_nit(
    backend: Backend, cliente: Cliente, texto_usuario: str, config: Config | None = None
) -> ResultadoGate:
    """Tercer filtro (solo para crédito): valida el NIT enviado.

    Dos caminos para reconocer el NIT:
      1. Coincide con la ficha ya cargada por teléfono (producción/WhatsApp: el
         número identifica al cliente).
      2. El cliente aún no está identificado por teléfono y el NIT coincide con
         alguna ficha de la base → se adopta esa ficha. Esto es lo que permite,
         en la demo por Telegram desde un solo número, 'ser' distintos clientes
         según el NIT que se escriba. La verificación de identidad la hace luego
         el gate de KYC (pregunta de seguridad), así que adoptar por NIT no salta
         ningún control.
    """
    if not cliente.esperando_nit:
        return ResultadoGate(bloquear=False, cliente=cliente)

    nit = _normalizar_nit(texto_usuario)
    if not nit:
        return ResultadoGate(bloquear=True, texto=MENSAJE_PEDIR_NIT, cliente=cliente)

    ficha = None
    if validar_nit(backend, nit, cliente):
        ficha = resolver_ficha(backend, cliente)
    elif not cliente.id_cliente:
        ficha = backend.obtener_ficha_por_nit(nit)

    if ficha:
        aplicar_ficha(cliente, ficha)
        return _resultado_ficha_adoptada(cliente, config)

    cliente.nit_intentos += 1
    if cliente.nit_intentos >= _MAX_INTENTOS_NIT:
        # Escape del bucle: se abandona el crédito y se sigue de contado
        # para no dejar al cliente repitiendo el NIT indefinidamente.
        from .modelos import TipoCliente

        cliente.esperando_nit = False
        cliente.nit_intentos = 0
        cliente.tipo = TipoCliente.CONTADO
        cliente.etapa = EtapaFlujo.ASESORIA
        texto = MENSAJE_NIT_SIN_CUPO.format(
            cartera_telefono=(config.cartera_telefono if config else "555 55 55"),
        )
        return ResultadoGate(bloquear=False, texto=texto, cliente=cliente)
    # esperando_nit sigue True: el siguiente turno vuelve a intentar el NIT.
    return ResultadoGate(bloquear=True, texto=MENSAJE_NIT_INCORRECTO, cliente=cliente)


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


def _campos_kyc_disponibles(cliente: Cliente) -> dict[str, str]:
    crudos = {
        "ciudad": cliente.ciudad,
        "placa": cliente.placa,
        "ref_ultimo_pedido": cliente.ref_ultimo_pedido,
    }
    return {k: v for k, v in crudos.items() if (v or "").strip()}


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
    if dado and (dado == esperado or (esperado and esperado in dado)):
        cliente.kyc_verificado = True
        cliente.kyc_campo_pendiente = ""
        cliente.kyc_intentos = 0
        return ResultadoGate(bloquear=False, cliente=cliente)

    cliente.kyc_intentos += 1
    if cliente.kyc_intentos >= _MAX_INTENTOS_KYC:
        return ResultadoGate(bloquear=True, texto=MENSAJE_KYC_FALLIDO, cliente=cliente)
    return ResultadoGate(
        bloquear=True,
        texto=f"Eso no coincide con lo que tengo registrado. {_ETIQUETAS_CAMPO[campo]}",
        cliente=cliente,
    )


def identificar(backend: Backend, cliente: Cliente) -> Cliente:
    """Carga la ficha si el celular o el nombre ya están en la base.

    Solo REAPLICA la ficha completa (tipo, estado, cupo…) mientras el cliente
    todavía no pasó de IDENTIFICACION. Una vez que ya está en TIPO/KYC/
    ASESORIA, `gate_tipo` puede haber puesto `cliente.tipo = None` a propósito
    como bandera de "esperando que el cliente responda" (para exigir el NIT
    incluso si la ficha ya dice crédito) — reaplicar la ficha cada turno
    borraría esa bandera y se saltaría la validación de NIT por completo.
    """
    ficha = resolver_ficha(backend, cliente)
    if not ficha:
        return cliente

    ya_avanzo = cliente.id_cliente and cliente.etapa not in (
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
