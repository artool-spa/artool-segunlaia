"""La huella del universo de marcas: qué inventario de alias produjo una fila.

POR QUÉ EXISTE. `matcher_version` (C10) identifica el CÓDIGO del matcher:
`alias-v3` → `r1_refinada=False`, `alias-v4` → `r1_refinada=True`. El
inventario de alias NO está adentro. Es un input, vive en
`data/brands.alpha.yaml`, y cambia por su cuenta — D33 le agregó 53 alias el
2026-10-01 sin que el rótulo se enterara.

El daño es silencioso, que es lo que lo hace caro: el repoblado retoma por
anti-join contra `menciones` filtrado por `matcher_version`. Con `alias-v4`
ya escrito sobre 46.626 respuestas, un repoblado posterior a D33 salta casi
todas y escribe las pocas que faltan con el YAML nuevo, **bajo el mismo
rótulo**. La tabla queda impecable y con dos inventarios mezclados adentro.

Por eso la identidad de una fila de `menciones` es el PAR
`(matcher_version, universo_version)`: el primero dice qué código corrió, el
segundo sobre qué inventario. Cada uno significa una sola cosa.

CONTENIDO, NO BYTES. La huella se calcula sobre las marcas YA PARSEADAS, no
sobre el archivo. Un comentario nuevo, un reordenamiento o un cambio de
comillas no mueven la huella: no cambian lo que el matcher ve. Hashear el
archivo crudo obligaría a repoblar 140.000 filas por reformatear el YAML.

NADIE TIENE QUE ACORDARSE DE SUBIRLA. Es la razón de no usar un campo
`version:` escrito a mano adentro del YAML. Un número que depende de que
alguien lo incremente envejece en silencio — es el mismo modo de falla que
dejó a C9 diciendo "4 registros" tres semanas después de que fueran tres, y
el que acaba de dejar a `alias-v4` significando dos cosas distintas. La
huella no se puede olvidar porque no se escribe.

QUÉ ENTRA Y POR QUÉ. Entra todo lo que puede cambiar lo que el matcher
produce:

    brand_id          la identidad de la fila que se escribe
    name              el matcher arma el patrón con él
    aliases           idem (ordenados: el matcher los ordena por largo en
                      runtime, así que el orden del YAML no es semántico)
    category_id       Visibilidad solo cuenta marcas de la categoría de la
                      respuesta; mover una marca de categoría cambia el conteo
    categorias_extra  idem: una marca puede estar en varias categorías
                     ; entran junto con `category_id` como UNA
                      lista ordenada (ver abajo)
    riesgo_matching   cambió en D33 (biobiochile, la-segunda → alto)
    marca_madre       el alias del holding se acredita a la madre: el
                      matcher la va a leer en el cambio único. Entra desde ya
                      (la asimetría de abajo), solo cuando no es nula

SERIALIZACIÓN DE LAS CATEGORÍAS. Una marca con UNA categoría se serializa
`"category_id": "<id>"`, exactamente como antes de las marcas multicategoría: un universo sin
marcas multicategoría ni madres conserva la huella que tenía (`u-5c8d9a914c33`
al introducir el modelo, fijado por test). Con DOS o más, el valor es la
lista ORDENADA alfabéticamente: `"category_id": ["a", "b"]`. El orden del
YAML no es información para el matcher, así que no mueve la huella. La
`marca_madre` entra como clave `"marca_madre"` solo si la marca tiene madre,
por la misma razón: una marca sin madre se ve igual que antes.

Quedan FUERA `segmento` y `grupo`: son metadata de reporte y cambian por
razones que no tocan el matching.

**La asimetría manda el criterio.** Incluir un campo de más cuesta un
repoblado innecesario; incluir uno de menos corrompe la tabla en silencio y
nadie se entera. Ante la duda, entra. Si el matcher empieza a leer un campo
nuevo, agregarlo acá es obligatorio y el test de abajo lo fija.
"""
from __future__ import annotations

import hashlib
import json
from typing import Iterable

