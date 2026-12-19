"""Las decisiones del administrador sobre la zona cualitativa (C23), leídas
por el panel.

El back-office las escribe en Firestore, un documento por corrida, versión del
extractor y marca (`consolidar.id_de_documento`). Aquí solo se leen, por id,
y se guardan `SEGUNDOS_DE_CACHE` segundos por documento: un cambio hecho en el
back-office tarda a lo más eso en verse en el panel.

**Falla cerrado.** Si Firestore no contesta y no hay copia de ese documento,
`de()` levanta `LecturaDeDecisionesFallida` y la ruta no sirve la zona: un
ítem oculto no puede aparecer porque no se pudo preguntar si estaba oculto.
Con copia (aunque esté vencida) se sirve la copia y se reintenta en la
siguiente petición.
"""
from __future__ import annotations

import threading
import time
from typing import Any, Callable, Mapping

from segunlaia.cualitativa import consolidar

SEGUNDOS_DE_CACHE = 60.0


class LecturaDeDecisionesFallida(RuntimeError):
    """No se pudo leer el documento de decisiones y no hay copia."""


class DecisionesEnCache:
    """`de(run_id, extractor_version, brand_id)` → `{fila_id: decisión}`.

    `leer(doc_id)` devuelve el mapa `items` del documento (o `None` si el
    documento no existe) y puede lanzar; en producción es
    `leer_de_firestore(cliente)`.
    """

    def __init__(self, leer: Callable[[str], Mapping | None],
                 segundos: float = SEGUNDOS_DE_CACHE,
                 reloj: Callable[[], float] = time.monotonic) -> None:
        self._leer = leer
        self._segundos = segundos
        self._reloj = reloj
        self._candado = threading.Lock()
        self._copias: dict[str, tuple[float, dict]] = {}

    def de(self, run_id: str, extractor_version: str, brand_id: str) -> dict[str, dict]:
        doc_id = consolidar.id_de_documento(run_id, extractor_version, brand_id)
        with self._candado:
            copia = self._copias.get(doc_id)
            if copia is not None and self._reloj() - copia[0] < self._segundos:
                return dict(copia[1])
            try:
                vigentes = consolidar.decisiones_vigentes(self._leer(doc_id))
            except Exception as e:  # noqa: BLE001 - se degrada a la copia vieja
                if copia is None:
                    raise LecturaDeDecisionesFallida(type(e).__name__) from e
                return dict(copia[1])
            self._copias[doc_id] = (self._reloj(), vigentes)
            return dict(vigentes)


def leer_de_firestore(cliente: Any,
                      coleccion: str = consolidar.COLECCION_DECISIONES
                      ) -> Callable[[str], Mapping | None]:
    """Lectura por id del documento de decisiones: su mapa `items`."""
    def leer(doc_id: str) -> Mapping | None:
        snap = cliente.collection(coleccion).document(doc_id).get()
        if not snap.exists:
            return None
        return (snap.to_dict() or {}).get("items") or {}
    return leer


def sin_acceso(motivo: str) -> DecisionesEnCache:
    """Un lector que siempre falla: lo que usa el panel desplegado si no pudo
    crear el cliente de Firestore. La zona cualitativa no se sirve."""
    def leer(_doc_id: str) -> Mapping | None:
        raise LecturaDeDecisionesFallida(motivo)
    return DecisionesEnCache(leer)
