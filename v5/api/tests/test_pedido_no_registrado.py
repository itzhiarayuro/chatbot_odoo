"""Backstop determinista: si el modelo alucina "pedido registrado/apartado"
sin que la herramienta haya corrido de verdad, la respuesta se corrige.

Bug reportado en producción: cuando todos los proveedores de IA gratuitos
están rate-limited, el rotador cae a "modo degradado" (sin function calling,
ver rotador.py). Ahí el modelo escupió texto tipo
"[REGISTRAR_PEDIDO]{...}¡Listo! He apartado la bujía..." sin llamar la
herramienta de verdad — /admin/pedidos mostró cero pedidos para ese cliente.
Un registrar_pedido real SIEMPRE produce un aviso tipo "documento" (el
comprobante en PDF); si no lo hay, el texto se corrige."""

from ..main import _corregir_pedido_no_registrado
from ..modelos import Mensaje


def _aviso_documento() -> Mensaje:
    return Mensaje(destino="123", tipo="documento", texto="comprobante")


def _aviso_texto() -> Mensaje:
    return Mensaje(destino="123", tipo="texto", texto="algo")


def test_corrige_confirmacion_de_pedido_sin_documento_real():
    texto = "¡Listo! He apartado la bujía para su Picanto."
    corregido = _corregir_pedido_no_registrado(texto, avisos=[])
    assert corregido != texto
    assert "problema técnico" in corregido


def test_no_toca_el_texto_si_si_hubo_documento_real():
    texto = "¡Listo! He apartado la bujía para su Picanto."
    corregido = _corregir_pedido_no_registrado(texto, avisos=[_aviso_documento()])
    assert corregido == texto


def test_no_toca_texto_que_no_habla_de_pedido_confirmado():
    texto = "¿Qué repuesto necesita para su vehículo?"
    corregido = _corregir_pedido_no_registrado(texto, avisos=[])
    assert corregido == texto


def test_aviso_de_solo_texto_no_cuenta_como_documento_real():
    """Un aviso tipo "texto" (ej. notificación al vendedor) no es prueba de
    que el pedido se haya registrado — solo un aviso "documento" lo es."""
    texto = "Pedido registrado, le envié el comprobante."
    corregido = _corregir_pedido_no_registrado(texto, avisos=[_aviso_texto()])
    assert corregido != texto


def test_corrige_confirmando_en_presente_sin_haber_llamado_la_herramienta():
    """Bug real reportado tras el candado de confirmación de dos pasos: el
    cliente dijo "sí" a un resumen ya mostrado y el modelo respondió "Sí,
    confirmo. Registrando el pedido ahora." sin volver a llamar a
    registrar_pedido — el cliente se quedó esperando el comprobante/link que
    nunca llegó, creyendo que ya estaba listo."""
    texto = "Sí, confirmo. Registrando el pedido ahora."
    corregido = _corregir_pedido_no_registrado(texto, avisos=[])
    assert corregido != texto
    assert "problema técnico" in corregido


def test_corrige_vamos_a_registrar_sin_documento():
    texto = "Sí, confirmo. Vamos a registrar el pedido."
    corregido = _corregir_pedido_no_registrado(texto, avisos=[])
    assert corregido != texto
