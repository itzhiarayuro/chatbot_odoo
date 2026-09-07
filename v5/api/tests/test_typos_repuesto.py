"""Reportado en producción: a "quiero una correo para un aveo" el bot buscó
"cuerpo" (otra palabra real) en vez de "correa" — el LLM no reparó el typo.
corregir_typos_repuesto() lo arregla aguas arriba, antes de que el modelo
vea el mensaje, sin tocar menciones reales a un correo electrónico.
"""

from ..flujo import corregir_typos_repuesto


def test_corrige_el_caso_real_reportado():
    assert corregir_typos_repuesto("quiero una correo para un aveo") == (
        "quiero una correa para un aveo"
    )


def test_corrige_con_cualquier_determinante_femenino():
    assert corregir_typos_repuesto("busco la correo del carro") == (
        "busco la correa del carro"
    )
    assert corregir_typos_repuesto("necesito esa correo urgente") == (
        "necesito esa correa urgente"
    )


def test_no_toca_una_mencion_real_de_correo_electronico():
    """"correo" en masculino (el/un/mi/tu correo) es casi siempre el email
    real — nadie dice "la correo" o "una correo" para referirse a eso."""
    assert corregir_typos_repuesto("mándame el comprobante a mi correo") == (
        "mándame el comprobante a mi correo"
    )
    assert corregir_typos_repuesto("cuál es tu correo") == "cuál es tu correo"
    assert corregir_typos_repuesto("dame el correo del vendedor") == (
        "dame el correo del vendedor"
    )


def test_vacio_o_none_no_revienta():
    assert corregir_typos_repuesto("") == ""
    assert corregir_typos_repuesto(None) is None


def test_no_toca_texto_sin_ningun_typo_conocido():
    assert corregir_typos_repuesto("necesito una balata para el aveo") == (
        "necesito una balata para el aveo"
    )