#: Campos del universo que pueden cambiar lo que el matcher produce.
CAMPOS_SEMANTICOS = ("brand_id", "name", "aliases", "category_id",
                     "categorias_extra", "riesgo_matching", "marca_madre")

PREFIJO = "u"
LARGO_HUELLA = 12


def _categorias_de(b) -> list[str]:
    ids = list(getattr(b, "category_ids", None) or ())
    return ids or [b.category_id]


def _categorias_canonicas(b) -> str | list[str]:
    """Una categoría: el texto, como siempre. Varias: la lista ordenada."""
    ids = sorted(_categorias_de(b))
    return ids[0] if len(ids) == 1 else ids


def _canonico(brands: Iterable) -> str:
    """Serialización estable: ordenada, sin espacios, con los alias ordenados.

    Dos universos que el matcher ve igual producen la misma cadena, sin
    importar en qué orden vinieran en el YAML.
    """
    filas = []
    for b in brands:
        fila = {
            "brand_id": b.brand_id,
            "name": b.name,
            "aliases": sorted(b.aliases or []),
            "category_id": _categorias_canonicas(b),
            "riesgo_matching": b.riesgo_matching,
        }
        madre = getattr(b, "marca_madre", None)
        if madre is not None:
            fila["marca_madre"] = madre
        filas.append(fila)
    filas.sort(key=lambda f: f["brand_id"])
    return json.dumps(filas, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"))


def huella_universo(brands: Iterable) -> str:
    """El identificador estable del universo. Va en `menciones.universo_version`."""
    digest = hashlib.sha256(_canonico(brands).encode("utf-8")).hexdigest()
    return f"{PREFIJO}-{digest[:LARGO_HUELLA]}"


def describir_universo(brands: Iterable) -> dict:
    """Para el log del repoblado: la huella más con qué se calculó.

    Un hash suelto en un log no se puede auditar; estos conteos sí.
    """
    brands = list(brands)
    return {
        "universo_version": huella_universo(brands),
        "marcas": len(brands),
        "alias": sum(len(b.aliases or []) for b in brands),
        "categorias": len({c for b in brands for c in _categorias_de(b)}),
    }


class UniversoNoCalza(ValueError):
    """El rótulo pedido no es el del inventario de alias que hay en el YAML."""


def exigir_universo_del_rotulo(matcher_version: str, brands: Iterable) -> str:
    """Se niega si el `+u-…` de `matcher_version` no es la huella del YAML.

    Para los scripts que ESCRIBEN filas cuyo id lleva `matcher_version`
    (`poblar_indice`): el MERGE actualiza en su lugar las filas de ese id. Si
    el YAML ya no es el que produjo ese rótulo, las filas publicadas se
    reescribirían con otro inventario bajo el mismo nombre, las marcas
    quitadas quedarían vivas y la tabla no se podría reproducir. Un rótulo
    sin `+u-…` tampoco calza: no dice contra qué inventario se escribe.

    Devuelve la huella del YAML cuando calza.
    """
    from segunlaia.scoring.menciones import universo_de_version

    actual = huella_universo(brands)
    pedida = universo_de_version(matcher_version)
    if pedida is None:
        raise UniversoNoCalza(
            f"--matcher-version {matcher_version!r} no trae la huella del "
            f"universo (+u-…), así que no dice con qué inventario de alias se "
            f"escribe. El YAML de marcas actual es {actual}; pasa "
            f"{matcher_version}+{actual} solo si ese es el inventario que "
            f"produjo esas filas.")
    if pedida != actual:
        raise UniversoNoCalza(
            f"el YAML de marcas actual no es el universo de "
            f"{matcher_version!r}: el rótulo pide {pedida} y el YAML calcula "
            f"{actual}. Escribir reescribiría en su lugar filas ya publicadas "
            f"con otro inventario de alias y dejaría vivas las de marcas "
            f"quitadas. Vuelve al YAML que produjo {pedida}, o usa el rótulo "
            f"con {actual} si el cambio es intencional (eso crea filas "
            f"nuevas).")
    return actual
