"""Pago por Wompi (Nequi + PSE + Bancolombia en una sola pasarela).

Dos operaciones:
  generar_link()      arma la URL de Web Checkout con la firma de integridad,
                       para que el cliente pague sin salir del chat.
  validar_evento()     verifica que un webhook entrante venga realmente de
                       Wompi (checksum SHA256), antes de creerle el monto.

Ambas fórmulas de firma son las que documenta Wompi:
  integridad: SHA256(reference + amount_in_cents + currency + secreto)
  evento:     SHA256(valores de signature.properties, en orden, + timestamp
              + secreto de eventos)
No se inventa nada acá — es literal lo que exige su documentación, para que
el checkout y la validación del webhook no se rechacen entre sí.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from urllib.parse import urlencode

from ..config import Config


def _sha256(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def firma_integridad(reference: str, amount_in_cents: int, currency: str,
                     secreto: str) -> str:
    return _sha256(f"{reference}{amount_in_cents}{currency}{secreto}")


def generar_link(config: Config, pedido_id: str, total: float,
                 redirect_url: str = "") -> str:
    """URL de Web Checkout de Wompi para pagar un pedido de una sola vez.

    `pedido_id` se manda tal cual como `reference`: es la misma referencia que
    después llega en el webhook, y es con la que se ubica el pedido.
    """
    amount_in_cents = round(total * 100)
    currency = "COP"
    firma = firma_integridad(
        pedido_id, amount_in_cents, currency, config.wompi_integrity_secret
    )
    parametros = {
        "public-key": config.wompi_public_key,
        "currency": currency,
        "amount-in-cents": amount_in_cents,
        "reference": pedido_id,
        "signature:integrity": firma,
    }
    if redirect_url:
        parametros["redirect-url"] = redirect_url
    return f"{config.wompi_checkout_url}?{urlencode(parametros)}"


@dataclass
class EventoWompi:
    valido: bool
    aprobado: bool
    referencia: str
    monto_centavos: int
    transaccion_id: str


def validar_evento(config: Config, cuerpo: dict) -> EventoWompi:
    """Verifica el checksum del webhook y extrae el estado del pago.

    Si el checksum no coincide, `valido=False` y el llamador debe descartar
    el evento sin tocar ningún pedido — puede ser un tercero simulando a Wompi.
    """
    transaccion = ((cuerpo.get("data") or {}).get("transaction")) or {}

    # Falla-cerrado: sin secreto de eventos no se puede verificar NADA, así que
    # todo evento se descarta. Si no, el checksum se calcularía contra secreto
    # vacío y sería forjable con datos públicos → pagos falsos.
    if not config.wompi_events_secret:
        return EventoWompi(
            valido=False, aprobado=False,
            referencia=str(transaccion.get("reference") or ""),
            monto_centavos=int(transaccion.get("amount_in_cents") or 0),
            transaccion_id=str(transaccion.get("id") or ""),
        )

    firma = cuerpo.get("signature") or {}
    propiedades: list[str] = firma.get("properties") or []
    checksum_recibido = str(firma.get("checksum") or "").lower()
    timestamp = cuerpo.get("timestamp")

    valores = []
    for ruta in propiedades:
        # Wompi manda rutas tipo "transaction.id", "transaction.status".
        nodo = cuerpo.get("data") or {}
        for parte in ruta.split("."):
            nodo = nodo.get(parte, "") if isinstance(nodo, dict) else ""
        valores.append(str(nodo))

    cadena = "".join(valores) + str(timestamp) + config.wompi_events_secret
    checksum_calculado = _sha256(cadena)

    valido = bool(checksum_recibido) and checksum_calculado == checksum_recibido
    estado = str(transaccion.get("status") or "")

    return EventoWompi(
        valido=valido,
        aprobado=valido and estado == "APPROVED",
        referencia=str(transaccion.get("reference") or ""),
        monto_centavos=int(transaccion.get("amount_in_cents") or 0),
        transaccion_id=str(transaccion.get("id") or ""),
    )
