"""Cómo se escribe el texto que sale hacia el canal del cliente.

Existe por un bug de plata: el link de pago de Wompi lleva la llave pública
`pub_test_sk...`, y Telegram, interpretando el mensaje como Markdown, se come
los guiones bajos y lo convierte en `pubtestsk...`. El cliente recibe un link
de pago ROTO. Pasó en producción con un pedido de $6,5 millones.

La salida es HTML (los workflows de n8n fijan `parse_mode: HTML` explícitamente,
no se deja al default del nodo): en HTML el guion bajo no significa nada, y lo
único que hay que escapar son `&`, `<` y `>` — que es exactamente lo que hace
`escapar_html`. El `&` importa: la URL de Wompi trae varios (`&currency=`,
`&reference=`) y sin escapar Telegram rechaza el mensaje entero.
"""

from __future__ import annotations

# Solo Telegram parsea el texto que le mandamos. WhatsApp aplica su propio
# formato del lado del cliente y no interpreta HTML, así que ahí se manda crudo.
CANALES_HTML = ("telegram",)


def escapar_html(texto: str) -> str:
    """Escapa lo mínimo que exige el parse_mode HTML de Telegram."""
    return (
        (texto or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def para_canal(texto: str, canal: str) -> str:
    """Texto listo para enviarse por `canal`."""
    if (canal or "").strip().lower() in CANALES_HTML:
        return escapar_html(texto)
    return texto or ""
