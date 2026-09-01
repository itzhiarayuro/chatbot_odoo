"""Config._aplicar_config_mutable: los valores en Secret Manager (si los hay)
pisan a los de entorno; si Secret Manager falla o no hay nada guardado,
Config se comporta exactamente como antes de que existiera este mecanismo."""

from unittest.mock import patch

from ..config import Config


def _config_sin_gate():
    """Config normal (MODO_SIMULADO=true en conftest la deja sin tocar Secret
    Manager en __post_init__) — estos tests llaman _aplicar_config_mutable
    directo para probar solo esa lógica, sin depender del gate de arranque."""
    return Config()


def test_valores_en_secret_manager_pisan_a_los_de_entorno():
    cfg = _config_sin_gate()
    cfg.odoo_url = "https://viejo.odoo.com"
    cfg.backend = "sheets"
    with patch(
        "api.secretos.leer_config_mutable",
        return_value={"odoo_url": "https://nuevo.odoo.com", "backend": "odoo"},
    ):
        cfg._aplicar_config_mutable()
    assert cfg.odoo_url == "https://nuevo.odoo.com"
    assert cfg.backend == "odoo"


def test_campos_no_presentes_en_secret_manager_no_se_tocan():
    cfg = _config_sin_gate()
    cfg.wompi_public_key = "pub_test_original"
    with patch("api.secretos.leer_config_mutable", return_value={"backend": "odoo"}):
        cfg._aplicar_config_mutable()
    assert cfg.wompi_public_key == "pub_test_original"  # no vino en el dict, intacto


def test_valores_vacios_en_secret_manager_no_pisan_el_valor_de_entorno():
    cfg = _config_sin_gate()
    cfg.odoo_db = "produccion"
    with patch("api.secretos.leer_config_mutable", return_value={"odoo_db": ""}):
        cfg._aplicar_config_mutable()
    assert cfg.odoo_db == "produccion"  # "" es falsy, no cuenta como "hay valor"


def test_secret_manager_sin_datos_no_cambia_nada():
    cfg = _config_sin_gate()
    cfg.pago = "comprobante"
    with patch("api.secretos.leer_config_mutable", return_value={}):
        cfg._aplicar_config_mutable()
    assert cfg.pago == "comprobante"


def test_falla_de_secret_manager_no_tumba_la_config():
    """Si Secret Manager no responde (red, permisos, lo que sea), Config
    sigue funcionando con lo que ya tenía de las variables de entorno — un
    fallo acá NUNCA debe impedir que la app arranque."""
    cfg = _config_sin_gate()
    cfg.wompi_events_secret = "de-entorno"
    with patch("api.secretos.leer_config_mutable", side_effect=RuntimeError("sin red")):
        cfg._aplicar_config_mutable()  # no debe lanzar
    assert cfg.wompi_events_secret == "de-entorno"


def test_import_error_si_falta_la_dependencia_tampoco_tumba_la_config():
    """Si google-cloud-secret-manager no está instalado (import falla
    adentro de secretos.py), tampoco debe romper el arranque."""
    cfg = _config_sin_gate()
    cfg.backend = "sheets"
    with patch("api.secretos.leer_config_mutable", side_effect=ImportError("no module")):
        cfg._aplicar_config_mutable()
    assert cfg.backend == "sheets"


def test_modo_simulado_nunca_llama_a_secret_manager():
    """__post_init__ real (no el bypass directo) — en modo simulado, ni se
    intenta tocar Secret Manager."""
    with patch("api.secretos.leer_config_mutable") as mock_leer:
        cfg = Config()  # MODO_SIMULADO=true viene de conftest
        assert cfg.modo_simulado is True
    mock_leer.assert_not_called()
