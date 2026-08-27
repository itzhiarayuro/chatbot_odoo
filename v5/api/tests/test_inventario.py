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


def test_infiere_modelos_multimarca():
    """El catálogo real es multimarca (bug reportado: 'Chevrolet Aveo' nunca
    encontraba nada porque MODELOS_VEHICULO solo tenía Hyundai/Kia — dos
    tercios del catálogo quedaban sin modelo inferido, ver
    /admin/modelos-candidatos). Nombres reales tal como aparecen en Odoo."""
    assert inferir_modelo("AMORTIGUADOR 5a PUERTA AVEO EMOTION 2010/") == "AVEO"
    assert inferir_modelo("ABRAZADERA BARRA ESTAB. CENTRO AVEO") == "AVEO"
    # Pieza multi-ajuste (aplica a 4 modelos a la vez): solo puede devolver
    # uno, y debe ser alguno de los realmente listados, no vacío.
    assert inferir_modelo("AMORTIGUADOR DEL. DER. SONIC/COBALT/ONIX/JOY (GAS)") in {
        "SONIC", "COBALT", "ONIX", "JOY",
    }
    assert inferir_modelo("ABSORBEDOR BOMPER DEL. NEW DUSTER 2021/") == "DUSTER"
    assert inferir_modelo("ANILLO EXOSTO NKR/TROOPER/LUV 2.3") in {"NKR", "TROOPER", "LUV"}
    assert inferir_modelo("AMORTIGUADOR DEL. DER. SUZUKI ALTO K10 0.8/1.1 15/2021") == "ALTO"
    assert inferir_modelo("ACOPLE CARDAN D-MAX 3.0 4X4") == "D MAX"
    assert inferir_modelo("AMORTIGUADOR 5a PUERTA TOYOTA PRADO (VENTANILLA) 2009/") == "PRADO"
    # "santafe" pegado (sin espacio) es como aparece de verdad en el catálogo,
    # no solo "santa fe" — ambas formas deben resolver al mismo modelo.
    assert inferir_modelo("AMORTIGUADOR SANTAFE 2010") == "SANTAFE"
