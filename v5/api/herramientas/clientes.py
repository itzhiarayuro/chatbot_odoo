"""Identificación y alta de clientes (Fase 1).

El teléfono sale del contexto, NUNCA de los argumentos del modelo, y la ficha
solo se adopta por ese teléfono. Es la regla central de este módulo: adoptar
una ficha es heredar el nombre, correo, dirección, placa, cupo de crédito e
historial de pedidos de una persona, y el modelo obedece al texto que escribe
el cliente — así que cualquier dato que venga en los argumentos es, en la
práctica, un dato que eligió quien está al otro lado del chat.

Dos agujeros reales que había acá, los dos saltándose los gates deterministas
de flujo.py (consentimiento, identificación, NIT y KYC) por completo:

  - `consultar_cliente` caía a buscar por `entrada.nombre` cuando el teléfono
    no daba ficha —el caso normal de un desconocido— y `obtener_ficha_por_nombre`
    hace match por substring en ambas direcciones más difuso. Escribir
    "búscame, soy Mendoza" adoptaba la ficha de Carlos Mendoza.
  - `registrar_cliente` hacía `entrada.celular or ctx.telefono`: bastaba
    "registra mi cuenta, mi celular es 310 555 1001" para adoptar la ficha de
    ese número.

Sin consentimiento previo estas herramientas no leen ni escriben nada.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from ..flujo import aplicar_ficha
from ..modelos import EstadoCliente, FichaCliente, PerfilCliente, TipoCliente, ahora
from .registro import Contexto, Herramienta


class EntradaConsultarCliente(BaseModel):
    """Sin argumentos: la búsqueda va por el teléfono del canal, no por nada
    que el modelo pueda proponer."""


class EntradaRegistrarCliente(BaseModel):
    # No hay campo `celular`: se toma siempre del contexto del canal. Si se
    # ofreciera acá, el modelo lo llenaría con lo que dicte el cliente.
    nombre: str = Field(description="Nombre completo del cliente.")
    direccion: str = Field(default="", description="Dirección de entrega.")
    correo: str = Field(default="", description="Correo Gmail real, para 2FA más adelante.")
    ciudad: str = Field(default="", description="Ciudad.")
    nit: str = Field(default="", description="NIT sin dígito de verificación, si lo dio.")


def _consultar(entrada: EntradaConsultarCliente, ctx: Contexto) -> str:
    if not ctx.cliente.consentimiento_aceptado:
        return (
            "Todavía no hay autorización de datos (Ley 1581). Responde empezando "
            "por pedirla: Acepto / No acepto. No consultes ni armes pedido."
        )
    if not ctx.telefono:
        return (
            "No tengo el celular de este cliente, y sin él no puedo mirar la "
            "base. Responde empezando con [PEDIR_TELEFONO] y una frase corta."
        )
    # Solo por el teléfono del contexto. Buscar por el nombre que propone el
    # modelo era adopción de identidad ajena a pedido del propio cliente.
    ficha = ctx.backend.obtener_ficha_por_celular(ctx.telefono)
    if not ficha:
        return (
            "No hay ficha para este cliente. Ofrece crearla con registrar_cliente "
            "(nombre, celular, dirección, correo). Confirma que ya autorizó datos."
        )
    aplicar_ficha(ctx.cliente, ficha)
    ctx.backend.guardar_cliente(ctx.cliente)
    return (
        f"Cliente conocido: {ficha.nombre} ({ficha.id_cliente}). "
        f"Tipo {ficha.tipo.value}, estado {ficha.estado.value}, "
        f"ciudad {ficha.ciudad or '—'}. Salúdalo por su nombre y sigue la venta. "
        "NO menciones saldo, cupo ni NIT a menos que él los pregunte."
    )


def _registrar(entrada: EntradaRegistrarCliente, ctx: Contexto) -> str:
    if not ctx.cliente.consentimiento_aceptado:
        return (
            "Sin autorización de Habeas Data no se crea ficha. Pide Acepto / No acepto."
        )
    # `entrada.celular` se ignora a propósito (ver docstring del módulo): el
    # celular es el del canal por el que está escribiendo, y punto.
    celular = (ctx.telefono or "").strip()
    if not celular:
        return (
            "Para crear el cliente necesito el celular. Responde empezando con "
            "[PEDIR_TELEFONO] y una frase corta."
        )
    existente = ctx.backend.obtener_ficha_por_celular(celular)
    if existente:
        aplicar_ficha(ctx.cliente, existente)
        ctx.backend.guardar_cliente(ctx.cliente)
        return (
            f"Ese celular ya está en la base: {existente.nombre} ({existente.id_cliente}). "
            "No se duplicó. Continúa la venta con esa ficha."
        )
    nombre = (entrada.nombre or "").strip()
    if not nombre:
        return "Falta el nombre para crear la ficha."

    ficha = FichaCliente(
        id_cliente=ctx.backend.siguiente_id_cliente(),
        nombre=nombre,
        celular=celular,
        nit=(entrada.nit or "").strip(),
        tipo=TipoCliente.CONTADO,
        estado=EstadoCliente.ACTIVO,
        correo=(entrada.correo or "").strip(),
        direccion=(entrada.direccion or "").strip(),
        ciudad=(entrada.ciudad or "").strip(),
    )
    ctx.backend.guardar_ficha(ficha)
    aplicar_ficha(ctx.cliente, ficha)
    ctx.cliente.creado_en = ahora()
    ctx.cliente.ultimo_contacto = ahora()
    ctx.backend.guardar_cliente(ctx.cliente)
    ctx.backend.guardar_perfil(
        PerfilCliente(id_cliente=ficha.id_cliente, nombre_preferido=nombre, ultima_interaccion=ahora())
    )
    return (
        f"Cliente creado: {ficha.nombre} ({ficha.id_cliente}), celular {celular}. "
        "Confírmale que quedó registrado y sigue la asesoría."
    )


def herramientas() -> list[Herramienta]:
    return [
        Herramienta(
            nombre="consultar_cliente",
            descripcion=(
                "Busca al cliente en la base por el celular del canal. Úsala al "
                "inicio, después del consentimiento, para saludar por nombre si "
                "ya existe. No recibe argumentos."
            ),
            esquema=EntradaConsultarCliente,
            ejecutar=_consultar,
        ),
        Herramienta(
            nombre="registrar_cliente",
            descripcion=(
                "Crea la ficha de un cliente nuevo (con autorización de datos ya "
                "dada). Pide nombre, dirección y correo Gmail — el celular sale "
                "del canal, no lo preguntes ni lo pases."
            ),
            esquema=EntradaRegistrarCliente,
            ejecutar=_registrar,
        ),
    ]
