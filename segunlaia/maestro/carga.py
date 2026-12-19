"""Cargar una instantánea por su id, desde Firestore o desde un fixture.

Lo usan el arranque del panel y del back-office (F4, F5), las generaciones
(F3) y los tests. La regla es una sola: **o la instantánea pedida, verificada,
o un error.** No hay versión de respaldo ni caché en disco: servir o medir con
otro universo es peor que no arrancar.

Firestore: un intento y hasta 5 reintentos ante fallas transitorias, con
esperas de 1, 2, 4, 8 y 16 s (31 s en total). Que el documento no exista no
es transitorio: falla en el acto. Tampoco se reintenta un error que no sea
de red o de disponibilidad (permisos, argumentos): reintentarlo solo
retrasaría el mismo error.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Callable, Mapping, Protocol

from segunlaia.maestro.instantanea import (
    Instantanea,
    InstantaneaAlterada,
    es_id_de_instantanea,
)

COLECCION = "segunlaia_universos"
#: Espera antes de cada reintento, en segundos.
ESPERAS = (1.0, 2.0, 4.0, 8.0, 16.0)


class InstantaneaNoDisponible(RuntimeError):
    """No se pudo leer la instantánea pedida: no existe, o la fuente no
    respondió después de los reintentos."""


class Fuente(Protocol):
    def leer(self, id_instantanea: str) -> Mapping[str, Any]: ...


def _transitorias() -> tuple[type[BaseException], ...]:
    tipos: list[type[BaseException]] = [ConnectionError, TimeoutError]
    try:
        from google.api_core import exceptions as g
    except ImportError:  # pragma: no cover - el venv y las imágenes lo traen
        return tuple(tipos)
    tipos += [g.ServiceUnavailable, g.DeadlineExceeded, g.InternalServerError,
              g.Aborted, g.ResourceExhausted, g.RetryError]
    return tuple(tipos)


class FuenteFirestore:
    """`segunlaia_universos/{id}` con el cliente que se le pase."""

    def __init__(self, cliente: Any, coleccion: str = COLECCION,
                 esperas: tuple[float, ...] = ESPERAS,
                 dormir: Callable[[float], None] = time.sleep):
        self._cliente = cliente
        self._coleccion = coleccion
        self._esperas = tuple(esperas)
        self._dormir = dormir

    def leer(self, id_instantanea: str) -> Mapping[str, Any]:
        transitorias = _transitorias()
        ultima: BaseException | None = None
        for intento in range(len(self._esperas) + 1):
            if intento:
                self._dormir(self._esperas[intento - 1])
            try:
                snap = (self._cliente.collection(self._coleccion)
                        .document(id_instantanea).get())
            except transitorias as e:
                ultima = e
                continue
            except Exception as e:  # noqa: BLE001 - no transitoria: no se reintenta
                raise InstantaneaNoDisponible(
                    f"no se pudo leer la instantánea {id_instantanea!r} "
                    f"({type(e).__name__}); no es una falla transitoria y no "
                    f"se reintenta") from e
            if not snap.exists:
                raise InstantaneaNoDisponible(
                    f"la instantánea {id_instantanea!r} no existe en "
                    f"{self._coleccion}")
            return snap.to_dict() or {}
        raise InstantaneaNoDisponible(
            f"Firestore no respondió al leer la instantánea {id_instantanea!r} "
            f"después de {len(self._esperas) + 1} intentos "
            f"({sum(self._esperas):.0f} s de espera; último error: "
            f"{type(ultima).__name__})") from ultima


class FuenteFixture:
    """`<directorio>/<id>.json`: los fixtures de tests, generados desde una
    instantánea. Se verifican igual que las de Firestore."""

    def __init__(self, directorio: Path | str):
        self._dir = Path(directorio)

    def leer(self, id_instantanea: str) -> Mapping[str, Any]:
        ruta = self._dir / f"{id_instantanea}.json"
        if not ruta.is_file():
            raise InstantaneaNoDisponible(
                f"no hay fixture de la instantánea {id_instantanea!r} en "
                f"{self._dir}")
        try:
            return json.loads(ruta.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            raise InstantaneaAlterada(
                f"el fixture {ruta.name} no es JSON válido: {e}") from e


def cargar_instantanea(id_instantanea: str, fuente: Fuente) -> Instantanea:
    """La instantánea `id_instantanea`, verificada. Levanta
    `InstantaneaNoDisponible` si no se pudo leer e `InstantaneaAlterada` si lo
    leído no es esa instantánea."""
    if not es_id_de_instantanea(id_instantanea):
        raise ValueError(
            f"{id_instantanea!r} no es un id de instantánea (i- y 12 hex)")
    return Instantanea.desde_documento(fuente.leer(id_instantanea),
                                       id_esperado=id_instantanea)


def escribir_fixture(inst: Instantanea, directorio: Path | str) -> Path:
    """Guarda la instantánea como fixture. Se formatea legible para los
    diffs; el hash se calcula sobre el JSON canónico, no sobre este texto."""
    ruta = Path(directorio) / f"{inst.id}.json"
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(inst.a_documento(), ensure_ascii=False,
                               indent=1, sort_keys=True) + "\n",
                    encoding="utf-8")
    return ruta
