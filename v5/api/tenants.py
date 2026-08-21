"""Registro de tenants (Fase 9) — scaffold.

La tenant key es el `phone_number_id` de WhatsApp (o el bot id en la demo de
Telegram). Hoy solo hay un tenant activo (Oscar / La Tienda Del Repuesto), así
que este registro no cambia ningún comportamiento actual: `resolver_config()`
sin argumento (o con una key desconocida) devuelve exactamente lo que ya
devuelve `Config()` hoy.

Deliberadamente NO está enganchado a `main.py` todavía — eso implica tocar el
singleton global (`_config`, `obtener_backend()`) y es una refactorización de
riesgo alto para hacerla a las carreras antes de una demo. El siguiente paso
real de la Fase 9 es: (1) que `obtener_backend()` deje de ser un singleton
único y cachee una instancia por tenant, (2) que `/chat` reciba o resuelva la
tenant key (header, o el `phone_number_id` que manda WhatsApp) antes de tocar
`_config`/`obtener_backend()`, (3) un Google Sheet por tenant en vez del
compartido. Ver `PLAN_V5.md` §2.3.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .config import Config, obtener_config

TENANT_POR_DEFECTO = "oscar-tienda-del-repuesto"


@dataclass
class Tenant:
    id_tenant: str
    negocio_nombre: str
    sheets_documento_id: str = ""  # vacío = usa el que ya está en env (single-tenant)


# Semilla: el único tenant real hoy. Agregar otro cliente es una entrada más
# acá (más, cuando la Fase 9 se termine de enganchar, su propio Sheet).
REGISTRO: dict[str, Tenant] = {
    TENANT_POR_DEFECTO: Tenant(
        id_tenant=TENANT_POR_DEFECTO,
        negocio_nombre="La Tienda Del Repuesto",
    ),
}


def resolver_tenant(phone_number_id: str = "") -> Tenant:
    return REGISTRO.get(phone_number_id, REGISTRO[TENANT_POR_DEFECTO])


def resolver_config(phone_number_id: str = "") -> Config:
    """Punto de extensión: hoy devuelve la Config global de siempre (cero
    cambio de comportamiento). Cuando la Fase 9 se enganche de verdad, acá es
    donde se construiría una Config por tenant en vez de reusar la global."""
    return obtener_config()
