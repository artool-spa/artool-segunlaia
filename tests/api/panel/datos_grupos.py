"""Un universo SINTÉTICO con grupos y marcas en dos categorías.

`main` todavía no tiene madres en los datos (vienen con el PR de jerarquía),
así que estos tests no leen el YAML real: declaran la forma que hay que poder
servir.

    puro ──┬─ a            (c1)
           ├─ b            (c1 y c2)      ← una marca en DOS categorías
           └─ sub          (c2)           ← madre operativa
               └─ c        (c2)

* `puro` es una madre PURA: solo está en «Grupos o Holdings», no se
  pregunta, no tiene fila.
* `sub` es madre y además se pregunta (tiene fila): entra al promedio de su
  propio grupo como una marca más.

Puntajes: a=80 (c1), b=60 (c1) y 40 (c2) → 50 de la marca, sub=50, c=30.
Grupo `puro` = promedio de a, b, sub, c = (80+50+50+30)/4 = 52,5.
Grupo `sub`  = promedio de sub, c = 40.

**El orden de las filas es deliberado:** la de `b` en `c2` (la MÁS BAJA)
viene primero. El defecto que se cierra era «la ficha toma la primera
fila», y con el orden al revés ese defecto salía bien por casualidad.
"""
from __future__ import annotations

from segunlaia.api.panel.jerarquia import Jerarquia
from segunlaia.config import Brand

from tests.api.panel.datos_panel import (
    REPETICIONES, RESPUESTAS_POR_SUPERFICIE, _fila,
)

C1, C2, GRUPOS = "c1", "c2", "grupos-o-holdings"


def _marca(bid, nombre, cats, madre=None):
    return Brand(
        brand_id=bid, name=nombre, aliases=[], category_id=cats[0],
        categorias_extra=tuple(cats[1:]), marca_madre=madre)


MARCAS = (
    _marca("puro", "Grupo Puro", [GRUPOS]),
    _marca("a", "Marca A", [C1], "puro"),
    _marca("b", "Marca B", [C1, C2], "puro"),
    _marca("sub", "Sub Holding", [GRUPOS, C2], "puro"),
    _marca("c", "Marca C", [C2], "sub"),
)
PREGUNTABLES = {
    "puro": (), "a": (C1,), "b": (C1, C2), "sub": (C2,), "c": (C2,),
}


def jerarquia(marcas=MARCAS, preguntables=PREGUNTABLES) -> Jerarquia:
    return Jerarquia(tuple(marcas), dict(preguntables))


def _superficie(puntaje):
    return {"plataforma": "chatgpt", "peso": 0.3, "peso_es_juicio": False,
            "puntaje": puntaje, "presencia": puntaje, "prominencia": 100.0,
            "respuestas": RESPUESTAS_POR_SUPERFICIE}


def _respuesta(rid, texto):
    return {"response_id": rid, "reactivo_id": "1.1", "run_index": 1,
            "prompt_text": "¿Cuáles?", "answer_text": texto,
            "web_search": True, "registro": "base", "captured_at": None,
            "fuentes": [], "menciones": []}


def filas():
    return [
        _fila("b", "Marca B", C2, 40.0, 40.0, 100.0, 2, 3, perc=33.3),
        _fila("a", "Marca A", C1, 80.0, 80.0, 100.0, 1, 2, perc=50.0),
        _fila("b", "Marca B", C1, 60.0, 60.0, 100.0, 2, 2, perc=0.0),
        _fila("sub", "Sub Holding", C2, 50.0, 50.0, 100.0, 1, 3, perc=66.7),
        _fila("c", "Marca C", C2, 30.0, 30.0, 100.0, 3, 3, perc=0.0),
    ]


def datos(sin=()):
    """El fixture del store estático. `sin` quita marcas del pin."""
    return {
        "puntajes": [f for f in filas() if f["brand_id"] not in sin],
        "superficies": {
            "b|c1": [_superficie(60.0)],
            "b|c2": [_superficie(40.0)],
            "a": [_superficie(80.0)],
        },
        "apertura": {
            "b|c1": [{"plataforma": "chatgpt", "reactivo_id": "1.1",
                      "respuestas": REPETICIONES, "apariciones": 2}],
            "b|c2": [{"plataforma": "chatgpt", "reactivo_id": "1.1",
                      "respuestas": REPETICIONES, "apariciones": 1}],
        },
        "respuestas": {
            "a|chatgpt": [_respuesta("r-a", "respuesta de la marca A")],
            "b|chatgpt|c1": [_respuesta("r-c1", "respuesta de la categoría uno")],
            "b|chatgpt|c2": [_respuesta("r-c2", "respuesta de la categoría dos")],
        },
        "validacion": {}, "invariante": {},
    }
