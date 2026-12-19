"""Las preguntas que se le hacen a la IA para medir cada métrica de un rubro.

Qué reactivos alimentan cada métrica sale del mapa del índice
(`segunlaia/scoring/dimensiones.py`, que lee `data/reactivos.alpha.yaml`) y el
texto sale del catálogo, renderizado con el MISMO `render_reactivo` con que se
le preguntó a la IA, de modo que el rubro ya viene dicho en la frase. Nada se
escribe a mano acá: lo que se cita es lo que se preguntó.
"""
from __future__ import annotations

from functools import lru_cache

from segunlaia.config import (
    DATA_DIR, REGISTRO_BASE, load_alpha_categories, load_reactivos,
    render_reactivo,
)
from segunlaia.scoring import dimensiones as DIM

#: Clave de la métrica en la respuesta del panel → dimensión del índice.
DIMENSION_DE_METRICA: dict[str, str] = {
    "visibilidad": "visibilidad",
    "confiabilidad": "confiabilidad",
    "recomendacion": "recomendacion_espontanea",
}


@lru_cache(maxsize=1)
def _catalogo():
    reactivos = {r.reactivo_id: r for r in
                 load_reactivos(DATA_DIR / "reactivos.alpha.yaml")}
    categorias = {c.category_id: c for c in
                  load_alpha_categories(DATA_DIR / "categories.alpha.yaml")}
    return reactivos, categorias


def _textos(metrica: str, category_id: str) -> list[str]:
    reactivos, categorias = _catalogo()
    ids = DIM.por_clave(DIMENSION_DE_METRICA[metrica]).reactivos
    cat = categorias.get(category_id)
    if cat is None:
        return []
    salida: list[str] = []
    for rid in ids:
        texto = render_reactivo(reactivos[rid], REGISTRO_BASE, cat)
        if texto not in salida:
            salida.append(texto)
    return salida


def preguntas_de_categoria(category_id: str) -> dict[str, list[dict[str, str]]]:
    """`{metrica: [{texto}]}` de un rubro. Una métrica sin pregunta
    resoluble (rubro fuera del catálogo) viaja con lista vacía: el front no
    cita nada en vez de inventar."""
    return {m: [{"texto": t} for t in _textos(m, category_id)]
            for m in DIMENSION_DE_METRICA}
