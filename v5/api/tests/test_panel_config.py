"""/admin/config: página y endpoints para cambiar Odoo/Wompi sin redeploy.

Usa CONFIG_ADMIN_TOKEN, separado del API_TOKEN compartido — por diseño, sin
ese token configurado la página queda cerrada incluso en modo simulado (no
hay bypass para credenciales de pago, a diferencia de _verificar_token)."""

from unittest.mock import patch

from fastapi.testclient import TestClient

from .. import main as main_module
from ..backends import fijar_backend
from ..backends.memoria import BackendMemoria
from ..config import Config


def _cliente_de_prueba(config_admin_token: str = "secreto-admin"):
    backend = BackendMemoria()
    fijar_backend(backend)
    cfg = Config()
    cfg.config_admin_token = config_admin_token
    main_module._config = cfg
    return TestClient(main_module.app), cfg


def test_pagina_html_no_requiere_token():
    client, _ = _cliente_de_prueba()
    r = client.get("/admin/config")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    assert "Configuraci" in r.text


def test_actual_sin_token_rechaza():
    client, _ = _cliente_de_prueba()
    r = client.get("/admin/config/actual")
    assert r.status_code == 401


def test_actual_sin_config_admin_token_configurado_rechaza_incluso_con_header():
    """A diferencia de API_TOKEN, sin CONFIG_ADMIN_TOKEN seteado la página
    queda cerrada — no hay modo abierto para credenciales de pago."""
    client, _ = _cliente_de_prueba(config_admin_token="")
    r = client.get("/admin/config/actual", headers={"x-api-key": "lo que sea"})
    assert r.status_code == 401


def test_actual_con_token_correcto_devuelve_valores_enmascarados():
    client, cfg = _cliente_de_prueba()
    cfg.odoo_url = "https://cliente.odoo.com"
    cfg.odoo_password = "supersecreta123"
    cfg.wompi_public_key = "pub_test_abc"

    r = client.get("/admin/config/actual", headers={"x-api-key": "secreto-admin"})
    assert r.status_code == 200
    d = r.json()
    assert d["odoo_url"] == "https://cliente.odoo.com"
    assert d["wompi_public_key"] == "pub_test_abc"  # llave pública, no se enmascara
    assert d["odoo_password_enmascarada"].endswith("a123")
    assert d["odoo_password_enmascarada"] != "supersecreta123"  # nunca en texto plano


def test_guardar_sin_token_rechaza():
    client, _ = _cliente_de_prueba()
    r = client.post("/admin/config/guardar", json={"backend": "odoo"})
    assert r.status_code == 401


def test_guardar_filtra_campos_vacios_antes_de_llamar_secret_manager():
    client, _ = _cliente_de_prueba()
    with patch("api.main.guardar_config_mutable") as mock_guardar:
        r = client.post(
            "/admin/config/guardar",
            headers={"x-api-key": "secreto-admin"},
            json={"backend": "odoo", "odoo_url": "", "pago": "wompi"},
        )
    assert r.status_code == 200
    assert r.json()["ok"] is True
    guardado = mock_guardar.call_args[0][0]
    assert guardado == {"backend": "odoo", "pago": "wompi"}  # "" fuera


def test_guardar_nada_que_guardar_no_llama_secret_manager():
    client, _ = _cliente_de_prueba()
    with patch("api.main.guardar_config_mutable") as mock_guardar:
        r = client.post(
            "/admin/config/guardar",
            headers={"x-api-key": "secreto-admin"},
            json={},
        )
    assert r.status_code == 200
    assert r.json()["ok"] is False
    mock_guardar.assert_not_called()


def test_guardar_error_de_secret_manager_no_revienta_el_endpoint():
    client, _ = _cliente_de_prueba()
    with patch("api.main.guardar_config_mutable", side_effect=RuntimeError("sin permisos")):
        r = client.post(
            "/admin/config/guardar",
            headers={"x-api-key": "secreto-admin"},
            json={"backend": "odoo"},
        )
    assert r.status_code == 200
    assert r.json()["ok"] is False
    assert "sin permisos" in r.json()["detalle"]


def test_probar_odoo_sin_token_rechaza():
    client, _ = _cliente_de_prueba()
    r = client.post("/admin/config/probar-odoo", json={})
    assert r.status_code == 401


def test_probar_odoo_campos_incompletos_no_intenta_conectar():
    client, _ = _cliente_de_prueba()
    r = client.post(
        "/admin/config/probar-odoo",
        headers={"x-api-key": "secreto-admin"},
        json={"odoo_url": "https://x.odoo.com"},  # faltan db/usuario/password
    )
    assert r.status_code == 200
    d = r.json()
    assert d["ok"] is False
    assert "Faltan datos" in d["detalle"]
