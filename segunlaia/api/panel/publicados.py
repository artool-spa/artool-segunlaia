"""Qué rubros publica el panel: la lista editable de producción.

Documento `segunlaia_rubros_publicados/vigentes` en el Firestore del proyecto.
Lo escribe solo el promotor de publicación, con su propia cuenta; el panel
solo lo lee (`datastore.viewer`):

    ids:             [str]   # category_id publicados
    version:         int     # +1 en cada cambio
    actualizado_en:  str
    actualizado_por: str
    solicitud_id:    str

**Sin documento** (antes de la primera publicación) o **sin Firestore al
arrancar**, la lista es `store.CATEGORIAS_LISTADAS`, con versión 0: el día que
esto se despliega no cambia nada.

**Copia de `SEGUNDOS_DE_CACHE`.** Un rubro publicado o despublicado aparece en
cada instancia a lo más en ese plazo (más el del universo de la app, 60 s).
Si Firestore no contesta al renovar, se sigue con la copia anterior.

**La versión va en la clave de la caché del store** (`cache._ATRIBUTOS_DEL_PIN`):
una publicación renueva todas las respuestas guardadas, también las de rubros
que ya estaban publicados (una marca que está en varios rubros puede haber
recibido filas nuevas). Nada hay que vaciar a mano.

**Un id que el panel no sabe nombrar** (su nombre en pantalla sería el propio
id) se publica igual y queda un aviso en el log. No se descarta: si el
vocabulario no se pudiera leer, todos parecerían desconocidos y el panel
dejaría de publicar todo. El promotor ya verificó que el rubro tiene datos.

El orden es el de la grilla: por nombre en pantalla.
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Iterable

log = logging.getLogger(__name__)

COLECCION = "segunlaia_rubros_publicados"
DOC_VIGENTES = "vigentes"
SEGUNDOS_DE_CACHE = 60.0


@dataclass(frozen=True)
class Publicacion:
    ids: tuple[str, ...]
    version: int


def en_orden_de_la_grilla(ids: Iterable[str],
                          nombre: Callable[[str], str | None]) -> tuple[str, ...]:
    return tuple(sorted(set(ids), key=lambda i: (nombre(i) or "", i)))


def leer_de_firestore(cliente: Any) -> Callable[[], dict | None]:
    """El documento como dict, o `None` si no existe. Un error se propaga."""
    def cargar() -> dict | None:
        snap = cliente.collection(COLECCION).document(DOC_VIGENTES).get()
        return (snap.to_dict() or {}) if snap.exists else None
    return cargar


class ListaPublicada:
    """La lista vigente, renovada a lo más cada `segundos`.

    Una sola lectura a la vez; quien llega mientras otro renueva espera ese
    instante (la lectura es de un documento). Lo que dice el documento manda,
    aunque su versión no haya subido (alguien lo editó a mano en la consola
    para despublicar): la clave de la caché lleva también la lista, no solo
    la versión."""

    def __init__(self, cargar: Callable[[], dict | None], *,
                 semilla: Callable[[], Iterable[str]],
                 nombre: Callable[[str], str | None],
                 segundos: float = SEGUNDOS_DE_CACHE,
                 reloj: Callable[[], float] = time.monotonic) -> None:
        self._cargar = cargar
        self._semilla = semilla
        self._nombre = nombre
        self._segundos = segundos
        self._reloj = reloj
        self._candado = threading.Lock()
        self._copia: Publicacion | None = None
        self._desde = float("-inf")

    def _de_semilla(self) -> Publicacion:
        return Publicacion(en_orden_de_la_grilla(self._semilla(), self._nombre), 0)

    def _de_documento(self, datos: dict) -> Publicacion:
        ids = [i for i in (datos.get("ids") or []) if isinstance(i, str) and i]
        sin_nombre = sorted(i for i in set(ids) if (self._nombre(i) or i) == i)
        if sin_nombre:
            log.warning("rubros publicados que el panel no sabe nombrar: %s", sin_nombre)
        return Publicacion(en_orden_de_la_grilla(ids, self._nombre),
                           int(datos.get("version") or 0))

    def vigente(self) -> Publicacion:
        with self._candado:
            if self._copia is not None and self._reloj() - self._desde < self._segundos:
                return self._copia
            try:
                datos = self._cargar()
                nueva = self._de_semilla() if datos is None else self._de_documento(datos)
            except Exception as e:  # noqa: BLE001 - se degrada (ver docstring)
                log.warning("rubros publicados: no se pudo leer Firestore (%s); se usa %s",
                            type(e).__name__,
                            "la copia anterior" if self._copia else "la lista del código")
                if self._copia is None:
                    self._copia = self._de_semilla()
                # Se reintenta pasado el mismo plazo, no en cada petición.
                self._desde = self._reloj()
                return self._copia
            self._copia = nueva
            self._desde = self._reloj()
            return self._copia


class ListaFija:
    """Una lista que no cambia (modo local y tests)."""

    def __init__(self, ids: Iterable[str], version: int = 0) -> None:
        self._p = Publicacion(tuple(ids), version)

    def vigente(self) -> Publicacion:
        return self._p
