"""La fachada que usa el resto del código para emitir eventos.

Dos garantías, y las dos importan más que el evento en sí:

1. **Registrar un evento NUNCA rompe lo que el cliente está haciendo.** Si
   Firestore no responde, si la librería no está instalada, si el evento sale
   malformado — se traga el error y se sigue. Medir es importante; vender lo
   es más. Mismo criterio que `secretos.py`, que jamás tumba el arranque.

2. **No añade latencia al chat.** Cuando hay un event loop corriendo (el caso
   real: estamos dentro de un request de FastAPI) la escritura se agenda como
   tarea aparte y encima se ejecuta en un hilo, porque el cliente de Firestore
   es bloqueante y no debe frenar el loop.

Sin loop corriendo (tests, scripts) se escribe directo y en el acto.
"""

from __future__ import annotations

import asyncio
import logging

from .almacenes.base import AlmacenEventos
from .modelos import Atribucion, Evento, TipoEvento

log = logging.getLogger(__name__)

# Los textos libres (mensaje del cliente, respuesta del bot) se recortan antes
# de guardarse: un documento de Firestore tope en 1 MB y no hace falta el
# ensayo completo para reconstruir una conversación.
TOPE_TEXTO = 500


class RegistroEventos:
    def __init__(self, almacen: AlmacenEventos) -> None:
        self.almacen = almacen
        # Referencias fuertes a las escrituras en vuelo. `loop.create_task`
        # solo guarda una referencia DÉBIL: sin esto, el recolector de basura
        # puede llevarse la tarea antes de que termine y el evento se pierde en
        # silencio. Es el motivo por el que test_eventos.py fallaba de forma
        # intermitente (~1 de cada 5 corridas completas), y en producción
        # significa huecos sin explicación en el embudo y en la atribución de
        # ventas del panel.
        self._en_vuelo: set[asyncio.Task] = set()

    async def drenar(self, timeout: float = 5.0) -> None:
        """Espera a que terminen las escrituras en vuelo.

        Se llama al apagar el proceso: si no, las que quedaron pendientes se
        van con él y esos eventos no llegan nunca al almacén.

        Dos precauciones que no son opcionales:
        - Solo se esperan tareas de ESTE loop. El registro es un singleton de
          proceso, así que puede arrastrar tareas de un loop anterior (cada
          `TestClient` levanta el suyo); esperar una tarea de otro loop cuelga
          para siempre.
        - Con `timeout`: apagar el proceso no puede quedar bloqueado por un
          almacén que no responde. Un evento perdido es malo; un despliegue
          que no termina de apagarse es peor.
        """
        loop = asyncio.get_running_loop()
        pendientes = {
            t for t in tuple(self._en_vuelo)
            if not t.done() and t.get_loop() is loop
        }
        if not pendientes:
            return
        _, sin_terminar = await asyncio.wait(pendientes, timeout=timeout)
        if sin_terminar:
            log.warning(
                "%d evento(s) no alcanzaron a escribirse antes de apagar",
                len(sin_terminar),
            )

    @property
    def nombre(self) -> str:
        return self.almacen.nombre

    def emitir(
        self,
        tipo: TipoEvento,
        *,
        conversacion_id: str = "",
        cliente_id: str = "",
        telefono: str = "",
        canal: str = "",
        actor: str = "sistema",
        pedido_id: str = "",
        metadata: dict | None = None,
    ) -> None:
        try:
            evento = Evento(
                tipo=tipo,
                conversacion_id=conversacion_id,
                cliente_id=cliente_id,
                telefono=telefono,
                canal=canal,
                actor=actor,
                pedido_id=pedido_id,
                metadata=metadata or {},
            )
        except Exception:
            log.warning("Evento %s malformado, se descarta", tipo, exc_info=True)
            return
        self._entregar(evento)

    def emitir_de_cliente(self, tipo: TipoEvento, cliente, **extra) -> None:
        """Atajo para el caso común: casi todos los eventos salen con un
        `Cliente` a la mano y repiten los mismos cuatro campos."""
        extra.setdefault("conversacion_id", getattr(cliente, "conversacion_id", ""))
        extra.setdefault("cliente_id", getattr(cliente, "id_cliente", ""))
        extra.setdefault("telefono", getattr(cliente, "telefono", ""))
        extra.setdefault("canal", getattr(cliente, "canal", ""))
        self.emitir(tipo, **extra)

    def guardar_atribucion(self, atribucion: Atribucion) -> None:
        try:
            self.almacen.guardar_atribucion(atribucion)
        except Exception:
            log.warning(
                "No se pudo guardar la atribución del pedido %s",
                atribucion.pedido_id,
                exc_info=True,
            )

    # --- entrega --------------------------------------------------------------

    def _entregar(self, evento: Evento) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            # Sin loop: tests, demo local, scripts. Se escribe en el acto.
            self._registrar_seguro(evento)
            return
        tarea = loop.create_task(self._registrar_en_hilo(evento))
        self._en_vuelo.add(tarea)
        tarea.add_done_callback(self._en_vuelo.discard)

    async def _registrar_en_hilo(self, evento: Evento) -> None:
        await asyncio.to_thread(self._registrar_seguro, evento)

    def _registrar_seguro(self, evento: Evento) -> None:
        try:
            self.almacen.registrar(evento)
        except Exception:
            log.warning("No se pudo registrar el evento %s", evento.tipo, exc_info=True)


def recortar(texto: str | None, tope: int = TOPE_TEXTO) -> str:
    texto = (texto or "").strip()
    return texto[:tope]
