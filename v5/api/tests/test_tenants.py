"""Fase 9 (scaffold): resolución de tenant no cambia el comportamiento actual."""

from ..tenants import TENANT_POR_DEFECTO, resolver_config, resolver_tenant


def test_sin_phone_number_id_devuelve_tenant_por_defecto():
    tenant = resolver_tenant()
    assert tenant.id_tenant == TENANT_POR_DEFECTO
    assert tenant.negocio_nombre == "La Tienda Del Repuesto"


def test_phone_number_id_desconocido_cae_al_default():
    tenant = resolver_tenant("algo-que-no-existe")
    assert tenant.id_tenant == TENANT_POR_DEFECTO


def test_resolver_config_no_rompe(config):
    resuelta = resolver_config()
    assert resuelta.negocio_nombre  # existe y es la Config global de siempre
