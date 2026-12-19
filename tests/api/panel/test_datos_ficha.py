"""Los datos de prueba de la ficha cumplen la regla que la ficha implementa:
el puesto es RANK() estricto sobre el puntaje redondeado a 4 decimales, y solo
comparten puesto los puntajes idénticos. Una fixture con los puestos de un
margen que ya no existe haría que la pantalla dijera «tienen exactamente el
mismo puntaje» de dos puntajes distintos."""
from __future__ import annotations

import pytest

from tests.api.panel import datos_ficha as F

RANKINGS = {"unab-visibilidad": lambda: F.UX["visibilidad"]["ranking"],
            "unab-confiabilidad": lambda: F.UX["confiabilidad"]["ranking"],
            "visibilidad": lambda: F.FX["visibilidad"]["ranking"],
            "confiabilidad": lambda: F.FX["confiabilidad"]["ranking"],
            "recomendacion": lambda: F._ranking(F.DIMENSION_REC)}


@pytest.mark.parametrize("dimension", sorted(RANKINGS))
def test_los_puestos_de_la_fixture_son_rank_estricto(dimension) -> None:
    r = RANKINGS[dimension]()
    todos = [x["puntaje"] for x in r]
    for x in r:
        assert x["puesto"] == F.puesto_estricto(x["puntaje"], todos), (dimension, x)


@pytest.mark.parametrize("dimension", sorted(RANKINGS))
def test_dos_puntajes_distintos_nunca_comparten_puesto(dimension) -> None:
    r = RANKINGS[dimension]()
    for a in r:
        for b in r:
            if a["puesto"] == b["puesto"]:
                assert round(a["puntaje"], 4) == round(b["puntaje"], 4), (dimension, a, b)


@pytest.mark.parametrize("dimension", ["visibilidad", "confiabilidad", "unab-visibilidad"])
def test_queda_un_empate_legitimo_de_puntajes_identicos(dimension) -> None:
    r = RANKINGS[dimension]()
    assert any(a is not b and a["puesto"] == b["puesto"] for a in r for b in r), dimension
