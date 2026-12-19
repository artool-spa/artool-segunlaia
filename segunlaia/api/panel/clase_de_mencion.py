"""El color de la mención en «Las respuestas de la IA».

En las preguntas que alimentan un ranking con polaridad —1.3, y 1.2 y 1.4
(las dimensiones de `conf-f8` y `rec-f7` en `segunlaia/scoring/formula.py`)—
el resaltado de la marca toma el color de la clase con que quedó esa respuesta
en el ranking. En las demás, un
amarillo propio que no se confunde con el de «mixta».

**La clase es por respuesta y marca, no por mención.** El ranking toma una
aparición por `(response_id, brand_id)` —la primera que cuenta— y la cruza con
el consenso de los jueces por su ancla; los jueces de P6 votan una sola
polaridad para la marca en la respuesta entera. Por eso todas las menciones de
la marca en una respuesta llevan el mismo color.

**Qué se lee y con qué predicado** es lo mismo que lee el scoring
(`scripts/dimension_alpha.consulta_polaridades`): la columna efectiva de la
vista de consenso P6 (la decisión humana si existe, si no la de los jueces),
de la corrida del pin, sin las menciones eliminadas. La consulta vive en
`store.clases_de_mencion`; acá está solo la traducción a lo que se pinta.

**Sin clase** (no hay fila, quedó `pendiente`, fue eliminada o el valor es
desconocido): la mención NO se resalta. Queda como texto normal: ningún color
ni rótulo puede afirmar una clase que el ranking no tiene.
"""
from __future__ import annotations

#: Las cuatro clases que se pintan, en el orden de la leyenda.
CLASES: tuple[str, ...] = ("positiva", "negativa", "mixta", "neutra")
#: La mención de una pregunta con polaridad que no tiene clase: no se
#: resalta (no tiene rótulo ni entrada en la leyenda).
SIN_CLASE = "sin-clase"
#: La mención de cualquier otra pregunta.
GENERAL = "general"

#: Qué vista de consenso y qué columna lee cada pregunta con polaridad. La
#: columna es la `fuente` de la fórmula del ranking (`conf-f8`: `polaridad`;
#: `rec-f7`: `etiqueta`); `tests/api/panel/test_clase_de_mencion.py` lo
#: cruza con `segunlaia.scoring.formula`.
FUENTE: dict[str, tuple[str, str]] = {
    "1.3": ("polaridad", "polaridad"),
    "1.2": ("recomendacion", "etiqueta"),
    "1.4": ("recomendacion", "etiqueta"),
}

#: Cómo cada valor de los jueces se vuelve una de las cuatro clases. Es el
#: signo del ranking: +1 positiva, −1 negativa; las dos de signo 0 se separan
#: por su nombre (mixta entra al promedio, neutra queda fuera). `pendiente`
#: no está: no tiene clase.
CLASE_DE_VALOR: dict[str, dict[str, str]] = {
    "1.3": {"positivo": "positiva", "negativo": "negativa",
            "mixto": "mixta", "neutral": "neutra"},
    "1.2": {"recomendada": "positiva", "desaconsejada": "negativa",
            "mixta": "mixta", "neutra": "neutra"},
    "1.4": {"considerar": "positiva", "evitar": "negativa",
            "mixta": "mixta", "neutra": "neutra"},
}

#: Lo que dice el `title` de cada resaltado: el color no es la única señal.
ROTULO: dict[str, str] = {
    "positiva": "Mención positiva",
    "negativa": "Mención negativa",
    "mixta": "Mención mixta",
    "neutra": "Mención neutra",
    GENERAL: "Mención de la marca",
}

#: El texto de cada entrada de la leyenda.
DESCRIPCION: dict[str, str] = {
    "positiva": "La IA habla de la marca de forma favorable.",
    "negativa": "La IA habla de la marca de forma desfavorable.",
    "mixta": "La IA menciona aspectos a favor y en contra.",
    "neutra": "La IA nombra la marca sin valorarla.",
}

TITULO_DE_LEYENDA = "Cómo clasificamos esta mención:"


def tiene_polaridad(reactivo_id: str) -> bool:
    """¿La pregunta alimenta un ranking con polaridad?"""
    return reactivo_id in FUENTE


def clase(reactivo_id: str, valor: str | None) -> str:
    """La clase que se pinta para una respuesta de esta pregunta.

    `valor` es el de la vista de consenso (`None` si no hay fila). Una
    pregunta sin polaridad es `GENERAL`; un valor sin clase, `SIN_CLASE`."""
    if not tiene_polaridad(reactivo_id):
        return GENERAL
    return CLASE_DE_VALOR[reactivo_id].get(valor or "", SIN_CLASE)


def descriptor(c: str) -> dict:
    """Lo que viaja en el payload para una respuesta."""
    return {"id": c, "nombre": ROTULO[c]}


def resalta(c: str) -> bool:
    """¿La mención de esta clase se resalta? Todas menos la sin clase."""
    return c != SIN_CLASE


def leyenda(reactivo_id: str) -> dict | None:
    """La leyenda de los colores: solo en las preguntas con polaridad, y
    siempre las cuatro clases."""
    if not tiene_polaridad(reactivo_id):
        return None
    ids = list(CLASES)
    return {
        "titulo": TITULO_DE_LEYENDA,
        "items": [{"id": i, "nombre": ROTULO[i].removeprefix("Mención ")
                   .capitalize(), "descripcion": DESCRIPCION[i]}
                  for i in ids],
    }
