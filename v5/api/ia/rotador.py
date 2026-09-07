"""Rotación de proveedores de IA.

Este archivo existe por un motivo concreto: el 13 de agosto el bot se cayó en
una presentación porque Groq devolvió

    Bad request - please check your parameters
    Failed to call a function. Please adjust your prompt. See 'failed_generation'

y no había a dónde ir. Acá se arregla eso de tres maneras, en orden:

  1. Si el proveedor falla, se pasa al siguiente sin que el cliente lo note.
  2. Si el fallo es de *generación* (el modelo escribió mal la llamada a
     herramienta), se reintenta una vez en el mismo proveedor con una nota que
     lo corrige, antes de rotar.
  3. Si todos fallan con herramientas, se hace un último intento SIN
     herramientas. Un bot que responde de palabra es infinitamente mejor que un
     bot que dice "hubo un problema".

Todos los proveedores hablan el protocolo de OpenAI, así que agregar uno es
añadir una entrada en `CATALOGO_PROVEEDORES` (config.py). Nada más.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from enum import Enum

import httpx

from ..config import Config, ProveedorIA, obtener_config

log = logging.getLogger(__name__)


class TipoFallo(str, Enum):
    RATE_LIMIT = "rate_limit"
    TIMEOUT = "timeout"
    SERVIDOR = "servidor"
    GENERACION = "generacion_malformada"
    AUTENTICACION = "autenticacion"
    RED = "red"
    DESCONOCIDO = "desconocido"


# Cuánto castigar a un proveedor según lo que hizo mal. Un 401 no se arregla
# solo, así que se aparta mucho más tiempo que un 429.
MULTIPLICADOR_CASTIGO = {
    TipoFallo.AUTENTICACION: 30.0,
    TipoFallo.RATE_LIMIT: 1.0,
    TipoFallo.SERVIDOR: 0.5,
    TipoFallo.TIMEOUT: 0.5,
    TipoFallo.RED: 0.5,
    TipoFallo.GENERACION: 0.25,
    TipoFallo.DESCONOCIDO: 0.5,
}

NOTA_REPARACION = (
    "Aviso del sistema: tu último intento de llamar una herramienta venía mal "
    "formado. Si necesitas una herramienta, úsala por el canal de function "
    "calling con JSON válido y nada más. Si no la necesitas, responde en texto "
    "normal, sin JSON y sin describir la llamada."
)


class FalloProveedor(Exception):
    def __init__(self, proveedor: str, tipo: TipoFallo, detalle: str,
                 status: int | None = None) -> None:
        super().__init__(f"[{proveedor}/{tipo.value}] {detalle}")
        self.proveedor = proveedor
        self.tipo = tipo
        self.detalle = detalle
        self.status = status


class TodosLosProveedoresFallaron(Exception):
    def __init__(self, intentos: list[dict]) -> None:
        super().__init__("Ningún proveedor de IA respondió")
        self.intentos = intentos


@dataclass
class Salud:
    """Circuit breaker por proveedor."""

    fallos_seguidos: int = 0
    castigado_hasta: float = 0.0
    ultimo_fallo: str = ""

    def disponible(self) -> bool:
        return time.monotonic() >= self.castigado_hasta

    def registrar_exito(self) -> None:
        self.fallos_seguidos = 0
        self.castigado_hasta = 0.0
        self.ultimo_fallo = ""

    def registrar_fallo(self, tipo: TipoFallo, umbral: int, segundos: float) -> None:
        self.fallos_seguidos += 1
        self.ultimo_fallo = tipo.value
        if self.fallos_seguidos >= umbral:
            castigo = segundos * MULTIPLICADOR_CASTIGO.get(tipo, 0.5)
            self.castigado_hasta = time.monotonic() + castigo


@dataclass
class RespuestaIA:
    mensaje: dict
    proveedor: str
    modelo: str
    # `degradado` significa: contestó, pero sin poder usar herramientas.
    degradado: bool = False
    intentos: list[dict] = field(default_factory=list)


class Rotador:
    """Pide una respuesta al primer proveedor que funcione."""

    def __init__(self, config: Config | None = None,
                 proveedores: list[ProveedorIA] | None = None,
                 cliente: httpx.AsyncClient | None = None) -> None:
        self.config = config or obtener_config()
        self._proveedores = proveedores if proveedores is not None else self.config.proveedores
        self._salud: dict[str, Salud] = {p.nombre: Salud() for p in self._proveedores}
        self._cliente = cliente
        self._propio = cliente is None

    @property
    def proveedores(self) -> list[ProveedorIA]:
        return self._proveedores

    def _http(self) -> httpx.AsyncClient:
        if self._cliente is None:
            self._cliente = httpx.AsyncClient(timeout=self.config.ia_timeout_s)
        return self._cliente

    async def cerrar(self) -> None:
        if self._cliente is not None and self._propio:
            await self._cliente.aclose()
            self._cliente = None

    def estado_salud(self) -> dict[str, dict]:
        return {
            nombre: {
                "disponible": s.disponible(),
                "fallos_seguidos": s.fallos_seguidos,
                "ultimo_fallo": s.ultimo_fallo,
                "segundos_castigo_restante": max(0.0, round(s.castigado_hasta - time.monotonic(), 1)),
            }
            for nombre, s in self._salud.items()
        }

    # --- clasificación de errores --------------------------------------------
    @staticmethod
    def clasificar(status: int, cuerpo: str) -> TipoFallo:
        texto = (cuerpo or "").lower()
        if status in (401, 403):
            return TipoFallo.AUTENTICACION
        if status == 429:
            return TipoFallo.RATE_LIMIT
        if status >= 500:
            return TipoFallo.SERVIDOR
        if status == 400:
            # El fallo exacto de la demo: el modelo emitió una llamada a
            # herramienta que el parser del proveedor no pudo validar.
            senales = ("failed_generation", "failed to call a function",
                       "tool_use_failed", "tool call validation")
            if any(s in texto for s in senales):
                return TipoFallo.GENERACION
        return TipoFallo.DESCONOCIDO

    # --- una llamada a un proveedor ------------------------------------------
    async def _llamar(self, proveedor: ProveedorIA, mensajes: list[dict],
                      herramientas: list[dict] | None, *,
                      timeout: float = httpx.USE_CLIENT_DEFAULT) -> dict:
        cuerpo: dict = {
            "model": proveedor.modelo,
            "messages": mensajes,
            "temperature": self.config.ia_temperatura,
            "max_tokens": self.config.ia_max_tokens,
        }
        if herramientas:
            cuerpo["tools"] = herramientas
            cuerpo["tool_choice"] = "auto"

        try:
            respuesta = await self._http().post(
                f"{proveedor.base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {proveedor.api_key}",
                    "Content-Type": "application/json",
                },
                json=cuerpo,
                # `timeout` acota esta llamada al presupuesto que le queda a
                # `completar()` — ver el porqué en `Config.ia_presupuesto_total_s`.
                # OJO: httpx trata `timeout=None` como "sin timeout" (infinito),
                # no como "usa el del cliente" — por eso el default acá es el
                # centinela `USE_CLIENT_DEFAULT`, nunca `None`.
                timeout=timeout,
            )
        except httpx.TimeoutException as exc:
            raise FalloProveedor(proveedor.nombre, TipoFallo.TIMEOUT, str(exc)) from exc
        except httpx.HTTPError as exc:
            raise FalloProveedor(proveedor.nombre, TipoFallo.RED, str(exc)) from exc

        if respuesta.status_code >= 400:
            texto = respuesta.text[:800]
            tipo = self.clasificar(respuesta.status_code, texto)
            raise FalloProveedor(proveedor.nombre, tipo, texto, respuesta.status_code)

        datos = respuesta.json()
        opciones = datos.get("choices") or []
        if not opciones:
            raise FalloProveedor(
                proveedor.nombre, TipoFallo.DESCONOCIDO, "respuesta sin choices"
            )
        return opciones[0].get("message") or {}

    # --- el bucle de rotación -------------------------------------------------
    async def completar(self, mensajes: list[dict],
                        herramientas: list[dict] | None = None) -> RespuestaIA:
        if not self._proveedores:
            raise TodosLosProveedoresFallaron(
                [{"error": "no hay proveedores con llave configurada (revisa IA_ORDEN y las API keys)"}]
            )

        intentos: list[dict] = []
        umbral = self.config.ia_fallos_para_abrir
        castigo = self.config.ia_segundos_castigo

        # Techo de tiempo para TODA la función, no por llamada — ver el porqué
        # en `Config.ia_presupuesto_total_s`. Se corta ANTES de empezar una
        # llamada (nunca a mitad de una) y esa llamada se acota al tiempo que
        # queda, para que el peor caso real sea el presupuesto y no la suma de
        # los timeouts de cada proveedor.
        limite = time.monotonic() + self.config.ia_presupuesto_total_s

        def _agotado() -> bool:
            if time.monotonic() >= limite:
                intentos.append({"resultado": "presupuesto_agotado"})
                return True
            return False

        for proveedor in self._proveedores:
            if _agotado():
                break
            salud = self._salud.setdefault(proveedor.nombre, Salud())
            if not salud.disponible():
                intentos.append({"proveedor": proveedor.nombre, "resultado": "en_castigo"})
                continue

            # Dos pases: el normal y, si el fallo fue de generación, uno de
            # reparación en el mismo proveedor antes de rotar.
            envio = mensajes
            for pase in (0, 1):
                if _agotado():
                    break
                inicio = time.monotonic()
                restante = limite - inicio
                try:
                    mensaje = await self._llamar(
                        proveedor, envio, herramientas,
                        timeout=min(self.config.ia_timeout_s, restante),
                    )
                except FalloProveedor as fallo:
                    ms = round((time.monotonic() - inicio) * 1000)
                    salud.registrar_fallo(fallo.tipo, umbral, castigo)
                    intentos.append({
                        "proveedor": proveedor.nombre,
                        "modelo": proveedor.modelo,
                        "ms": ms,
                        "resultado": "fallo",
                        "tipo": fallo.tipo.value,
                        "status": fallo.status,
                        "detalle": fallo.detalle[:200],
                        "pase": pase,
                    })
                    log.warning("IA %s falló (%s): %s", proveedor.nombre,
                                fallo.tipo.value, fallo.detalle[:200])
                    if fallo.tipo is TipoFallo.GENERACION and pase == 0:
                        envio = list(mensajes) + [{"role": "system", "content": NOTA_REPARACION}]
                        continue
                    break

                ms = round((time.monotonic() - inicio) * 1000)
                salud.registrar_exito()
                intentos.append({
                    "proveedor": proveedor.nombre,
                    "modelo": proveedor.modelo,
                    "ms": ms,
                    "resultado": "ok",
                    "pase": pase,
                })
                return RespuestaIA(
                    mensaje=mensaje,
                    proveedor=proveedor.nombre,
                    modelo=proveedor.modelo,
                    intentos=intentos,
                )

        # Último recurso: contestar sin herramientas. El bot pierde capacidades
        # pero sigue hablando, que es lo que ve el cliente. Mismo presupuesto:
        # si ya no queda tiempo, mejor la frase de emergencia YA que un
        # intento más que igual va a llegar tarde a n8n.
        if herramientas:
            for proveedor in self._proveedores:
                if _agotado():
                    break
                inicio = time.monotonic()
                restante = limite - inicio
                try:
                    mensaje = await self._llamar(
                        proveedor, mensajes, None,
                        timeout=min(self.config.ia_timeout_s, restante),
                    )
                except FalloProveedor as fallo:
                    intentos.append({
                        "proveedor": proveedor.nombre,
                        "resultado": "fallo_sin_herramientas",
                        "tipo": fallo.tipo.value,
                    })
                    continue
                intentos.append({
                    "proveedor": proveedor.nombre,
                    "ms": round((time.monotonic() - inicio) * 1000),
                    "resultado": "ok_degradado",
                })
                log.warning("IA respondiendo en modo degradado vía %s", proveedor.nombre)
                return RespuestaIA(
                    mensaje=mensaje,
                    proveedor=proveedor.nombre,
                    modelo=proveedor.modelo,
                    degradado=True,
                    intentos=intentos,
                )

        raise TodosLosProveedoresFallaron(intentos)
