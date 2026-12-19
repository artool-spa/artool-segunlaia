"""Puntaje de un grupo (marca madre) por dimensión.

Módulo **puro**: recibe la jerarquía (`Brand.marca_madre`) y las filas de
`dimension_marca` (o su equivalente en memoria) y devuelve el puntaje por
grupo y dimensión con las marcas que lo componen. No lee ni escribe
BigQuery; dónde se muestra (la ficha) se decide aparte.

Reglas:

* **Promedio simple** de los puntajes de las marcas del grupo.
* **Qué marcas entran:** solo las hijas directas del grupo, cada una UNA
  vez y con igual peso. Una hija que también es madre entra con su puntaje
  propio; solo si no lo tiene (únicamente agrupa) entra con su puntaje de
  grupo, calculado con esta misma regla. Si tampoco tiene ese, no entra. Las
  nietas no entran por sí mismas: llegan, si acaso, dentro del puntaje de
  grupo de su madre.
* **Madre operativa:** si el grupo además es una marca que se
  pregunta (tiene puntaje en alguna categoría), su propio puntaje entra como
  una marca más.
* **Dimensiones:** D1 Visibilidad y D2 Confiabilidad, misma regla.
* Una marca con puntaje 0 es dato y entra. Una marca sin ninguna fila (sin
  categoría que se pregunte, p. ej. una madre pura) no tiene puntaje y no
  entra; si ningún miembro tiene puntaje, el grupo no tiene puntaje y no
  aparece (no se inventa un 0).
* Una marca en varias categorías se promedia PRIMERO consigo misma y después
  entra al grupo, para que cada marca pese igual.
* Un ciclo en `marca_madre` levanta `ErrorGrupos`: truncarlo en silencio
  daría un puntaje de un conjunto que nadie declaró.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Mapping, Sequence

from segunlaia.config import Brand

#: Las dimensiones que tienen puntaje de grupo: claves tal como
#: viajan en `dimension_marca.dimension`.
DIMENSIONES_DE_GRUPO: tuple[str, ...] = ("visibilidad", "confiabilidad")

class ErrorGrupos(ValueError):
    pass


@dataclass(frozen=True)
class PuntajeGrupo:
    grupo_id: str
    dimension: str
    puntaje: float
    #: Marcas que lo componen, con su puntaje propio (ya promediado por marca
    #: si está en varias categorías), en orden de brand_id.
    marcas: tuple[tuple[str, float], ...]
    #: De `marcas`, las hijas que entran con su puntaje de grupo (no tienen
    #: puntaje propio), en orden de brand_id.
    por_grupo: tuple[str, ...] = ()

    @property
    def brand_ids(self) -> tuple[str, ...]:
        return tuple(b for b, _ in self.marcas)


def hijas_directas(marcas: Sequence[Brand]) -> dict[str, list[str]]:
    """`{madre: [hijas directas]}`; levanta con una madre inexistente o un
    ciclo."""
    padre = {b.brand_id: b.marca_madre for b in marcas}
    hijas: dict[str, list[str]] = {}
    for b in marcas:
        if b.marca_madre is None:
            continue
        if b.marca_madre not in padre:
            raise ErrorGrupos(
                f"marca {b.brand_id!r}: su madre {b.marca_madre!r} no existe")
        hijas.setdefault(b.marca_madre, []).append(b.brand_id)
    for inicio in padre:  # ciclos: se sube por las madres desde cada marca
        visto: list[str] = []
        actual = inicio
        while actual is not None:
            if actual in visto:
                raise ErrorGrupos(
                    "ciclo en las marcas madre: "
                    + " → ".join(visto[visto.index(actual):] + [actual]))
            visto.append(actual)
            actual = padre[actual]
    return hijas


def descendientes(grupo_id: str, hijas: Mapping[str, Sequence[str]]
                  ) -> tuple[str, ...]:
    """Todas las marcas que cuelgan de `grupo_id` a cualquier nivel, cada una
    una vez, sin el propio grupo. Ordenadas por brand_id."""
    vistas: set[str] = set()
    pendientes = list(hijas.get(grupo_id, ()))
    while pendientes:
        b = pendientes.pop()
        if b in vistas or b == grupo_id:
            continue
        vistas.add(b)
        pendientes.extend(hijas.get(b, ()))
    return tuple(sorted(vistas))


def _puntaje_por_marca(filas: Iterable[Mapping], dimension: str
                       ) -> dict[str, float]:
    """`{brand_id: puntaje}`: promedio de sus categorías (una marca, un
    peso). Una fila repetida para el mismo (marca, categoría) levanta."""
    por_par: dict[tuple[str, str], float] = {}
    for f in filas:
        if f["dimension"] != dimension:
            continue
        par = (f["brand_id"], f["category_id"])
        if par in por_par:
            raise ErrorGrupos(f"fila repetida para {par} en {dimension!r}")
        p = f["puntaje"]
        if p is None:
            raise ErrorGrupos(f"{par} sin puntaje en {dimension!r}")
        por_par[par] = float(p)
    por_marca: dict[str, list[float]] = {}
    for (b, _), p in por_par.items():
        por_marca.setdefault(b, []).append(p)
    return {b: sum(v) / len(v) for b, v in por_marca.items()}


def puntajes_de_grupos(marcas: Sequence[Brand], filas: Iterable[Mapping],
                       dimensiones: Sequence[str] = DIMENSIONES_DE_GRUPO,
                       ) -> dict[tuple[str, str], PuntajeGrupo]:
    """`{(grupo_id, dimension): PuntajeGrupo}`. Un grupo es toda marca que
    tiene al menos una hija. Solo aparecen los que tienen puntaje."""
    filas = list(filas)
    hijas = hijas_directas(marcas)  # levanta con ciclo: la recursión termina
    salida: dict[tuple[str, str], PuntajeGrupo] = {}
    for dim in dimensiones:
        propio = _puntaje_por_marca(filas, dim)
        memo: dict[str, PuntajeGrupo | None] = {}

        def de_grupo(g: str) -> PuntajeGrupo | None:
            if g in memo:
                return memo[g]
            miembros: dict[str, float] = {}
            por_grupo: list[str] = []
            for h in hijas[g]:
                if h in propio:
                    miembros[h] = propio[h]
                elif h in hijas:
                    sub = de_grupo(h)
                    if sub is not None:
                        miembros[h] = sub.puntaje
                        por_grupo.append(h)
            if g in propio:  # madre operativa: una marca más
                miembros[g] = propio[g]
            if not miembros:
                memo[g] = None
                return None
            comp = tuple(sorted(miembros.items()))
            memo[g] = PuntajeGrupo(
                grupo_id=g, dimension=dim,
                puntaje=sum(p for _, p in comp) / len(comp), marcas=comp,
                por_grupo=tuple(sorted(por_grupo)))
            return memo[g]

        for g in sorted(hijas):
            r = de_grupo(g)
            if r is not None:
                salida[(g, dim)] = r
    return salida
