"""El agente: convierte un mensaje del cliente en una respuesta y en acciones.

Dos decisiones de diseño que arreglan lo que rompió al bot v2:

1. **La memoria larga guarda solo texto.** Las llamadas a herramientas y sus
   resultados viven únicamente dentro del turno en curso. En v2, n8n guardaba
   el JSON de la llamada (`[{"name":"consultar_stock",...,"type":"tool_call"}]`)
   como si fuera algo que el asistente había *dicho*; el modelo lo leía en el
   historial, aprendía a imitarlo como texto plano, y terminaba produciendo
   llamadas malformadas. Eso es lo que significaba `failed_generation`.
   Acá eso es imposible por construcción.

2. **El estado real se reinyecta cada turno desde el backend.** El carrito, los
   pedidos y los envíos no dependen de que el modelo "se acuerde": se leen y se
   ponen en el mensaje de sistema. Si se pierde la memoria, no se pierde nada.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
from dataclasses import dataclass, field

from pydantic import ValidationError

from ..config import Config, obtener_config
from ..herramientas.registro import Herramienta
from ..herramientas.catalogo import _consultar_stock
from .consultas import resolver_consulta_catalogo
from .rotador import Rotador, TodosLosProveedoresFallaron
from .persona import frase_de_emergencia

log = logging.getLogger(__name__)

TOKEN_TELEFONO = "[PEDIR_TELEFONO]"


@dataclass
class Turno:
    role: str
    content: str


class MemoriaConversaciones:
    """Historial en memoria del proceso, por identidad de cliente.

    A propósito solo guarda texto. No es la fuente de verdad de nada: el carrito
    y los pedidos viven en el backend.
    """

    def __init__(self, turnos_max: int = 12) -> None:
        self.turnos_max = turnos_max
        self._por_identidad: dict[str, list[Turno]] = {}

    def leer(self, identidad: str) -> list[dict]:
        return [{"role": t.role, "content": t.content}
                for t in self._por_identidad.get(identidad, [])]

    def agregar(self, identidad: str, role: str, content: str) -> None:
        if not content:
            return
        hilo = self._por_identidad.setdefault(identidad, [])
        hilo.append(Turno(role=role, content=content))
        # Se poda por pares usuario/asistente para no cortar a mitad de un intercambio.
        exceso = len(hilo) - self.turnos_max * 2
        if exceso > 0:
            del hilo[:exceso]

    def reemplazar_ultima_respuesta(self, identidad: str, texto: str) -> None:
        """Deja en el historial lo que el cliente REALMENTE vio.

        Los guardarraíles de `main.py` corrigen el texto DESPUÉS de que el
        agente ya lo guardó acá. Sin esto, el modelo recuerda su propia
        alucinación y el cliente vio otra cosa: en el turno siguiente el modelo
        vuelve a redactar sobre lo que él cree que dijo, el guardarraíl vuelve
        a corregir, y el bucle no se rompe solo. Pasó en producción — el
        cliente recibió cinco veces seguidas el mismo "tuve un problema
        técnico"."""
        hilo = self._por_identidad.get(identidad)
        if not hilo or hilo[-1].role != "assistant":
            return
        if not texto:
            return
        hilo[-1].content = texto

    def aperturas_recientes(self, identidad: str, cuantas: int = 3) -> list[str]:
        """Primeras líneas de las últimas respuestas, para prohibir repetirlas."""
        salida = []
        for turno in reversed(self._por_identidad.get(identidad, [])):
            if turno.role != "assistant":
                continue
            primera = turno.content.strip().split("\n")[0].strip()
            if primera:
                salida.append(primera[:80])
            if len(salida) >= cuantas:
                break
        return salida

    def olvidar(self, identidad: str) -> None:
        self._por_identidad.pop(identidad, None)


@dataclass
class ResultadoAgente:
    texto: str = ""
    pedir_telefono: bool = False
    proveedor: str = ""
    degradado: bool = False
    # Mensajes extra que las herramientas quieren enviar (PDFs, avisos…).
    adjuntos: list = field(default_factory=list)
    herramientas_usadas: list[str] = field(default_factory=list)
    intentos_ia: list[dict] = field(default_factory=list)


