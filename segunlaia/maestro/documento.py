"""Los documentos del maestro vivo ↔ las filas de una instantánea.

`segunlaia_marcas/{brand_id}` y `segunlaia_categorias/{category_id}` guardan
el maestro editable. Una instantánea
lleva filas con la forma de los YAML de hoy. Este módulo traduce en las dos
direcciones y nada más: no lee ni escribe Firestore.

Lo que NO pasa a la instantánea:

* `nombre_visible`: solo presentación; no entra al matcher ni a la huella.
* `estado`, `fusionada_en`: una marca o categoría retirada no está en el
  universo; las activas no necesitan el campo.
* `revision`, `cambiado_por`, `cambiado_en`: auditoría, no contenido.

Orden: las categorías van por `orden`; las marcas, por `brand_id` (el
maestro no tiene un orden propio de marcas).
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping

from segunlaia.config import Brand, Category
from segunlaia.maestro.instantanea import (
    CAMPOS_DE_CATEGORIA,
    fila_de_categoria,
    fila_de_marca,
)

ACTIVA = "activa"
RETIRADA = "retirada"
ESTADOS = (ACTIVA, RETIRADA)

#: Campos de una marca que viajan a la instantánea (nombre del documento →
#: nombre de la fila).
_MARCA_A_FILA = (
    ("brand_id", "brand_id"), ("nombre", "name"), ("aliases", "aliases"),
    ("category_ids", "category_ids"), ("segmento", "segmento"),
    ("riesgo_matching", "riesgo_matching"), ("marca_madre", "marca_madre"),
)


#: Campos de una marca que viajan a la instantánea solo si el documento los
#: trae con valor: los documentos sembrados antes de que existieran no los
#: tienen, y eso no los vuelve inválidos.
_MARCA_A_FILA_OPCIONALES = (("tipo_entidad", "tipo_entidad"),)


class DocumentoInvalido(ValueError):
    """Un documento del maestro sin un campo obligatorio o con un estado
    desconocido."""


def documento_de_marca(b: Brand) -> dict:
    """El documento de una marca para sembrar el maestro. Sin auditoría: la
    pone quien escribe. `grupo` no se migra."""
    fila = fila_de_marca(b)
    doc = {d: fila[f] for d, f in _MARCA_A_FILA}
    doc.update({d: fila[f] for d, f in _MARCA_A_FILA_OPCIONALES if f in fila})
    doc.update(estado=ACTIVA, fusionada_en=None, nombre_visible=None)
    return doc


def documento_de_categoria(c: Category, orden: int) -> dict:
    doc = fila_de_categoria(c)
    if c.especial is None:
        doc.setdefault("especial", None)
    doc.update(orden=orden, estado=ACTIVA)
    return doc


def _estado(doc: Mapping[str, Any], cual: str) -> str:
    estado = doc.get("estado")
    if estado not in ESTADOS:
        raise DocumentoInvalido(
            f"{cual} {doc.get('brand_id') or doc.get('category_id') or '?'!r}: "
            f"estado desconocido {estado!r} (esperado uno de {ESTADOS})")
    return estado


def fila_de_documento_de_marca(doc: Mapping[str, Any]) -> dict:
    faltan = [d for d, _ in _MARCA_A_FILA if d not in doc]
    if faltan:
        raise DocumentoInvalido(
            f"marca {doc.get('brand_id', '?')!r}: faltan campos {faltan}")
    fila = {f: (list(doc[d]) if isinstance(doc[d], (list, tuple)) else doc[d])
            for d, f in _MARCA_A_FILA}
    fila.update({f: doc[d] for d, f in _MARCA_A_FILA_OPCIONALES if doc.get(d)})
    return fila


def fila_de_documento_de_categoria(doc: Mapping[str, Any]) -> dict:
    if doc.get("especial") is not None:
        return {"category_id": doc.get("category_id"), "name": doc.get("name"),
                "especial": doc["especial"]}
    faltan = [k for k in CAMPOS_DE_CATEGORIA if k not in doc]
    if faltan:
        raise DocumentoInvalido(
            f"categoría {doc.get('category_id', '?')!r}: faltan campos {faltan}")
    fila = {k: doc[k] for k in CAMPOS_DE_CATEGORIA}
    fila["reactivos_omitidos"] = list(doc["reactivos_omitidos"] or [])
    return fila


def filas_del_maestro(marcas: Iterable[Mapping[str, Any]],
                      categorias: Iterable[Mapping[str, Any]],
                      ) -> tuple[list[dict], list[dict]]:
    """Las filas de la instantánea que sale del maestro: solo lo activo,
    categorías por `orden` y marcas por `brand_id`."""
    cats = [c for c in categorias if _estado(c, "categoría") == ACTIVA]
    sin_orden = [c.get("category_id") for c in cats
                 if not isinstance(c.get("orden"), int)]
    if sin_orden:
        raise DocumentoInvalido(f"categorías sin `orden` entero: {sin_orden}")
    cats.sort(key=lambda c: (c["orden"], c.get("category_id", "")))
    ms = [m for m in marcas if _estado(m, "marca") == ACTIVA]
    ms.sort(key=lambda m: m.get("brand_id", ""))
    return ([fila_de_documento_de_marca(m) for m in ms],
            [fila_de_documento_de_categoria(c) for c in cats])
