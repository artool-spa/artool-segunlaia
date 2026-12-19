"""La jerarquía de grupos del panel y el puntaje de grupo al vuelo.

El panel NO persiste puntajes de grupo: los calcula al servir una ficha, con
`segunlaia.scoring.grupos` (promedio simple de las hijas directas, madre
operativa incluida) sobre las MISMAS filas que fija el pin del store. La
jerarquía sale de la config de marcas (`Brand.marca_madre`), no de la tabla.

**Qué hace este módulo que `scoring.grupos` no hace.** `puntajes_de_grupos`
omite en silencio a una marca del grupo que no tiene fila: es lo correcto
para una madre pura (no se pregunta, no tiene puntaje), pero idéntico a lo que
pasa cuando la tabla del pin quedó atrás de la config (la jerarquía nueva con
datos viejos). Un promedio de 4 de 7 marcas se ve igual que uno de 4 de 4.
Acá se compara contra lo que la config dice que debería haber, y lo que falta
viaja con el resultado (`faltan`, `incompletas`) para que la pantalla lo diga.

* `faltan`: marcas del grupo que se preguntan (tienen alguna categoría
  preguntable en la config) y no tienen NINGUNA fila en el pin.
* `incompletas`: marcas con fila, pero en un conjunto de categorías distinto
  del que declara la config: su promedio propio es de otras categorías.

Una madre pura (solo está en «Grupos o Holdings») no se espera: no es falta.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Mapping, Sequence

from segunlaia.config import (
    TIPOS_ENTIDAD_SOLIDEZ, Brand, load_alpha_brands, load_alpha_categories,
)
from segunlaia.cualitativa import consolidar
from segunlaia.scoring import grupos as scoring_grupos


@dataclass(frozen=True)
class PuntajeDeGrupo:
    grupo_id: str
    dimension: str
    #: `None` cuando ninguna marca del grupo tiene puntaje: no se inventa 0.
    puntaje: float | None
    #: `(brand_id, puntaje)` de las marcas que componen el puntaje.
    marcas: tuple[tuple[str, float], ...]
    faltan: tuple[str, ...]
    incompletas: tuple[str, ...]

    @property
    def parcial(self) -> bool:
        return bool(self.faltan or self.incompletas)


@dataclass(frozen=True)
class Jerarquia:
    marcas: tuple[Brand, ...] = ()
    #: `{brand_id: categorías preguntables}`. Vacío para una madre pura.
    preguntables: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    #: `{category_id: sujeto}`: decide la variante del texto de las preguntas
    #: de marca y, con ella, la mirada de la 4.1 base («¿Conviene?»).
    sujetos: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        # Falla al construir —al arrancar el panel— y no en la primera ficha:
        # madre inexistente o ciclo levantan `ErrorGrupos`.
        object.__setattr__(
            self, "_hijas", scoring_grupos.hijas_directas(self.marcas))
        object.__setattr__(
            self, "_por_id", {b.brand_id: b for b in self.marcas})
        # Lo que necesita `consolidar.nombres_del_grupo`, la regla del grupo
        # que comparten el panel y el back-office.
        object.__setattr__(
            self, "_madre_de", {b.brand_id: b.marca_madre for b in self.marcas})
        object.__setattr__(
            self, "_nombres_de",
            {b.brand_id: (b.name, *getattr(b, "aliases", ())) for b in self.marcas})

    @classmethod
    def desde_yaml(cls, marcas: Path, categorias: Path) -> "Jerarquia":
        cats = load_alpha_categories(categorias)
        brands = load_alpha_brands(marcas, cats)
        preg = {c.category_id for c in cats if c.preguntable}
        return cls(
            tuple(brands),
            {b.brand_id: tuple(c for c in b.category_ids if c in preg)
             for b in brands},
            {c.category_id: c.sujeto for c in cats},
        )

    def es_grupo(self, brand_id: str) -> bool:
        return brand_id in self._hijas

    def grupos(self) -> tuple[str, ...]:
        return tuple(sorted(self._hijas))

    def nombre(self, brand_id: str) -> str | None:
        b = self._por_id.get(brand_id)
        return b.name if b else None

    def del_grupo(self, brand_id: str) -> tuple[str, ...]:
        """Las DEMÁS marcas de su grupo: su madre directa, las hermanas
        (comparten la madre directa) y sus hijas directas, sin la propia marca.
        La abuela y la nieta NO se juntan, ni las primas: una marca intermedia
        pertenece a dos grupos (con su madre y hermanas, y con sus hijas). `()`
        si está sola o es desconocida."""
        b = self._por_id.get(brand_id)
        if b is None:
            return ()
        grupo = set(self._hijas.get(brand_id, ()))
        if b.marca_madre is not None:
            grupo.add(b.marca_madre)
            grupo.update(self._hijas.get(b.marca_madre, ()))
        grupo.discard(brand_id)
        return tuple(sorted(grupo))

    def nombres_del_grupo(self, brand_id: str) -> tuple[str, ...]:
        """Nombre y alias de las demás marcas de su grupo (madre directa,
        hermanas e hijas directas): lo que la zona cualitativa compara para
        decidir si un episodio es «del grupo». La regla es
        `consolidar.nombres_del_grupo`, la misma que usa el back-office."""
        return consolidar.nombres_del_grupo(
            self._madre_de, self._nombres_de, brand_id)

    def mirada_de_conviene(self, brand_id: str) -> dict:
        """Lo que nombra las miradas de la 4.1 de la marca: el `sujeto` de la
        categoría con que se le hacen las preguntas de marca (la primera
        preguntable, como `config.categorias_de_pregunta`) y si se mide por
        solidez (`texto_financiero_sfl`). Marca desconocida o sin categoría
        preguntable: sin sujeto y sin solidez."""
        b = self._por_id.get(brand_id)
        cats = self.preguntables.get(brand_id, ())
        return {"sujeto": self.sujetos.get(cats[0]) if cats else None,
                "solidez": bool(b and b.tipo_entidad in TIPOS_ENTIDAD_SOLIDEZ)}

    def madre_de(self, brand_id: str) -> str | None:
        """La madre directa, o `None` (sin madre o marca desconocida)."""
        b = self._por_id.get(brand_id)
        return b.marca_madre if b else None

    def hijas_de(self, brand_id: str) -> tuple[str, ...]:
        """Las hijas directas, en orden alfabético de identificador."""
        return tuple(sorted(self._hijas.get(brand_id, ())))

    def miembros(self, grupo_id: str) -> tuple[str, ...]:
        """Las marcas que componen el grupo por su estructura: las hijas
        directas, más la madre misma."""
        return tuple(sorted(set(self._hijas.get(grupo_id, ())) | {grupo_id}))

    def esperadas(self, grupo_id: str) -> tuple[str, ...]:
        """Las marcas que DEBERÍAN tener fila para que el puntaje del grupo
        esté completo: el camino exacto que sigue `scoring.grupos`. Una hija
        que se pregunta se espera por su fila propia; una que solo agrupa no
        tiene fila que esperar y se esperan sus hijas directas, con la misma
        regla, porque su puntaje de grupo depende de ellas. Las nietas de una
        hija que se pregunta no se esperan. La madre misma se espera si se
        pregunta."""
        esperadas: set[str] = set()

        def agregar(g: str) -> None:
            for h in self._hijas.get(g, ()):
                if self.preguntables.get(h):
                    esperadas.add(h)
                else:
                    agregar(h)
            if self.preguntables.get(g):
                esperadas.add(g)

        agregar(grupo_id)
        return tuple(sorted(esperadas))


def _normalizar(filas: Iterable[Mapping], dimension: str) -> list[dict]:
    """Solo lo que `scoring.grupos` lee. Una fila sin puntaje se descarta
    (cuenta como faltante) en vez de levantar; una sin `dimension` toma la
    del store."""
    return [
        {"brand_id": f["brand_id"], "category_id": f["category_id"],
         "dimension": f.get("dimension") or dimension,
         "puntaje": f["puntaje"]}
        for f in filas if f.get("puntaje") is not None
    ]


def puntaje_de_grupo(
    jer: Jerarquia, grupo_id: str, filas: Iterable[Mapping],
    dimensiones: Sequence[str] = ("visibilidad",),
    dimension_por_defecto: str = "visibilidad",
) -> list[PuntajeDeGrupo]:
    """Una entrada por dimensión pedida, siempre (aunque sin puntaje)."""
    norm = _normalizar(filas, dimension_por_defecto)
    calc = scoring_grupos.puntajes_de_grupos(
        jer.marcas, norm, dimensiones=dimensiones)
    esperadas = jer.esperadas(grupo_id)
    salida = []
    for dim in dimensiones:
        cats: dict[str, set[str]] = {}
        for f in norm:
            if f["dimension"] == dim:
                cats.setdefault(f["brand_id"], set()).add(f["category_id"])
        faltan = tuple(b for b in esperadas if b not in cats)
        incompletas = tuple(
            b for b in esperadas
            if b in cats and cats[b] != set(jer.preguntables[b]))
        g = calc.get((grupo_id, dim))
        salida.append(PuntajeDeGrupo(
            grupo_id=grupo_id, dimension=dim,
            puntaje=g.puntaje if g else None,
            marcas=g.marcas if g else (),
            faltan=faltan, incompletas=incompletas))
    return salida


def divergencias(
    jer: Jerarquia, filas: Iterable[Mapping], dimension: str = "visibilidad",
) -> dict[str, dict[str, tuple[str, ...]]]:
    """`{grupo: {"faltan": …, "incompletas": …}}` solo de los grupos cuya
    jerarquía y filas del pin no corresponden. `{}` es que todo calza. Es la
    guardia que miran los tests contra el dato vivo."""
    filas = list(filas)
    salida = {}
    for g in jer.grupos():
        (p,) = puntaje_de_grupo(jer, g, filas, (dimension,), dimension)
        if p.parcial:
            salida[g] = {"faltan": p.faltan, "incompletas": p.incompletas}
    return salida