class Agente:
    def __init__(self, rotador: Rotador, herramientas: list[Herramienta],
                 memoria: MemoriaConversaciones | None = None,
                 config: Config | None = None) -> None:
        self.config = config or obtener_config()
        self.rotador = rotador
        self.herramientas = {h.nombre: h for h in herramientas}
        self.memoria = memoria or MemoriaConversaciones(self.config.ia_turnos_memoria)

    # --- esquemas para el proveedor ------------------------------------------
    def _esquemas(self) -> list[dict]:
        return [h.como_esquema_openai() for h in self.herramientas.values()]

    # --- ejecución de una herramienta ----------------------------------------
    async def _ejecutar(self, nombre: str, argumentos_crudos: str, contexto) -> tuple[str, list]:
        herramienta = self.herramientas.get(nombre)
        if not herramienta:
            return (f"No existe la herramienta {nombre}.", [])

        try:
            datos = json.loads(argumentos_crudos or "{}")
        except json.JSONDecodeError as exc:
            # No se tumba la ejecución: el error vuelve al modelo para que se corrija.
            return (f"Los argumentos no eran JSON válido ({exc}). Vuelve a intentarlo.", [])

        if not isinstance(datos, dict):
            return ("Los argumentos deben ser un objeto JSON.", [])

        try:
            entrada = herramienta.esquema(**datos)
        except ValidationError as exc:
            problemas = "; ".join(
                f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()
            )
            return (f"Argumentos inválidos: {problemas}. Corrígelos y vuelve a llamarla.", [])

        try:
            salida = herramienta.ejecutar(entrada, contexto)
            if inspect.isawaitable(salida):
                salida = await salida
        except Exception as exc:  # una herramienta rota no puede tumbar el chat
            log.exception("Herramienta %s falló", nombre)
            return (f"La herramienta falló: {exc}", [])

        if isinstance(salida, tuple):
            texto, adjuntos = salida
            return (str(texto), list(adjuntos or []))
        return (str(salida), [])

    # --- el turno completo ----------------------------------------------------
    async def responder(self, identidad: str, texto_usuario: str,
                        sistema: str, contexto) -> ResultadoAgente:
        resultado = ResultadoAgente()

        stock = self.herramientas.get("consultar_stock")
        if stock and stock.ejecutar is _consultar_stock:
            try:
                entrada = await asyncio.to_thread(
                    resolver_consulta_catalogo, texto_usuario,
                    self.memoria.leer(identidad), contexto.backend,
                )
                if entrada is not None:
                    resultado.texto = await asyncio.to_thread(
                        _consultar_stock, entrada, contexto, para_cliente=True,
                    )
            except Exception:
                # Como en _ejecutar: un fallo de lectura del catálogo no
                # puede convertir todo el turno en HTTP 500.
                log.warning("No se pudo resolver la consulta directa de catálogo", exc_info=True)
            if resultado.texto:
                resultado.herramientas_usadas.append("consultar_stock")
                self.memoria.agregar(identidad, "user", texto_usuario)
                self.memoria.agregar(identidad, "assistant", resultado.texto)
                return resultado

        aperturas = self.memoria.aperturas_recientes(identidad)
        if aperturas:
            sistema += (
                "\n\nYA DIJISTE ESTO (no lo repitas, ni parecido):\n"
                + "\n".join(f"- {a}" for a in aperturas)
            )

        mensajes: list[dict] = [{"role": "system", "content": sistema}]
        mensajes += self.memoria.leer(identidad)
        mensajes.append({"role": "user", "content": texto_usuario})

        esquemas = self._esquemas()

        for _ in range(self.config.ia_max_iteraciones):
            try:
                respuesta = await self.rotador.completar(mensajes, esquemas)
            except TodosLosProveedoresFallaron as fallo:
                log.error("Ningún proveedor respondió: %s", fallo.intentos)
                resultado.texto = frase_de_emergencia()
                resultado.intentos_ia = fallo.intentos
                resultado.degradado = True
                # No se guarda en memoria: el turno no ocurrió de verdad.
                return resultado

            resultado.proveedor = respuesta.proveedor
            resultado.degradado = respuesta.degradado or resultado.degradado
            resultado.intentos_ia = respuesta.intentos

            mensaje = respuesta.mensaje or {}
            llamadas = mensaje.get("tool_calls") or []

            if not llamadas:
                resultado.texto = (mensaje.get("content") or "").strip()
                break

            # El mensaje del asistente se reenvía tal cual, con `tool_calls` en su
            # campo propio. Nunca serializado dentro de `content`.
            mensajes.append({
                "role": "assistant",
                "content": mensaje.get("content") or "",
                "tool_calls": llamadas,
            })

            for llamada in llamadas:
                funcion = llamada.get("function") or {}
                nombre = funcion.get("name") or ""
                salida, adjuntos = await self._ejecutar(
                    nombre, funcion.get("arguments") or "{}", contexto
                )
                resultado.herramientas_usadas.append(nombre)
                resultado.adjuntos.extend(adjuntos)
                mensajes.append({
                    "role": "tool",
                    "tool_call_id": llamada.get("id") or nombre,
                    "name": nombre,
                    "content": salida,
                })
        else:
            # Se agotaron las iteraciones sin una respuesta de texto.
            resultado.texto = (
                "Déjeme confirmar un dato con bodega y le escribo en un momento."
            )

        if TOKEN_TELEFONO in resultado.texto:
            resultado.pedir_telefono = True
            resultado.texto = resultado.texto.replace(TOKEN_TELEFONO, "").strip()

        if not resultado.texto:
            resultado.texto = "¿Me cuenta qué necesita?"

        self.memoria.agregar(identidad, "user", texto_usuario)
        self.memoria.agregar(identidad, "assistant", resultado.texto)
        return resultado
