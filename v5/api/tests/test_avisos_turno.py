"""Los mensajes extra de un turno (PDFs, avisos al vendedor) tienen DOS
orígenes distintos según cómo los produce cada herramienta: algunas mutan
`contexto.avisos` directamente, otras (registrar_pedido, confirmar_entrega)
los devuelven en una tupla que `Agente._ejecutar` acumula en
`resultado.adjuntos`. `main.py` solo enviaba el primero — el comprobante en
PDF de cada pedido (con el precio y el detalle) nunca le llegaba de verdad
al cliente, aunque `_registrar_pedido` lo generaba bien. `_avisos_del_turno`
es la función pura que junta ambos; este archivo prueba que ninguno de los
dos se pierde, sin tener que levantar el agente/LLM completo."""

from ..herramientas.registro import Contexto
from ..main import _avisos_del_turno
from ..modelos import Cliente, Mensaje


class _ResultadoFalso:
    """Doble mínimo de ResultadoAgente: solo lo que _avisos_del_turno usa."""

    def __init__(self, adjuntos):
        self.adjuntos = adjuntos


def _contexto(avisos=None):
    ctx = Contexto(config=None, backend=None, cliente=Cliente())
    if avisos:
        ctx.avisos.extend(avisos)
    return ctx


def test_incluye_avisos_de_contexto():
    aviso = Mensaje(canal="telegram", destino="123", tipo="texto", texto="hola vendedor")
    ctx = _contexto([aviso])
    salida = _avisos_del_turno(ctx, _ResultadoFalso([]))
    assert salida == [aviso]


def test_incluye_adjuntos_del_resultado_del_agente():
    # Caso real: el comprobante en PDF que registrar_pedido devuelve en la
    # tupla, NO mutando contexto.avisos.
    comprobante = Mensaje(
        canal="telegram", destino="123", tipo="documento", texto="Comprobante",
        archivo_b64="ZmFrZQ==", archivo_nombre="pedido.pdf",
    )
    ctx = _contexto()
    salida = _avisos_del_turno(ctx, _ResultadoFalso([comprobante]))
    assert salida == [comprobante]


def test_no_pierde_ninguno_de_los_dos_origenes():
    aviso_vendedor = Mensaje(canal="telegram", destino="1", tipo="texto", texto="nuevo pedido")
    comprobante = Mensaje(canal="telegram", destino="2", tipo="documento", texto="Comprobante")
    ctx = _contexto([aviso_vendedor])
    salida = _avisos_del_turno(ctx, _ResultadoFalso([comprobante]))
    assert salida == [aviso_vendedor, comprobante]


def test_sin_avisos_de_ningun_origen_devuelve_vacio():
    ctx = _contexto()
    assert _avisos_del_turno(ctx, _ResultadoFalso([])) == []


# --- respuesta obligatoria ----------------------------------------------------
#
# Reportado en vivo: al cliente le llegó el resumen del pedido con el total y
# "¿Se lo dejo listo?", y pegado, en el mismo turno, "Perfecto, quedamos a la
# espera de su confirmación de pago para cerrar el pedido." — texto del modelo.
# El cliente entendió que el pedido ya estaba hecho y se quedó esperando un
# link de pago que nunca llegó: el pedido ni siquiera existía, porque todavía
# no había dado el "sí". La venta se murió ahí.

from ..main import _texto_final


def test_respuesta_obligatoria_reemplaza_el_texto_del_modelo():
    ctx = _contexto()
    ctx.respuesta_obligatoria = "20 x CORREA — Total $988,182\n¿Se lo dejo listo?"
    final = _texto_final(
        "Perfecto, quedamos a la espera de su confirmación de pago.", ctx
    )
    assert final == ctx.respuesta_obligatoria
    # Lo que dijo el modelo no puede sobrevivir ni pegado al final.
    assert "espera de su confirmación" not in final


def test_sin_respuesta_obligatoria_manda_el_texto_del_modelo():
    ctx = _contexto()
    assert _texto_final("Tengo tres opciones de correa.", ctx) == (
        "Tengo tres opciones de correa."
    )


def test_respuesta_obligatoria_vacia_no_borra_la_respuesta():
    """Un `respuesta_obligatoria` vacío es el caso normal (ninguna herramienta
    la fijó). No puede dejar al cliente sin respuesta: Telegram rechaza un
    mensaje vacío y el turno se perdería."""
    ctx = _contexto()
    ctx.respuesta_obligatoria = ""
    assert _texto_final("Listo, se lo aparto.", ctx) == "Listo, se lo aparto."
