"""Puntaje de grupo con universos sintéticos."""
import pytest

from segunlaia.config import Brand
from segunlaia.scoring.grupos import (
    ErrorGrupos, descendientes, hijas_directas, puntajes_de_grupos)


def B(i, madre=None):
    return Brand(brand_id=i, name=i, aliases=[], marca_madre=madre)


def F(b, c, p, dim="visibilidad"):
    return {"brand_id": b, "category_id": c, "puntaje": p, "dimension": dim}


def calc(marcas, filas, g, dim="visibilidad"):
    return puntajes_de_grupos(marcas, filas).get((g, dim))


def test_promedio_simple_de_las_hijas():
    r = calc([B("g"), B("a", "g"), B("b", "g")],
             [F("a", "c", 10), F("b", "c", 30)], "g")
    assert r.puntaje == 20 and r.brand_ids == ("a", "b")


def test_solo_las_hijas_directas_no_la_descendencia():
    # q -> ccu -> {c1, c2}; q -> d. ccu es pura: entra con su puntaje de
    # grupo (15), no con sus hijas sueltas.
    marcas = [B("q"), B("ccu", "q"), B("c1", "ccu"), B("c2", "ccu"),
              B("d", "q")]
    filas = [F("c1", "x", 10), F("c2", "x", 20), F("d", "y", 60)]
    r = calc(marcas, filas, "q")
    assert r.brand_ids == ("ccu", "d")
    assert r.puntaje == 37.5        # (15+60)/2, no (10+20+60)/3 = 30
    assert calc(marcas, filas, "ccu").puntaje == 15


def test_hija_operativa_que_es_madre_entra_con_su_puntaje_propio():
    # ccu tiene puntaje propio (40) y una hija (c1=20): en q entra el 40,
    # no el promedio de su grupo (30).
    marcas = [B("q"), B("ccu", "q"), B("c1", "ccu")]
    r = calc(marcas, [F("ccu", "x", 40), F("c1", "x", 20)], "q")
    assert r.marcas == (("ccu", 40.0),) and r.puntaje == 40
    assert r.por_grupo == ()
    assert calc(marcas, [F("ccu", "x", 40), F("c1", "x", 20)],
                "ccu").puntaje == 30


def test_hija_que_solo_agrupa_entra_con_su_puntaje_de_grupo_y_se_nota():
    marcas = [B("q"), B("p", "q"), B("c1", "p"), B("c2", "p"), B("d", "q")]
    filas = [F("c1", "x", 10), F("c2", "x", 30), F("d", "y", 60)]
    r = calc(marcas, filas, "q")
    assert r.marcas == (("d", 60.0), ("p", 20.0))
    assert r.por_grupo == ("p",) and r.puntaje == 40


def test_hija_que_solo_agrupa_toma_el_grupo_de_su_propia_regla():
    # q -> p -> pp -> c: p no tiene puntaje; su grupo es el de pp (que
    # tampoco tiene), que es el de c. Cada nivel aplica la misma regla.
    marcas = [B("q"), B("p", "q"), B("pp", "p"), B("c", "pp")]
    r = calc(marcas, [F("c", "x", 50)], "q")
    assert r.marcas == (("p", 50.0),) and r.por_grupo == ("p",)


def test_hija_sin_puntaje_propio_ni_de_grupo_no_entra():
    # p solo agrupa y ninguna de sus hijas tiene puntaje.
    marcas = [B("q"), B("p", "q"), B("c", "p"), B("d", "q")]
    r = calc(marcas, [F("d", "y", 60)], "q")
    assert r.brand_ids == ("d",) and r.puntaje == 60 and r.por_grupo == ()
    assert calc(marcas, [F("d", "y", 60)], "p") is None


def test_la_nieta_con_puntaje_no_entra_en_el_grupo_de_la_abuela():
    # c1 tiene puntaje, pero p (su madre) tiene el propio: c1 queda fuera
    # de q.
    marcas = [B("q"), B("p", "q"), B("c1", "p")]
    r = calc(marcas, [F("p", "x", 10), F("c1", "x", 90)], "q")
    assert r.brand_ids == ("p",) and r.puntaje == 10


def test_madre_operativa_entra_como_una_marca_mas():
    marcas = [B("g"), B("a", "g")]
    r = calc(marcas, [F("g", "alim", 50), F("a", "alim", 10)], "g")
    assert r.brand_ids == ("a", "g") and r.puntaje == 30


