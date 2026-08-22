"""Fábrica de backends: acá se materializa el switch `BACKEND`."""

from __future__ import annotations

import logging

from ..config import Config, obtener_config
from .base import Backend
from .memoria import BackendMemoria

log = logging.getLogger(__name__)

_instancia: Backend | None = None


def construir_backend(config: Config | None = None) -> Backend:
    config = config or obtener_config()

    if config.backend in ("memoria", "simulado"):
        return BackendMemoria()

    if config.backend == "sheets":
        from .sheets import BackendSheets

        return BackendSheets(
            documento_id=config.sheets_documento_id,
            credenciales_json=config.sheets_credenciales_json,
            inventario_documento_id=config.sheets_inventario_documento_id,
            inventario_pestana=config.sheets_inventario_pestana,
        )

    if config.backend == "odoo":
        from .odoo import BackendOdoo

        # Los carritos se quedan donde estén hoy; no ensucian el ERP.
        if config.sheets_documento_id:
            from .sheets import BackendSheets

            almacen: Backend = BackendSheets(
                documento_id=config.sheets_documento_id,
                credenciales_json=config.sheets_credenciales_json,
            )
        else:
            almacen = BackendMemoria()

        return BackendOdoo(
            url=config.odoo_url,
            db=config.odoo_db,
            usuario=config.odoo_usuario,
            password=config.odoo_password,
            almacen_carritos=almacen,
        )

    raise ValueError(f"BACKEND desconocido: {config.backend}")


def obtener_backend(recargar: bool = False) -> Backend:
    global _instancia
    if _instancia is None or recargar:
        _instancia = construir_backend()
        log.info("Backend activo: %s", _instancia.nombre)
    return _instancia


def fijar_backend(backend: Backend | None) -> None:
    """Inyección para tests y para el demo local."""
    global _instancia
    _instancia = backend


__all__ = ["Backend", "BackendMemoria", "construir_backend", "obtener_backend", "fijar_backend"]
