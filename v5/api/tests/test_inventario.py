"""Inferencia de modelo/año del vehículo desde el nombre del producto."""

from ..inventario import inferir_anios, inferir_modelo, inferir_vehiculo


def test_infiere_modelo_hyundai_kia():
    assert inferir_modelo("02550/ TENSOR CORREA REP. HD. ATOS/KIA") == "ATOS"
    assert inferir_modelo("PASTILLA FRENO PICANTO 2015") == "PICANTO"
    assert inferir_modelo("FILTRO ACEITE HYUNDAI SANTA FE") == "SANTA FE"
    assert inferir_modelo("KIT GRAND I10 2018") == "GRAND I10"  # gana el compuesto


def test_modelo_desconocido_queda_vacio():
    assert inferir_modelo("TORNILLO GENERICO M8") == ""
    assert inferir_modelo("") == ""


def test_infiere_anios():
    assert inferir_anios("PASTILLA PICANTO 2015") == (2015, 2015)
    assert inferir_anios("BANDA ACCENT 2012-2019") == (2012, 2019)
    assert inferir_anios("SANTA FE 2007 2013") == (2007, 2013)


def test_anios_ignora_numeros_de_parte():
    # 02550 y K2500 no son años válidos (no 19xx/20xx).
    assert inferir_anios("02550/ TENSOR CORREA REP. HD. ATOS/KIA") == (0, 0)
    assert inferir_anios("BOMBA K2500") == (0, 0)


def test_inferir_vehiculo_combinado():
    modelo, desde, hasta = inferir_vehiculo("AMORTIGUADOR TUCSON 2010-2015")
    assert modelo == "TUCSON"
    assert (desde, hasta) == (2010, 2015)