def test_madre_operativa_con_hija_que_agrupa():
    marcas = [B("g"), B("p", "g"), B("c", "p")]
    r = calc(marcas, [F("g", "x", 50), F("c", "x", 10)], "g")
    assert r.brand_ids == ("g", "p") and r.puntaje == 30
    assert r.por_grupo == ("p",)


def test_dimensiones_d1_y_d2_por_separado():
    marcas = [B("g"), B("a", "g"), B("b", "g")]
    filas = [F("a", "c", 10), F("b", "c", 30),
             F("a", "c", -50, "confiabilidad"), F("b", "c", 0, "confiabilidad"),
             F("a", "c", 99, "polaridad")]
    res = puntajes_de_grupos(marcas, filas)
    assert res[("g", "visibilidad")].puntaje == 20
    assert res[("g", "confiabilidad")].puntaje == -25
    assert set(d for _, d in res) == {"visibilidad", "confiabilidad"}


def test_el_cero_es_dato_y_entra():
    r = calc([B("g"), B("a", "g"), B("b", "g")],
             [F("a", "c", 0), F("b", "c", 30)], "g")
    assert r.puntaje == 15 and r.brand_ids == ("a", "b")


def test_marca_sin_categoria_preguntable_no_entra():
    r = calc([B("g"), B("a", "g"), B("pura", "g")], [F("a", "c", 40)], "g")
    assert r.brand_ids == ("a",) and r.puntaje == 40


def test_grupo_sin_ninguna_marca_con_puntaje_no_aparece():
    assert puntajes_de_grupos([B("g"), B("a", "g")], []) == {}


def test_multicategoria_se_promedia_primero_por_marca():
    # x en dos categorías (10 y 30 -> 20); y en una (60).
    # Por marca: (20+60)/2 = 40. Por par seria (10+30+60)/3 = 33,3.
    r = calc([B("g"), B("x", "g"), B("y", "g")],
             [F("x", "c1", 10), F("x", "c2", 30), F("y", "c1", 60)], "g")
    assert r.puntaje == 40
    assert dict(r.marcas)["x"] == 20


def test_ciclo_levanta():
    with pytest.raises(ErrorGrupos, match="ciclo"):
        puntajes_de_grupos([B("a", "b"), B("b", "a")], [])


def test_descendientes_protegido_de_ciclo_y_sin_el_propio_grupo():
    assert descendientes("a", {"a": ["b"], "b": ["a", "c"]}) == ("b", "c")


def test_madre_inexistente_levanta():
    with pytest.raises(ErrorGrupos, match="no existe"):
        hijas_directas([B("a", "zzz")])


def test_fila_repetida_levanta():
    with pytest.raises(ErrorGrupos, match="repetida"):
        puntajes_de_grupos([B("g"), B("a", "g")],
                           [F("a", "c", 1), F("a", "c", 2)])


def test_una_marca_sin_hijas_no_es_grupo():
    assert puntajes_de_grupos([B("a")], [F("a", "c", 5)]) == {}


def test_ciclo_levanta_aunque_ninguna_tenga_puntaje():
    with pytest.raises(ErrorGrupos, match="ciclo"):
        puntajes_de_grupos([B("a", "b"), B("b", "a")], [F("a", "c", 1)])


def test_yaml_real_quinenco_y_bethia_son_sus_hijas_directas():
    from pathlib import Path
    from segunlaia.config import load_alpha_brands, load_alpha_categories
    raiz = Path(__file__).resolve().parents[2] / "data"
    cats = load_alpha_categories(raiz / "categories.alpha.yaml")
    marcas = load_alpha_brands(raiz / "brands.alpha.yaml", cats)
    hijas = hijas_directas(marcas)
    assert sorted(hijas["quinenco"]) == [
        "banco-de-chile", "ccu", "csav", "shell-chile"]
    assert hijas["bethia"] == ["mega"]
    # con puntaje en todas las marcas, solo las directas entran
    filas = [F(b.brand_id, "x", 10) for b in marcas
             if b.brand_id not in ("quinenco", "bethia")]
    r = puntajes_de_grupos(marcas, filas)
    assert r[("quinenco", "visibilidad")].brand_ids == tuple(sorted(
        hijas["quinenco"]))
    assert r[("bethia", "visibilidad")].brand_ids == ("mega",)
