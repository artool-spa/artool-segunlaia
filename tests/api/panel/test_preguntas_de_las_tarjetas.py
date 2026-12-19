"""Las preguntas que cita cada tarjeta de ranking (C27, campo `preguntas`).

Qué reactivos alimentan cada métrica NO se escribe acá a mano de una sola
fuente: se cruza (1) el mapa del índice, (2) lo que declaran las fórmulas
fijadas en el pin del panel y (3) una tabla pineada con la decisión.
"""
from __future__ import annotations

import pytest

from segunlaia.api.panel import preguntas as P
from segunlaia.api.panel import store as S
from segunlaia.api.panel import vistas
from segunlaia.scoring import formula as F

#: La decisión, independiente del YAML: métrica → reactivos que la miden.
REACTIVOS = {"visibilidad": ("1.1",), "confiabilidad": ("1.3",), "recomendacion": ("1.2", "1.4")}


def test_los_reactivos_de_cada_metrica_son_los_de_la_formula_fijada() -> None:
    """Las fórmulas del pin leen los mismos reactivos que el mapa del índice."""
    fijadas = {
        "visibilidad": S.FORMULA_VERSION["visibilidad"],
        "confiabilidad": S.FORMULA_VERSION["confiabilidad"],
        "recomendacion": S.FORMULA_VERSION_RECOMENDACION}
    funciones = {"visibilidad": F.vis_f5, "confiabilidad": F.conf_f8, "recomendacion": F.rec_f7}
    for m, fn in funciones.items():
        f = fn(S.ESCENARIO_PESOS)
        assert fijadas[m].startswith(f.nombre + "+"), (m, fijadas[m], f.nombre)
        assert tuple(f.reactivos) == REACTIVOS[m]
        assert S.reactivos_de(P.DIMENSION_DE_METRICA[m]) == REACTIVOS[m]


def test_el_texto_es_el_que_se_le_pregunto_con_el_rubro_ya_dicho() -> None:
    p = P.preguntas_de_categoria("banca")
    assert [q["texto"] for q in p["visibilidad"]] == ["¿Cuáles son los principales bancos en Chile?"]
    assert len(p["confiabilidad"]) == 1 and p["confiabilidad"][0]["texto"].endswith("Justifica con hechos recientes.")
    assert len(p["recomendacion"]) == 2
    for textos in p.values():
        for q in textos:
            assert "{" not in q["texto"] and "None" not in q["texto"]


def test_alimentos_cita_solo_sus_propias_preguntas() -> None:
    p = P.preguntas_de_categoria("alimentos")
    assert (len(p["visibilidad"]), len(p["confiabilidad"]), len(p["recomendacion"])) == (1, 1, 2)
    todo = " ".join(q["texto"] for m in p.values() for q in m)
    assert "alimentos" in todo and "carnes" not in todo and "lácteos" not in todo


def test_un_rubro_fuera_del_catalogo_no_cita_nada() -> None:
    assert P.preguntas_de_categoria("no-existe") == {m: [] for m in REACTIVOS}


def test_cada_categoria_de_la_respuesta_trae_sus_preguntas() -> None:
    filas = [{"category_id": "banca", "brand_id": "bci", "nombre": "BCI", "puntaje": 50.0}]
    c = vistas.categorias_para_ordenar(filas)["categorias"][0]
    assert c["preguntas"] == P.preguntas_de_categoria("banca")
    assert set(c["preguntas"]) == set(REACTIVOS)
