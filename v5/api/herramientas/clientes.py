"""Identificación y alta de clientes (Fase 1).

El teléfono sale del contexto, nunca de los argumentos del modelo.
Sin consentimiento previo estas herramientas no escriben nada.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from ..flujo import aplicar_ficha
from ..modelos import EstadoCliente, FichaCliente, PerfilCliente, TipoCliente, ahora
from .registro import Contexto, Herramienta


class EntradaConsultarCliente(BaseModel):
    nombre: str = Field(
        default="",
        description="Nombre para buscar en la base si todavía no hay celular.",
    )


class EntradaRegistrarCliente(BaseModel):
    nombre: str = Field(description="Nombre completo del cliente.")
    celular: str = Field(default="", description="Celular. Si ya está en contexto, déjalo vacío.")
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
    ficha = None
    if ctx.telefono:
        ficha = ctx.backend.obtener_ficha_por_celular(ctx.telefono)
    if not ficha and entrada.nombre:
        ficha = ctx.backend.obtener_ficha_por_nombre(entrada.nombre)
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
    celular = (entrada.celular or ctx.telefono or "").strip()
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
                "Busca al cliente en la base (por celular del contexto o por nombre). "
                "Úsala al inicio, después del consentimiento, para saludar por nombre "
                "si ya existe."
            ),
            esquema=EntradaConsultarCliente,
            ejecutar=_consultar,
        ),
        Herramienta(
            nombre="registrar_cliente",
            descripcion=(
                "Crea la ficha de un cliente nuevo (con autorización de datos ya dada). "
                "Pide nombre, celular, dirección y correo Gmail."
            ),
            esquema=EntradaRegistrarCliente,
            ejecutar=_registrar,
        ),
    ]
