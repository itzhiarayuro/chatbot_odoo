"""Memoria dinámica por cliente (Fase 4).

No es la memoria de conversación del modelo (esa se poda y se pierde al
reiniciar) — es un perfil persistido en el backend que se relee e inyecta al
sistema en cada turno, para que Oscar recuerde entre conversaciones sin
depender de que el modelo "se acuerde".
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from ..modelos import PerfilCliente, ahora
from .registro import Contexto, Herramienta


def obtener_perfil(backend, id_cliente: str) -> PerfilCliente | None:
    if not id_cliente:
        return None
    for p in backend.listar_perfiles():
        if p.id_cliente == id_cliente:
            return p
    return None


def tocar_perfil(backend, cliente) -> None:
    """Crea o actualiza el registro de última interacción. Se llama en cada
    turno exitoso; no pisa lo que ya se aprendió (vehículos, notas)."""
    if not cliente.id_cliente:
        return
    perfil = obtener_perfil(backend, cliente.id_cliente) or PerfilCliente(
        id_cliente=cliente.id_cliente
    )
    if cliente.nombre and not perfil.nombre_preferido:
        perfil.nombre_preferido = cliente.nombre
    perfil.ultima_interaccion = ahora()
    backend.guardar_perfil(perfil)


class EntradaActualizarPerfil(BaseModel):
    vehiculo: str = Field(
        default="",
        description=(
            "Vehículo del cliente si lo menciona (marca, modelo, año). Se "
            "agrega a lo que ya se sabía, no lo reemplaza."
        ),
    )
    nota: str = Field(
        default="",
        description="Algo útil para futuras ventas: preferencia, dato del taller, etc.",
    )
    nombre_preferido: str = Field(
        default="",
        description="Si el cliente pide que le digan de otra forma (apodo, etc.).",
    )


def _actualizar(entrada: EntradaActualizarPerfil, ctx: Contexto) -> str:
    if not ctx.cliente.id_cliente:
        return "Este cliente todavía no tiene ficha; no hay dónde guardar el perfil."

    perfil = obtener_perfil(ctx.backend, ctx.cliente.id_cliente) or PerfilCliente(
        id_cliente=ctx.cliente.id_cliente
    )

    if entrada.vehiculo:
        vehiculos = {v.strip() for v in perfil.vehiculos.split(",") if v.strip()}
        vehiculos.add(entrada.vehiculo.strip())
        perfil.vehiculos = ", ".join(sorted(vehiculos))
    if entrada.nota:
        notas = [n.strip() for n in perfil.notas.split(";") if n.strip()]
        if entrada.nota.strip() not in notas:
            notas.append(entrada.nota.strip())
        perfil.notas = "; ".join(notas[-5:])  # las 5 más recientes, no crece sin límite
    if entrada.nombre_preferido:
        perfil.nombre_preferido = entrada.nombre_preferido.strip()

    perfil.ultima_interaccion = ahora()
    ctx.backend.guardar_perfil(perfil)
    return "Perfil actualizado. No se lo menciones al cliente, es interno."


def herramientas() -> list[Herramienta]:
    return [
        Herramienta(
            nombre="actualizar_perfil",
            descripcion=(
                "Guarda algo que aprendiste del cliente para futuras conversaciones: "
                "qué vehículo(s) tiene, una preferencia, o cómo le gusta que le digan. "
                "Úsala cuando el cliente lo mencione, sin preguntarle aparte."
            ),
            esquema=EntradaActualizarPerfil,
            ejecutar=_actualizar,
        )
    ]
