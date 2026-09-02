"""Eventos en Firestore. El almacén real de producción.

Aislado igual que `secretos.py`: es lo único que importa la librería de
Firestore, y la importa dentro de los métodos, así que los tests (que corren
con el almacén en memoria) no necesitan tener el paquete instalado.

Sobre las consultas: Firestore exige índices compuestos para combinar varios
filtros de igualdad con un rango. Para no depender de índices que hay que
crear a mano en la consola, acá se filtra en el servidor por UN campo (el que
más recorta) y el resto se afina en Python. Con los volúmenes de este canal
—unos pocos miles de eventos al día— es más que suficiente, y el panel no
consulta esto en caliente: lee los rollups diarios.
"""

from __future__ import annotations

from datetime import datetime

from ..modelos import Atribucion, Evento, TipoEvento
from .base import AlmacenEventos

COLECCION_EVENTOS = "eventos"
COLECCION_ATRIBUCIONES = "atribuciones"


class AlmacenFirestore(AlmacenEventos):
    nombre = "firestore"

    def __init__(self, proyecto: str) -> None:
        if not proyecto:
            raise ValueError(
                "EVENTOS=firestore necesita GOOGLE_CLOUD_PROJECT configurado."
            )
        self._proyecto = proyecto
        self._cliente = None

    def _db(self):
        if self._cliente is None:
            from google.cloud import firestore

            self._cliente = firestore.Client(project=self._proyecto)
        return self._cliente

    # --- escritura ------------------------------------------------------------

    def registrar(self, evento: Evento) -> None:
        doc = evento.model_dump(mode="json")
        self._db().collection(COLECCION_EVENTOS).document(evento.evento_id).set(doc)

    def guardar_atribucion(self, atribucion: Atribucion) -> None:
        doc = atribucion.model_dump(mode="json")
        (
            self._db()
            .collection(COLECCION_ATRIBUCIONES)
            .document(atribucion.atribucion_id)
            .set(doc)
        )

    # --- lectura --------------------------------------------------------------

    def _eventos_por(self, campo: str, valor: str, limite: int = 1000) -> list[Evento]:
        if not valor:
            return []
        docs = (
            self._db()
            .collection(COLECCION_EVENTOS)
            .where(filter=_igual(campo, valor))
            .limit(limite)
            .stream()
        )
        eventos = [Evento(**d.to_dict()) for d in docs]
        eventos.sort(key=lambda e: e.ocurrido_en)
        return eventos

    def listar_por_conversacion(self, conversacion_id: str) -> list[Evento]:
        return self._eventos_por("conversacion_id", conversacion_id)

    def listar_por_pedido(self, pedido_id: str) -> list[Evento]:
        return self._eventos_por("pedido_id", pedido_id)

    def consultar(
        self,
        *,
        desde: datetime | None = None,
        hasta: datetime | None = None,
        tipos: list[TipoEvento] | None = None,
        cliente_id: str = "",
        telefono: str = "",
        limite: int = 1000,
    ) -> list[Evento]:
        consulta = self._db().collection(COLECCION_EVENTOS)
        # Un solo filtro en el servidor (el más selectivo disponible); el resto
        # se afina abajo, en Python, para no exigir índices compuestos.
        if cliente_id:
            consulta = consulta.where(filter=_igual("cliente_id", cliente_id))
        elif telefono:
            consulta = consulta.where(filter=_igual("telefono", telefono))
        elif desde:
            consulta = consulta.where(filter=_mayor_igual("ocurrido_en", desde))

        eventos = [Evento(**d.to_dict()) for d in consulta.limit(limite).stream()]
        if desde:
            eventos = [e for e in eventos if e.ocurrido_en >= desde]
        if hasta:
            eventos = [e for e in eventos if e.ocurrido_en <= hasta]
        if tipos:
            permitidos = set(tipos)
            eventos = [e for e in eventos if e.tipo in permitidos]
        eventos.sort(key=lambda e: e.ocurrido_en)
        return eventos

    def listar_atribuciones(
        self,
        *,
        desde: datetime | None = None,
        hasta: datetime | None = None,
        limite: int = 1000,
    ) -> list[Atribucion]:
        consulta = self._db().collection(COLECCION_ATRIBUCIONES)
        if desde:
            consulta = consulta.where(filter=_mayor_igual("creada_en", desde))
        atribuciones = [Atribucion(**d.to_dict()) for d in consulta.limit(limite).stream()]
        if hasta:
            atribuciones = [a for a in atribuciones if a.creada_en <= hasta]
        atribuciones.sort(key=lambda a: a.creada_en)
        return atribuciones

    def listar_atribuciones_por_pedido(self, pedido_id: str) -> list[Atribucion]:
        if not pedido_id:
            return []
        docs = (
            self._db()
            .collection(COLECCION_ATRIBUCIONES)
            .where(filter=_igual("pedido_id", pedido_id))
            .stream()
        )
        return [Atribucion(**d.to_dict()) for d in docs]


def _igual(campo: str, valor):
    from google.cloud.firestore_v1.base_query import FieldFilter

    return FieldFilter(campo, "==", valor)


def _mayor_igual(campo: str, valor):
    from google.cloud.firestore_v1.base_query import FieldFilter

    return FieldFilter(campo, ">=", _serializar(valor))


def _serializar(valor):
    """Las fechas se guardan como ISO 8601 (`model_dump(mode="json")`), así que
    los rangos hay que compararlos contra el mismo formato de texto — que para
    ISO 8601 ordena igual que cronológicamente."""
    return valor.isoformat() if isinstance(valor, datetime) else valor
