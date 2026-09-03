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
import hmac
import logging
from dataclasses import dataclass
from urllib.parse import urlencode
from uuid import uuid4

from ..config import Config

log = logging.getLogger(__name__)


# Campos que la firma de Wompi TIENE que cubrir para que el evento se acepte.
# `transaction.id` es además el `evento_id` con el que se deduplica el abono.
_PROPIEDADES_EXIGIDAS = frozenset({
    "transaction.id",
    "transaction.status",
    "transaction.amount_in_cents",
})


def _sha256(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


# Wompi exige que una `reference` jamás se reutilice — para siempre, en toda
# la vida de la cuenta. `pedido_id` (PED-000001, PED-000002…) en cambio es
# secuencial y se reinicia con cualquier reset de demo
# (`/admin/reiniciar-conversaciones`) o con el backend en memoria. Sin esto,
# el primer pedido después de un reset choca con un intento de pago viejo
# que usó ese mismo pedido_id — bug real reportado: "la referencia ya ha
# sido usada" en el primer pedido de una demo nueva.
#
# `_MARCA_SUFIJO` nunca puede aparecer al inicio de un pedido_id real (que
# siempre termina en dígitos, ver `Backend.siguiente_consecutivo`), así que
# sirve para distinguir sin ambigüedad una referencia CON sufijo de una
# generada antes de este fix (sin sufijo, el pedido_id tal cual).
_MARCA_SUFIJO = "x"


def referencia_unica(pedido_id: str) -> str:
    """Referencia de checkout para Wompi: reconocible (conserva el pedido_id)
    pero distinta en cada intento de pago, para que un reset de demo o un
    reenvío de link nunca choquen con una referencia ya usada."""
    return f"{pedido_id}-{_MARCA_SUFIJO}{uuid4().hex[:10]}"


def pedido_id_desde_referencia(referencia: str) -> str:
    """Inversa de `referencia_unica`. Con una referencia de antes de este fix
    (sin sufijo) devuelve la referencia tal cual — ya era el pedido_id."""
    base, separador, sufijo = referencia.rpartition("-")
    if separador and sufijo.startswith(_MARCA_SUFIJO):
        return base
    return referencia


def firma_integridad(reference: str, amount_in_cents: int, currency: str,
                     secreto: str) -> str:
    return _sha256(f"{reference}{amount_in_cents}{currency}{secreto}")


def generar_link(config: Config, referencia: str, total: float,
                 redirect_url: str = "") -> str:
    """URL de Web Checkout de Wompi para pagar un pedido de una sola vez.

    `referencia` se manda tal cual como `reference` de Wompi — debe venir de
    `referencia_unica()`, nunca ser el `pedido_id` a secas: Wompi no deja
    reutilizar una `reference` jamás, y `pedido_id` se reinicia con cada
    reset de demo. El webhook recupera el pedido real con
    `pedido_id_desde_referencia()`.
    """
    amount_in_cents = round(total * 100)
    currency = "COP"
    firma = firma_integridad(
        referencia, amount_in_cents, currency, config.wompi_integrity_secret
    )
    parametros = {
        "public-key": config.wompi_public_key,
        "currency": currency,
        "amount-in-cents": amount_in_cents,
        "reference": referencia,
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

    # La lista de propiedades firmadas viene en el PROPIO cuerpo, así que quien
    # lo controla elige qué queda cubierto por la firma. Sin esta comprobación,
    # `properties: []` firmaba la cadena vacía y dejaba `reference` y
    # `amount_in_cents` —los dos campos con los que se decide a qué pedido se
    # le acredita cuánto— completamente libres. Se exige que el monto y el
    # estado estén firmados; si no, el evento no vale.
    faltantes = _PROPIEDADES_EXIGIDAS - set(propiedades)
    if faltantes:
        # Se registra la lista COMPLETA que llegó: si algún día Wompi cambia
        # qué firma, este log dice exactamente qué ajustar en
        # _PROPIEDADES_EXIGIDAS en vez de dejar los pagos cayéndose a ciegas.
        log.error(
            "Webhook de Wompi rechazado: la firma no cubre %s. properties recibidas: %s",
            sorted(faltantes), propiedades,
        )
        return EventoWompi(
            valido=False, aprobado=False,
            referencia=str(transaccion.get("reference") or ""),
            monto_centavos=int(transaccion.get("amount_in_cents") or 0),
            transaccion_id=str(transaccion.get("id") or ""),
        )

    valores = []
    for ruta in propiedades:
        # Wompi manda rutas tipo "transaction.id", "transaction.status".
        nodo = cuerpo.get("data") or {}
        for parte in ruta.split("."):
            nodo = nodo.get(parte, "") if isinstance(nodo, dict) else ""
        valores.append(str(nodo))

    cadena = "".join(valores) + str(timestamp) + config.wompi_events_secret
    checksum_calculado = _sha256(cadena)

    # Comparación en tiempo constante, igual que _verificar_token en main.py.
    valido = bool(checksum_recibido) and hmac.compare_digest(
        checksum_calculado, checksum_recibido
    )
    estado = str(transaccion.get("status") or "")

    return EventoWompi(
        valido=valido,
        aprobado=valido and estado == "APPROVED",
        referencia=str(transaccion.get("reference") or ""),
        monto_centavos=int(transaccion.get("amount_in_cents") or 0),
        transaccion_id=str(transaccion.get("id") or ""),
    )
