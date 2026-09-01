"""Envoltorio delgado sobre Google Secret Manager.

Guarda la configuración que se puede cambiar sin redeploy (credenciales de
Odoo, llaves de Wompi, qué backend/pasarela está activo) — lo edita
`/admin/config`. Aislado en su propio archivo a propósito: es lo único que
importa `google.cloud.secretmanager`, así que es lo único que hay que
mockear en tests; el resto del código nunca lo toca directamente.

Si `GOOGLE_CLOUD_PROJECT` no está seteado (dev local, tests) estas funciones
no intentan ninguna llamada de red — devuelven vacío en silencio. La
configuración sigue funcionando exactamente como hoy, solo por variables de
entorno, tal como antes de que existiera este archivo.
"""

from __future__ import annotations

import json
import os

NOMBRE_SECRETO = "chatbot-v5-config"


def _proyecto() -> str:
    return (os.getenv("GOOGLE_CLOUD_PROJECT") or "").strip()


def leer_config_mutable() -> dict:
    """Última versión del secreto, como dict. `{}` si no hay proyecto
    configurado, si el secreto no existe todavía, o si Secret Manager no
    responde — nunca debe tumbar el arranque de la app."""
    proyecto = _proyecto()
    if not proyecto:
        return {}
    from google.api_core.exceptions import GoogleAPICallError
    from google.cloud import secretmanager

    cliente = secretmanager.SecretManagerServiceClient()
    nombre = f"projects/{proyecto}/secrets/{NOMBRE_SECRETO}/versions/latest"
    try:
        respuesta = cliente.access_secret_version(name=nombre)
    except GoogleAPICallError:
        return {}
    crudo = respuesta.payload.data.decode("utf-8")
    try:
        valores = json.loads(crudo)
    except (ValueError, TypeError):
        return {}
    return valores if isinstance(valores, dict) else {}


def guardar_config_mutable(valores: dict) -> None:
    """Fusiona `valores` sobre la configuración mutable actual y agrega una
    nueva versión del secreto — nunca se pierden campos que no se estén
    editando en este guardado. Crea el secreto si es la primera vez."""
    proyecto = _proyecto()
    if not proyecto:
        raise RuntimeError(
            "GOOGLE_CLOUD_PROJECT no está configurado: no se puede guardar "
            "en Secret Manager."
        )
    from google.api_core.exceptions import NotFound
    from google.cloud import secretmanager

    cliente = secretmanager.SecretManagerServiceClient()
    actual = leer_config_mutable()
    actual.update({k: v for k, v in valores.items() if v is not None})

    padre_proyecto = f"projects/{proyecto}"
    nombre_secreto = f"{padre_proyecto}/secrets/{NOMBRE_SECRETO}"
    try:
        cliente.get_secret(name=nombre_secreto)
    except NotFound:
        cliente.create_secret(
            request={
                "parent": padre_proyecto,
                "secret_id": NOMBRE_SECRETO,
                "secret": {"replication": {"automatic": {}}},
            }
        )

    cliente.add_secret_version(
        request={
            "parent": nombre_secreto,
            "payload": {"data": json.dumps(actual).encode("utf-8")},
        }
    )
