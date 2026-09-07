"""Incidentes en Firestore. Mismo patrón que `eventos/almacenes/firestore.py`:
la librería se importa dentro de los métodos para que los tests (almacén en
memoria) no necesiten tenerla instalada, y se filtra por un solo campo en el
servidor para no exigir índices compuestos."""

from __future__ import annotations

from ...modelos import ahora
from ..modelos import EstadoIncidente, Incidente
from .base import AlmacenIncidentes

COLECCION_INCIDENTES = "vigilante_incidentes"


class AlmacenIncidentesFirestore(AlmacenIncidentes):
    nombre = "firestore"

    def __init__(self, proyecto: str) -> None:
        if not proyecto:
            raise ValueError(
                "VIGILANTE con almacén firestore necesita GOOGLE_CLOUD_PROJECT."
            )
        self._proyecto = proyecto
        self._cliente = None

    def _db(self):
        if self._cliente is None:
            from google.cloud import firestore

            self._cliente = firestore.Client(project=self._proyecto)
        return self._cliente

    def _coleccion(self):
        return self._db().collection(COLECCION_INCIDENTES)

    def upsert(self, incidente: Incidente) -> Incidente:
        from google.cloud.firestore_v1.base_query import FieldFilter

        existentes = list(
            self._coleccion()
            .where(filter=FieldFilter("clave", "==", incidente.clave))
            .where(filter=FieldFilter("estado", "==", EstadoIncidente.ABIERTO.value))
            .limit(1)
            .stream()
        )
        if existentes:
            doc = existentes[0]
            actual = Incidente(**doc.to_dict())
            actual.visto_por_ultima_vez = incidente.visto_por_ultima_vez
            actual.metadata = incidente.metadata
            actual.detalle = incidente.detalle
            doc.reference.set(actual.model_dump(mode="json"))
            return actual

        self._coleccion().document(incidente.incidente_id).set(
            incidente.model_dump(mode="json")
        )
        return incidente

    def resolver(self, incidente_id: str) -> Incidente | None:
        ref = self._coleccion().document(incidente_id)
        doc = ref.get()
        if not doc.exists:
            return None
        incidente = Incidente(**doc.to_dict())
        incidente.estado = EstadoIncidente.RESUELTO
        incidente.resuelto_en = ahora()
        ref.set(incidente.model_dump(mode="json"))
        return incidente

    def listar_abiertos(self) -> list[Incidente]:
        from google.cloud.firestore_v1.base_query import FieldFilter

        docs = (
            self._coleccion()
            .where(filter=FieldFilter("estado", "==", EstadoIncidente.ABIERTO.value))
            .limit(500)
            .stream()
        )
        incidentes = [Incidente(**d.to_dict()) for d in docs]
        incidentes.sort(key=lambda i: i.detectado_en, reverse=True)
        return incidentes

    def obtener(self, incidente_id: str) -> Incidente | None:
        doc = self._coleccion().document(incidente_id).get()
        return Incidente(**doc.to_dict()) if doc.exists else None
