"""En qué categorías se puntúa cada marca.

**Única fuente** de la agrupación marca → categoría del scoring. Agrupar por
`brand.category_id` (la categoría PRINCIPAL) puntuaría a una marca de varias
categorías en una sola.

Reglas:

* Una marca se puntúa en CADA categoría suya por la que se
  pregunta, con su puntaje y su posición en cada una. La fila del índice ya
  tiene `category_id` en el grano y en la identidad (`indice_bq.Clave`), así
  que una marca de una sola categoría produce una sola fila.
* La categoría especial «Grupos o Holdings» (`especial: grupos`)
  queda fuera del ranking y de los conteos: no aparece como categoría, y una
  marca que solo está en ella (una madre pura) no aparece en ningún ranking.
  El puntaje de un grupo se ve en su ficha, no en un ranking.

El orden dentro de cada categoría es el del YAML de marcas.
"""
from __future__ import annotations

from pathlib import Path

from segunlaia.config import (
    AlphaConfigError, Brand, Category, load_alpha_brands, load_alpha_categories,
)
from segunlaia.scoring.ranking import FichaMarca, verificar
from segunlaia.scoring.visibilidad import ErrorVisibilidad


def con_puntuadas_en(por_categoria: dict, puntuadas_en: dict) -> dict:
    """El universo de una corrida que no pregunta algunas categorías
    (`corridas.Corrida.puntuadas_en`): las marcas de cada categoría no
    preguntada se suman, al final y sin repetidos, a la lista del rubro en
    que se puntúan, y la no preguntada sale (no tiene corpus ni filas).

    Un rubro de destino que no está en `por_categoria` levanta: sus marcas
    quedarían sin puntuar y nada lo diría."""
    if not puntuadas_en:
        return por_categoria
    salida = {c: list(v) for c, v in por_categoria.items()
              if c not in puntuadas_en}
    for origen, destino in puntuadas_en.items():
        if origen not in por_categoria:
            continue
        if destino not in salida:
            raise ValueError(
                f"las marcas de {origen!r} se puntúan en {destino!r}, que no "
                f"está en el universo del cálculo")
        for b in por_categoria[origen]:
            if b not in salida[destino]:
                salida[destino].append(b)
    return salida


def cargar_universo(data_dir: Path) -> tuple[list[Brand], list[Category]]:
    """Marcas y categorías del universo Alpha, validadas entre sí."""
    categorias = load_alpha_categories(data_dir / "categories.alpha.yaml")
    marcas = load_alpha_brands(data_dir / "brands.alpha.yaml", categorias)
    return marcas, categorias


def categorias_puntuables(marca: Brand,
                          categorias: dict[str, Category]) -> tuple[str, ...]:
    """Las categorías en que se puntúa `marca`, en el orden del YAML: todas
    las suyas menos «Grupos o Holdings». Vacía para una madre pura.

    Una categoría que no existe levanta: puntuar contra una categoría
    desconocida no tiene corpus y se perdería en silencio."""
    faltan = [c for c in marca.category_ids if c not in categorias]
    if faltan:
        raise AlphaConfigError(
            f"marca {marca.brand_id!r}: categorías que no existen en "
            f"categories.alpha.yaml: {faltan}")
    return tuple(c for c in marca.category_ids if not categorias[c].es_grupos)


def marcas_por_categoria(marcas: list[Brand], categorias: list[Category],
                         ) -> dict[str, list[str]]:
    """`{category_id: [brand_id, …]}` con cada marca en TODAS sus categorías
    puntuables y sin «Grupos o Holdings».

    Una categoría sin marcas no aparece (igual que antes: el `defaultdict`
    solo creaba las que alguna marca nombraba)."""
    por_id = {c.category_id: c for c in categorias}
    salida: dict[str, list[str]] = {}
    for m in marcas:
        for c in categorias_puntuables(m, por_id):
            salida.setdefault(c, []).append(m.brand_id)
    return salida


def pares_esperados(por_cat: dict[str, list[str]]) -> set[tuple[str, str]]:
    """`{(category_id, brand_id)}`: lo que un ranking completo tiene que
    cubrir, una vez cada uno."""
    return {(c, b) for c, bs in por_cat.items() for b in bs}


def verificar_por_categoria(fichas: list[FichaMarca],
                            por_cat: dict[str, list[str]]) -> None:
    """`ranking.verificar` para un universo donde una marca puede estar en
    varias categorías.

    `ranking.verificar` exige cada `brand_id` UNA vez en todo el ranking, que
    con a no es cierto. Acá la unidad es el par (categoría, marca):
    cada par esperado exactamente una vez y ninguno de más; y dentro de cada
    categoría corren las invariantes de siempre (percentil, empates)."""
    pares = [(f.category_id, f.brand_id) for f in fichas]
    if len(pares) != len(set(pares)):
        repes = sorted({p for p in pares if pares.count(p) > 1})
        raise ErrorVisibilidad(
            f"pares (categoría, marca) repetidos en el ranking: {repes[:5]}")
    esperados = pares_esperados(por_cat)
    if set(pares) != esperados:
        faltan = sorted(esperados - set(pares))
        sobran = sorted(set(pares) - esperados)
        raise ErrorVisibilidad(
            f"el ranking no cubre el universo — faltan {faltan[:5]}, "
            f"sobran {sobran[:5]}")
    for cat, marcas in por_cat.items():
        verificar([f for f in fichas if f.category_id == cat], set(marcas))
