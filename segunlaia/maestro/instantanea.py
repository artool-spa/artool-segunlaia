"""La instantánea del universo: marcas y categorías congeladas, que se
verifican a sí mismas.

Una instantánea es lo que lee una generación de menciones y lo que sirve el
panel para su pin. Su identidad es su contenido:

    id             'i-' + los 12 primeros hex del sha256 del JSON canónico
    contenido_sha  el sha256 completo
    huella         'u-…' = `huella_universo(marcas)`, la misma que viaja en
                   `matcher_version` (C10)

El JSON canónico cubre `formato`, `marcas` y `categorias`, en el orden en que
vienen (el orden de las marcas y de las categorías es parte del contenido: la
categoría principal de una marca depende del orden de sus `category_ids`).
Los metadatos (quién la congeló, cuándo, la etiqueta) no entran: dos
congelados del mismo contenido son la misma instantánea.

Las filas tienen la forma de las de los YAML de hoy, y se vuelven `Brand` y
`Category` con `parse_alpha_brands` y `parse_alpha_categories`: corren las
mismas validaciones de C9 que al cargar los YAML.

Varias instantáneas pueden compartir la huella: si solo cambia la gramática
de una categoría, cambian las preguntas y no el matcher.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

from segunlaia.config import (
    Brand,
    Category,
    parse_alpha_brands,
    parse_alpha_categories,
)
from segunlaia.universo_version import huella_universo

#: Versión de la forma de las filas. Cambiarla cambia todos los ids.
FORMATO = 1
PREFIJO = "i"
LARGO_ID = 12
_RE_ID = re.compile(rf"^{PREFIJO}-[0-9a-f]{{{LARGO_ID}}}$")

#: Campos de la fila de una categoría preguntable, en el orden del YAML.
CAMPOS_DE_CATEGORIA = (
    "category_id", "name", "tipo_consumo", "sujeto", "verbo_consumo",
    "clausula_comparacion", "regulador", "phrase_plural_art",
    "phrase_singular_indef", "phrase_singular_def", "phrase_plural_simple",
    "reactivos_omitidos",
)


class InstantaneaAlterada(ValueError):
    """El contenido no da el id, el `contenido_sha` o la huella declarados,
    o sus filas no pasan las validaciones de C9. No se usa: servir o medir
    con ella sería hacerlo con un universo que nadie congeló."""


def es_id_de_instantanea(texto: str) -> bool:
    return isinstance(texto, str) and bool(_RE_ID.match(texto))


def fila_de_marca(b: Brand) -> dict:
    """La fila de una marca, con la forma de `brands.alpha.yaml`. Siempre
    `category_ids` (la lista, en el orden del modelo: la principal primero).
    `grupo` va solo si existe: hoy es dato histórico. `tipo_entidad` va
    solo si está declarado: decide el texto de la pregunta financiera, así
    que es contenido, pero una instantánea congelada antes del campo tiene
    que seguir dando su mismo id."""
    fila: dict[str, Any] = {
        "brand_id": b.brand_id,
        "name": b.name,
        "aliases": list(b.aliases),
        "category_ids": list(b.category_ids),
        "segmento": b.segmento,
        "riesgo_matching": b.riesgo_matching,
        "marca_madre": b.marca_madre,
    }
    if b.tipo_entidad:
        fila["tipo_entidad"] = b.tipo_entidad
    if b.grupo is not None:
        fila["grupo"] = b.grupo
    return fila


def fila_de_categoria(c: Category) -> dict:
    """La fila de una categoría, con la forma de `categories.alpha.yaml`. La
    especial («Grupos o Holdings») lleva solo `category_id`, `name` y
    `especial`, como en el YAML."""
    if c.especial is not None:
        return {"category_id": c.category_id, "name": c.name,
                "especial": c.especial}
    fila = {k: getattr(c, k) for k in CAMPOS_DE_CATEGORIA}
    fila["reactivos_omitidos"] = list(c.reactivos_omitidos)
    return fila


def json_canonico(marcas: Sequence[Mapping], categorias: Sequence[Mapping],
                  formato: int = FORMATO) -> str:
    """El texto sobre el que se calcula el hash: claves ordenadas, sin
    espacios, UTF-8 sin escapar. El orden de las listas se respeta."""
    return json.dumps(
        {"formato": formato, "marcas": list(marcas),
         "categorias": list(categorias)},
        ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Instantanea:
    id: str
    contenido_sha: str
    huella: str
    marcas: tuple[Brand, ...]
    categorias: tuple[Category, ...]
    filas_marcas: tuple[dict, ...] = field(repr=False, default=())
    filas_categorias: tuple[dict, ...] = field(repr=False, default=())
    metadatos: Mapping[str, Any] = field(default_factory=dict)

    @classmethod
    def desde_universo(cls, marcas: Iterable[Brand],
                       categorias: Iterable[Category],
                       metadatos: Mapping[str, Any] | None = None,
                       ) -> "Instantanea":
        """Congela un universo ya cargado. Las filas se vuelven a parsear y
        tienen que dar exactamente las mismas marcas y categorías: si no, la
        instantánea no reproduciría lo que se le pasó."""
        marcas, categorias = list(marcas), list(categorias)
        fm = [fila_de_marca(b) for b in marcas]
        fc = [fila_de_categoria(c) for c in categorias]
        inst = cls._armar(fm, fc, FORMATO, dict(metadatos or {}))
        if list(inst.marcas) != marcas or list(inst.categorias) != categorias:
            raise InstantaneaAlterada(
                "las filas de la instantánea no reconstruyen el universo que "
                "se quiso congelar; no se congela")
        return inst

    @classmethod
    def desde_filas(cls, marcas: Sequence[Mapping],
                    categorias: Sequence[Mapping],
                    metadatos: Mapping[str, Any] | None = None,
                    ) -> "Instantanea":
        """Congela filas con la forma de los YAML (las del maestro, F2)."""
        return cls._armar([dict(f) for f in marcas],
                          [dict(f) for f in categorias], FORMATO,
                          dict(metadatos or {}))

    @classmethod
    def desde_documento(cls, doc: Mapping[str, Any],
                        id_esperado: str | None = None) -> "Instantanea":
        """Reconstruye y VERIFICA una instantánea guardada (Firestore o
        fixture). Levanta `InstantaneaAlterada` si el contenido no da el id,
        el `contenido_sha` o la huella que declara, o si sus filas no pasan
        las validaciones."""
        if not isinstance(doc, Mapping):
            raise InstantaneaAlterada("la instantánea no es un documento")
        faltan = [k for k in ("id", "contenido_sha", "huella", "formato",
                              "marcas", "categorias") if k not in doc]
        if faltan:
            raise InstantaneaAlterada(
                f"a la instantánea {doc.get('id', '?')!r} le faltan {faltan}")
        meta = {k: v for k, v in doc.items()
                if k not in ("id", "contenido_sha", "huella", "formato",
                             "marcas", "categorias")}
        inst = cls._armar(list(doc["marcas"]), list(doc["categorias"]),
                          doc["formato"], meta)
        declarado = {"id": doc["id"], "contenido_sha": doc["contenido_sha"],
                     "huella": doc["huella"]}
        calculado = {"id": inst.id, "contenido_sha": inst.contenido_sha,
                     "huella": inst.huella}
        if id_esperado is not None:
            declarado["id pedido"] = id_esperado
            calculado["id pedido"] = inst.id
        distintos = {k: (declarado[k], calculado[k]) for k in declarado
                     if declarado[k] != calculado[k]}
        if distintos:
            detalle = "; ".join(f"{k}: declara {a!r}, el contenido da {b!r}"
                                for k, (a, b) in distintos.items())
            raise InstantaneaAlterada(
                f"la instantánea {doc['id']!r} no se verifica ({detalle}). "
                f"El contenido cambió después de congelarla o no es la "
                f"pedida; no se usa.")
        return inst

    @classmethod
    def _armar(cls, fm: list[dict], fc: list[dict], formato: Any,
               meta: dict) -> "Instantanea":
        if formato != FORMATO:
            raise InstantaneaAlterada(
                f"formato de instantánea desconocido: {formato!r} (este código "
                f"lee {FORMATO})")
        texto = json_canonico(fm, fc, formato)
        sha = _sha(texto)
        try:
            categorias = parse_alpha_categories(fc)
            marcas = parse_alpha_brands(fm, categorias)
        except (ValueError, KeyError, TypeError) as e:
            raise InstantaneaAlterada(
                f"las filas de la instantánea no pasan las validaciones del "
                f"universo: {e}") from e
        return cls(
            id=f"{PREFIJO}-{sha[:LARGO_ID]}", contenido_sha=sha,
            huella=huella_universo(marcas), marcas=tuple(marcas),
            categorias=tuple(categorias), filas_marcas=tuple(fm),
            filas_categorias=tuple(fc), metadatos=meta)

    def universo(self) -> tuple[list[Brand], list[Category]]:
        """Marcas y categorías, como `cargar_universo` de hoy."""
        return list(self.marcas), list(self.categorias)

    def a_documento(self) -> dict:
        """El documento que se guarda en `segunlaia_universos/{id}` o en un
        fixture. Los metadatos van al lado, fuera del hash."""
        return {**dict(self.metadatos), "id": self.id,
                "contenido_sha": self.contenido_sha, "huella": self.huella,
                "formato": FORMATO, "marcas": [dict(f) for f in self.filas_marcas],
                "categorias": [dict(f) for f in self.filas_categorias]}
