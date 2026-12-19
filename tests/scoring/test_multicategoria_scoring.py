"""Scoring con varias categorías por marca y sin «Grupos o
Holdings» en el ranking ni en los conteos.

Universo SINTÉTICO, escrito a `tmp_path`: no depende del YAML real ni del
PR de datos de grupos. BigQuery se reemplaza por un cliente falso que
devuelve filas con la forma que leen los scripts (atributo y clave, como
`google.cloud.bigquery.Row`).

    cat-a: x, y, w, c        x está en cat-a y cat-b
    cat-b: x, z, v           c es madre operativa: cat-a + grupos
    grupos (especial):  m, c m es madre pura: solo grupos -> ningún ranking
"""
from __future__ import annotations

import csv
import random
import types

import pytest
import yaml

from segunlaia import config as CFG
from segunlaia.config import AlphaConfigError, Brand, Category
from segunlaia.scoring import categorias as CAT
from segunlaia.scoring.ranking import FichaMarca
from segunlaia.scoring.visibilidad import ErrorVisibilidad

MATCHER = "alias-v7+u-bb8ab51319ab"
PLATAFORMAS = ("chatgpt", "gemini", "google_ai_mode", "perplexity",
               "copilot", "claude")
GRUPOS = "grupos"


# ---------------------------------------------------------------- universo

def _categoria(cid: str, nombre: str) -> dict:
    return {"category_id": cid, "name": nombre, "tipo_consumo": "servicio",
            "sujeto": "persona", "phrase_plural_art": f"las {nombre}",
            "phrase_singular_indef": f"una {nombre}",
            "phrase_singular_def": f"la {nombre}",
            "phrase_plural_simple": f"{nombre}s"}


def _marca(bid: str, cats: list[str], madre: str | None = None) -> dict:
    d = {"brand_id": bid, "name": bid.upper(), "category_ids": cats,
         "aliases": [], "segmento": "B2C", "riesgo_matching": "bajo"}
    if madre:
        d["marca_madre"] = madre
    return d


MARCAS_MULTI = [
    _marca("x", ["cat-a", "cat-b"]),
    _marca("y", ["cat-a"], madre="c"),
    _marca("z", ["cat-b"], madre="m"),
    _marca("w", ["cat-a"]),
    _marca("c", ["cat-a", GRUPOS], madre="m"),
    _marca("v", ["cat-b"]),
    _marca("m", [GRUPOS]),
]

#: Universo de UNA categoría por marca, sin categoría especial: el caso de
#: producción hoy. Tiene que dar exactamente lo mismo que antes de las marcas multicategoría.
MARCAS_SIMPLES = [
    _marca("x", ["cat-a"]), _marca("y", ["cat-a"]), _marca("w", ["cat-a"]),
    _marca("z", ["cat-b"]), _marca("v", ["cat-b"]), _marca("u", ["cat-b"]),
]


def _escribir(dir_, marcas, con_grupos=True):
    cats = [_categoria("cat-a", "aerolinea"), _categoria("cat-b", "banco")]
    if con_grupos:
        cats.append({"category_id": GRUPOS, "name": "Grupos o Holdings",
                     "especial": "grupos"})
    (dir_ / "categories.alpha.yaml").write_text(
        yaml.safe_dump({"categories": cats}, allow_unicode=True), "utf-8")
    (dir_ / "brands.alpha.yaml").write_text(
        yaml.safe_dump({"brands": marcas}, allow_unicode=True), "utf-8")
    return dir_


#: Con qué probabilidad cada marca aparece en una respuesta de cada
#: categoría. x es fuerte en cat-a y débil en cat-b: si se la puntuara con
#: un solo corpus, los dos puntajes serían iguales.
PROB = {"cat-a": {"x": .9, "y": .5, "w": .3, "c": .6, "m": .4, "z": .2},
        "cat-b": {"x": .2, "z": .8, "v": .5, "m": .4, "u": .6, "y": .1},
        }


def _corpus(seed=7):
    """Filas de `raw_responses LEFT JOIN menciones`: una por mención y una
    sola (brand_id NULL) para la respuesta sin menciones."""
    rnd = random.Random(seed)
    filas = []
    n = 0
    for cat in ("cat-a", "cat-b"):
        for run in (1, 2, 3):
            for plat in PLATAFORMAS:
                for _ in range(2):
                    n += 1
                    rid = f"r{n:04d}"
                    base = dict(response_id=rid, platform=plat,
                                category_id=cat, run_index=run,
                                answer_text="x" * 1500, reactivo_id="1.1")
                    men = [(b, rnd.randrange(1, 1400))
                           for b, p in sorted(PROB[cat].items())
                           if rnd.random() < p]
                    if not men:
                        filas.append(Fila(**base, brand_id=None,
                                          pos_char=None, largo_mencion=None))
                    for b, pos in men:
                        filas.append(Fila(**base, brand_id=b, pos_char=pos,
                                          largo_mencion=3))
    return filas


class Fila(dict):
    """Como `bigquery.Row`: se lee por atributo y por clave."""
    def __getattr__(self, k):
        try:
            return self[k]
        except KeyError as e:
            raise AttributeError(k) from e


class ClienteFalso:
    def __init__(self, filas):
        self.filas = filas
        self.consultas = []
        # Los tests de este archivo calculan las `-f3` (sin jueces en la
        # huella): la vista desplegada es la de la primera aparición
        # (`dimension_alpha.verificar_lente`).
        from tests.scoring.vistas_falsas import get_table
        self.get_table = get_table("primera-aparicion")

    def query(self, sql, job_config=None):
        self.consultas.append(sql)
        filas = self.filas
        if "WHERE decision IS NOT NULL" in sql:   # atribucion.decisiones_sql
            filas = []
        if "polaridad, mencion_eliminada" in sql:
            # D2 `conf-f2` lee la polaridad de cada mención. Acá
            # todas positivas: el universo de estos tests mide categorías,
            # no signo (eso vive en `test_confiabilidad_signo.py`).
            filas = [Fila(response_id=f.response_id, brand_id=f.brand_id,
                          pos_char=f.pos_char, polaridad="positivo",
                          mencion_eliminada=False)
                     for f in self.filas if f.brand_id is not None]
        return types.SimpleNamespace(result=lambda: list(filas))


@pytest.fixture
def bq(monkeypatch):
    """Reemplaza `bigquery.Client`; devuelve el contenedor de las filas."""
    from google.cloud import bigquery
    caja = {"filas": _corpus()}
    monkeypatch.setattr(bigquery, "Client",
                        lambda *a, **k: ClienteFalso(caja["filas"]))
    return caja


def _datos(monkeypatch, tmp_path, marcas, con_grupos=True, *modulos):
    _escribir(tmp_path, marcas, con_grupos)
    monkeypatch.setattr(CFG, "DATA_DIR", tmp_path)
    # Estos tests miden el cálculo CON margen de ruido (`vis-f3`/`conf-f3`,
    # que siguen reproducibles); el puesto estricto de las fórmulas que se
    # publican (`*-f4`) está en `test_sin_empates.py`.
    from segunlaia.scoring import formula as _F
    a_f3 = {_F.vis_f4: _F.vis_f3, _F.vis_f5: _F.vis_f3, _F.conf_f4: _F.conf_f3,
            _F.conf_f5: _F.conf_f3, _F.conf_f6: _F.conf_f3,
            _F.conf_f7: _F.conf_f3, _F.conf_f8: _F.conf_f3}
    monkeypatch.setattr(_F, "_POR_DIMENSION", {
        k: a_f3.get(v, v) for k, v in _F._POR_DIMENSION.items()})
    for mod in modulos:
        monkeypatch.setattr(mod, "DATA_DIR", tmp_path)
    return tmp_path


# ------------------------------------------------- módulo de categorías

def test_marcas_por_categoria_pone_cada_marca_en_cada_categoria_puntuable(
        tmp_path):
    marcas, cats = CAT.cargar_universo(_escribir(tmp_path, MARCAS_MULTI))
    assert CAT.marcas_por_categoria(marcas, cats) == {
        "cat-a": ["x", "y", "w", "c"], "cat-b": ["x", "z", "v"]}, (
        "marca en cada categoría: x en cat-a Y cat-b; «Grupos o Holdings» no es una "
        "categoría del ranking y la madre pura m no está en ninguna")


def test_categorias_puntuables_excluye_grupos_y_conserva_el_orden():
    cats = {"a": Category("a", "A"), "b": Category("b", "B"),
            "g": Category("g", "G", especial="grupos")}
    assert CAT.categorias_puntuables(
        Brand("k", "K", [], category_id="b", categorias_extra=("g", "a")),
        cats) == ("b", "a")
    assert CAT.categorias_puntuables(
        Brand("m", "M", [], category_id="g"), cats) == ()


def test_categoria_desconocida_levanta_en_vez_de_perderse():
    with pytest.raises(AlphaConfigError, match="no existen"):
        CAT.categorias_puntuables(
            Brand("k", "K", [], category_id="a", categorias_extra=("zz",)),
            {"a": Category("a", "A")})


def _ficha(cat, b, pos=1, emp=()):
    return FichaMarca(
        brand_id=b, category_id=cat, categoria_marcas=2, visibilidad=1.0,
        presencia_efectiva=1.0, prominencia=None, posicion_categoria=pos,
        empatada_con=list(emp), percentil_en_categoria=50.0,
        umbral_empate_categoria=1.0, respuestas=1, superficies=[],
        sensibilidad_pesos=0.0, sensibilidad_alta=False)


def test_verificar_por_categoria_acepta_la_marca_en_dos_categorias():
    CAT.verificar_por_categoria(
        [_ficha("a", "x"), _ficha("a", "y", 2), _ficha("b", "x")],
        {"a": ["x", "y"], "b": ["x"]})


@pytest.mark.parametrize("fichas, msg", [
    ([_ficha("a", "x"), _ficha("a", "x"), _ficha("b", "x")], "repetidos"),
    ([_ficha("a", "x")], "faltan"),
    ([_ficha("a", "x"), _ficha("b", "x"), _ficha("g", "m")], "sobran"),
])
def test_verificar_por_categoria_exige_cada_par_una_vez(fichas, msg):
    with pytest.raises(ErrorVisibilidad, match=msg):
        CAT.verificar_por_categoria(fichas, {"a": ["x"], "b": ["x"]})


def test_verificar_por_categoria_corre_las_invariantes_de_cada_categoria():
    # y se declara empatada con x en «a», pero en otra posición.
    with pytest.raises(ErrorVisibilidad, match="empatadas"):
        CAT.verificar_por_categoria(
            [_ficha("a", "x", 1, ["y"]), _ficha("a", "y", 2, ["x"])],
            {"a": ["x", "y"]})



# ------------------------------------- dimension_alpha / poblar_indice
#
# Dos universos SEPARADOS, para que cada rojo sea por su propia razón: con
# los dos efectos juntos, el código viejo se cae por «Grupos o Holdings»
# (categoría sin respuestas) antes de llegar a mirar la marca en dos
# categorías.

#: Solo la marca en cada categoría: x en cat-a y cat-b, sin categoría especial.
SOLO_MULTI = ([_marca("x", ["cat-a", "cat-b"]), _marca("y", ["cat-a"]),
               _marca("w", ["cat-a"]), _marca("z", ["cat-b"]),
               _marca("v", ["cat-b"])], False,
              {"cat-a": ["x", "y", "w"], "cat-b": ["x", "z", "v"]})
#: Solo «Grupos o Holdings» fuera: una categoría preguntable por marca, más «Grupos o
#: Holdings» con una madre operativa (c) y una pura (m).
SOLO_GRUPOS = ([_marca("y", ["cat-a"], madre="c"), _marca("w", ["cat-a"]),
                _marca("c", ["cat-a", GRUPOS], madre="m"),
                _marca("z", ["cat-b"], madre="m"), _marca("v", ["cat-b"]),
                _marca("m", [GRUPOS])], True,
               {"cat-a": ["y", "w", "c"], "cat-b": ["z", "v"]})
CASOS = pytest.mark.parametrize("caso", [SOLO_MULTI, SOLO_GRUPOS],
                                ids=["marca-en-cada-categoria", "grupos-fuera"])


def _pares(por_cat):
    return {(c, b) for c, bs in por_cat.items() for b in bs}


def _calcular(monkeypatch, tmp_path, marcas, con_grupos=True,
              clave="visibilidad", escenario="D", matcher=MATCHER):
    import argparse
    from scripts import dimension_alpha as DA
    _datos(monkeypatch, tmp_path, marcas, con_grupos, DA)
    filas = _corpus()
    args = argparse.Namespace(project="p", dataset="d",
                              run_id="alpha-v1-20260919",
                              matcher_version=matcher, confianza="90")
    return DA.calcular(ClienteFalso(filas), args, clave, escenario)


@pytest.mark.parametrize("clave", ["visibilidad", "confiabilidad"])
def test_dimension_alpha_puntua_la_marca_en_cada_categoria(
        monkeypatch, tmp_path, clave):
    marcas, con_grupos, esperado = SOLO_MULTI
    r = _calcular(monkeypatch, tmp_path, marcas, con_grupos, clave=clave)
    por_par = {(f["category_id"], f["brand_id"]): f for f in r["filas"]}
    assert set(por_par) == _pares(esperado), (
        "una fila por (categoría, marca) puntuable; x en las dos")
    assert len(r["filas"]) == len(por_par) == len(r["detalle"])
    xa, xb = por_par[("cat-a", "x")], por_par[("cat-b", "x")]
    assert xb["puntaje"] < xa["puntaje"] / 2, (
        "x se puntúa con el corpus de CADA categoría: es fuerte en cat-a y "
        "débil en cat-b (PROB), no el mismo número dos veces")
    assert xa["dimension_id"] != xb["dimension_id"]
    assert xa["categoria_marcas"] == 3 and xb["categoria_marcas"] == 3
    assert r["por_cat"] == esperado


def test_dimension_alpha_deja_grupos_fuera_del_ranking_y_los_conteos(
        monkeypatch, tmp_path):
    marcas, con_grupos, esperado = SOLO_GRUPOS
    r = _calcular(monkeypatch, tmp_path, marcas, con_grupos)
    assert {(f["category_id"], f["brand_id"]) for f in r["filas"]} == (
        _pares(esperado)), (
        "ni la categoría «Grupos o Holdings» ni la madre pura m "
        "tienen ranking; la madre operativa c sí, en su categoría")
    assert set(r["pisos"]) == {"cat-a", "cat-b"}, (
        "«Grupos o Holdings» no entra al piso de ruido")
    assert {f["category_id"]: f["categoria_marcas"] for f in r["filas"]} == {
        "cat-a": 3, "cat-b": 2}, "la madre pura no suma al conteo"


class _SinJuicios(ClienteFalso):
    """Como `ClienteFalso`, pero la vista de polaridad no trae ningún juicio:
    toda mención del corpus queda «por juzgar»."""
    def query(self, sql, job_config=None):
        r = super().query(sql, job_config)
        if "polaridad, mencion_eliminada" in sql:
            return types.SimpleNamespace(result=lambda: [])
        return r


def test_anclas_faltantes_agrupa_cada_marca_en_cada_categoria(
        monkeypatch, tmp_path):
    """`anclas_faltantes` (la consulta de juicios pendientes antes de poblar)
    usa la misma agrupación que `calcular`: x, que está en cat-a y
    cat-b, tiene anclas por juzgar en las dos. Con la agrupación vieja (solo
    la categoría principal) las de x en cat-b no se verían y se poblaría sin
    juzgarlas."""
    from scripts import dimension_alpha as DA
    marcas, con_grupos, esperado = SOLO_MULTI
    _datos(monkeypatch, tmp_path, marcas, con_grupos, DA)
    filas = _corpus()
    faltan, _ = DA.anclas_faltantes(_SinJuicios(filas), "p", "d",
                                    "alpha-v1-20260919", MATCHER,
                                    "confiabilidad")
    pendientes = {(f.response_id, f.brand_id, f.pos_char) for f in filas
                  if f.brand_id in esperado[f.category_id]}
    assert any(f.brand_id == "x" and f.category_id == "cat-b" for f in filas
               if f.brand_id in esperado[f.category_id]), "el corpus no prueba nada"
    assert set(faltan) == pendientes


#: Lo que producía el código ANTES de las marcas multicategoría (agrupar por
#: `brand.category_id`) para `MARCAS_SIMPLES` con `_corpus(seed=7)`,
#: Visibilidad `vis-f2`, matcher `alias-v4+u-5c8d9a914c33`, escenario D,
#: confianza 90. Capturado corriendo este mismo cálculo contra `origin/main`
#: d38598a. Si cambia, una marca de UNA categoría dejó de dar lo mismo que
#: antes.
ANTES_SIMPLES = [
    ("cat-a", "w", "6b37d4817df1c24e332c337c7faf9d95ab45096703f11ebb3befcbd2c52e1398",
     16.99, 3, (), 16.6667, 3, 21.232, 36),
    ("cat-a", "x", "cff875c72d7b8de83af0353c019749b12cfd5f29dc84cb90205bcc0c0b0333da",
     85.2567, 1, (), 83.3333, 3, 21.232, 36),
    ("cat-a", "y", "dfddee24f1bda5a1eb93ca54a1f0bacf76ba8ef736ed3b26e6b8b7c514b2a1fb",
     50.81, 2, (), 50.0, 3, 21.232, 36),
    ("cat-b", "u", "b8b1dff1ad08354e2fbb47f54bdb5d29e3aff26bf66b6a55d64df2a552bbc2ad",
     59.66, 2, ("v",), 33.3333, 3, 21.232, 36),
    ("cat-b", "v", "1ea8edc804f533983245acd7e99e7e096549127bbfca191325d1283a5fabd275",
     39.76, 2, ("u",), 33.3333, 3, 21.232, 36),
    ("cat-b", "z", "31cac1c3ef47e85e7428fd6b9e0b8f0802a47fe4e294adbb380a32ff9923ccf8",
     89.8967, 1, (), 83.3333, 3, 21.232, 36),
]


def _resumen(filas):
    return sorted(
        (f["category_id"], f["brand_id"], f["dimension_id"],
         round(f["puntaje"], 9), f["posicion_categoria"],
         tuple(f["empatada_con"]), round(f["percentil_en_categoria"], 9),
         f["categoria_marcas"], round(f["umbral_empate_categoria"], 9),
         f["respuestas"])
        for f in filas)


@pytest.mark.parametrize("con_grupos", [False, True])
def test_marca_de_una_sola_categoria_da_exactamente_lo_mismo_que_antes(
        monkeypatch, tmp_path, con_grupos):
    from segunlaia.scoring import formula as F
    monkeypatch.setitem(F._POR_DIMENSION, "visibilidad", F.vis_f2)
    r = _calcular(monkeypatch, tmp_path, MARCAS_SIMPLES, con_grupos,
                  matcher="alias-v4+u-5c8d9a914c33")
    assert _resumen(r["filas"]) == ANTES_SIMPLES, (
        "La marca en cada categoría no puede mover la fila de una marca de una sola categoría: "
        "mismo dimension_id, puntaje, posición, empates y umbral")
    # `vis-f3` sin decisiones: los mismos números; solo cambia la identidad.
    monkeypatch.setitem(F._POR_DIMENSION, "visibilidad", F.vis_f3)
    r3 = _calcular(monkeypatch, tmp_path, MARCAS_SIMPLES, con_grupos)
    sin_id = lambda filas: [f[:2] + f[3:] for f in _resumen(filas)]
    assert sin_id(r3["filas"]) == sin_id(r["filas"])


def test_poblar_indice_en_seco_acepta_marcas_en_varias_categorias(
        monkeypatch, tmp_path, bq, capsys):
    from scripts import dimension_alpha as DA
    from scripts import poblar_indice as PI
    marcas, con_grupos, _ = SOLO_MULTI
    _datos(monkeypatch, tmp_path, marcas, con_grupos, DA, PI)
    # La guardia de huella exige el `+u-…` del universo sintético cargado.
    from segunlaia.universo_version import huella_universo
    sintetico = f"alias-v7+{huella_universo(CAT.cargar_universo(tmp_path)[0])}"
    assert PI.main(["--matcher-version", sintetico, "--dimension",
                    "visibilidad", "--confianza", "90",
                    "--escenario", "D"]) == 0
    out = capsys.readouterr().out
    assert "6 filas -> dimension_marca" in out, (
        "6 pares (categoría, marca): 3 en cat-a + 3 en cat-b; el conteo es "
        "por par, no por marca (x cuenta dos veces)")


# ------------------------------------------------- scripts de lectura

@CASOS
def test_visibilidad_alpha_rankea_por_categoria_puntuable(
        monkeypatch, tmp_path, bq, caso):
    from scripts import visibilidad_alpha as VA
    marcas, con_grupos, esperado = caso
    _datos(monkeypatch, tmp_path, marcas, con_grupos, VA)
    salida = tmp_path / "vis.csv"
    assert VA.main(["--matcher-version", MATCHER, "--umbral", "5",
                    "--todas", "--csv", str(salida)]) == 0
    filas = list(csv.DictReader(salida.open(encoding="utf-8")))
    assert len(filas) == len(_pares(esperado))
    assert {(f["category_id"], f["brand_id"]) for f in filas} == (
        _pares(esperado))


def test_visibilidad_alpha_puntua_x_con_el_corpus_de_cada_categoria(
        monkeypatch, tmp_path, bq):
    from scripts import visibilidad_alpha as VA
    marcas, con_grupos, _ = SOLO_MULTI
    _datos(monkeypatch, tmp_path, marcas, con_grupos, VA)
    salida = tmp_path / "vis.csv"
    VA.main(["--matcher-version", MATCHER, "--umbral", "5", "--todas",
             "--csv", str(salida)])
    x = {f["category_id"]: float(f["visibilidad"])
         for f in csv.DictReader(salida.open(encoding="utf-8"))
         if f["brand_id"] == "x"}
    assert set(x) == {"cat-a", "cat-b"}
    assert x["cat-b"] < x["cat-a"] / 2, (
        "x es débil en cat-b: su puntaje ahí sale del corpus de cat-b")


@CASOS
def test_piso_ruido_alpha_mide_por_categoria_puntuable(
        monkeypatch, tmp_path, bq, caso):
    from scripts import piso_ruido_alpha as PR
    marcas, con_grupos, esperado = caso
    _datos(monkeypatch, tmp_path, marcas, con_grupos, PR)
    salida = tmp_path / "piso.csv"
    assert PR.main(["--matcher-version", MATCHER, "--confianza", "90",
                    "--csv", str(salida)]) == 0
    filas = {f["category_id"]: int(f["marcas"])
             for f in csv.DictReader(salida.open(encoding="utf-8"))}
    assert filas == {c: len(bs) for c, bs in esperado.items()}


@CASOS
def test_sensibilidad_pesos_reporta_por_categoria_puntuable(
        monkeypatch, tmp_path, bq, caso):
    from scripts import sensibilidad_pesos as SP
    marcas, con_grupos, esperado = caso
    _datos(monkeypatch, tmp_path, marcas, con_grupos, SP)
    monkeypatch.setattr(SP, "CANARIO", "y")
    salida = tmp_path / "sens.csv"
    assert SP.main(["--matcher-version", MATCHER, "--confianza", "90",
                    "--csv", str(salida)]) == 0
    filas = list(csv.DictReader(salida.open(encoding="utf-8")))
    assert len(filas) == len(_pares(esperado))
    assert {(f["category_id"], f["brand_id"]) for f in filas} == (
        _pares(esperado))
    if "x" in esperado["cat-b"]:
        x = {f["category_id"]: float(f["vis_D"]) for f in filas
             if f["brand_id"] == "x"}
        assert x["cat-b"] < x["cat-a"] / 2, (
            "x es débil en cat-b: su puntaje ahí sale del corpus de cat-b")


@CASOS
def test_delta_formula_compara_por_par_categoria_marca(
        monkeypatch, tmp_path, bq, capsys, caso):
    from scripts import delta_formula as DF
    marcas, con_grupos, esperado = caso
    _datos(monkeypatch, tmp_path, marcas, con_grupos, DF)
    assert DF.main(["--matcher-version", MATCHER, "--confianza", "90"]) == 0
    out = capsys.readouterr().out
    n = len(_pares(esperado))
    assert f"=== delta de puntaje ({n} marcas) ===" in out, (
        "un par (categoría, marca) por fila: x cuenta en cat-a y en cat-b; "
        "la madre pura no cuenta")
    linea = out.split("categorías que cambian de líder: ")[1].split("\n")[0]
    assert linea.endswith(" de 2"), "«Grupos o Holdings» no es categoría"


# ------------------------------------------------- polaridad_export_oro

def _clasificar(monkeypatch, tmp_path, bq, caso, filas):
    from scripts import polaridad_export_oro as PX
    marcas, con_grupos, _ = caso
    _datos(monkeypatch, tmp_path, marcas, con_grupos)
    bq["filas"] = [Fila(ancla_id=str(i), brand_id=b, categoria=c,
                        polaridad="+", sospecha_no_es_la_marca=False)
                   for i, (b, c) in enumerate(filas)]
    return {k: v[2] for k, v in PX.clasificacion(["1.2"]).items()}


def test_export_oro_categoria_propia_mira_todas_las_categorias(
        monkeypatch, tmp_path, bq):
    r = _clasificar(monkeypatch, tmp_path, bq, SOLO_MULTI,
                    [("x", "cat-b"), ("x", "cat-a"), ("y", "cat-b")])
    assert r == {"0": True, "1": True, "2": False}, (
        "x es propia de cat-b aunque su principal sea cat-a")


def test_export_oro_grupos_no_es_categoria_propia(monkeypatch, tmp_path, bq):
    r = _clasificar(monkeypatch, tmp_path, bq, SOLO_GRUPOS,
                    [("m", GRUPOS), ("c", GRUPOS), ("c", "cat-a")])
    assert r == {"0": False, "1": False, "2": True}, (
        "«Grupos o Holdings» no es categoría propia de nadie")


def test_export_oro_conserva_las_demas_columnas(monkeypatch, tmp_path, bq):
    from scripts import polaridad_export_oro as PX
    marcas, con_grupos, _ = SOLO_MULTI
    _datos(monkeypatch, tmp_path, marcas, con_grupos)
    bq["filas"] = [Fila(ancla_id="a1", brand_id="y", categoria="cat-a",
                        polaridad="-", sospecha_no_es_la_marca=True)]
    assert PX.clasificacion(["1.2"]) == {"a1": (True, "-", True)}


# ------------------------------------------------- juez_desambiguacion

def test_juez_catalogo_nombra_todas_las_categorias(monkeypatch, tmp_path):
    from scripts import juez_desambiguacion as JZ
    marcas, con_grupos, _ = SOLO_MULTI
    _datos(monkeypatch, tmp_path, marcas, con_grupos, JZ)
    cat = JZ.catalogo_marcas()
    assert cat["y"] == ("Y", "es una de las aerolinea (aerolineas) en Chile"), (
        "una marca de una sola categoría: el mismo texto de siempre")
    assert cat["x"] == ("X", "es una de las aerolinea (aerolineas) y de las "
                             "banco (bancos) en Chile")


def test_juez_catalogo_no_presenta_grupos_como_sector(monkeypatch, tmp_path):
    from scripts import juez_desambiguacion as JZ
    marcas, con_grupos, _ = SOLO_GRUPOS
    _datos(monkeypatch, tmp_path, marcas, con_grupos, JZ)
    cat = JZ.catalogo_marcas()
    assert cat["c"] == ("C", "es una de las aerolinea (aerolineas) en Chile"), (
        "«Grupos o Holdings» no es un sector del prompt si hay otro")
    assert cat["m"] == ("M", "es un grupo o holding en Chile")


def test_dimension_alpha_verifica_el_universo_por_par(monkeypatch, tmp_path):
    """La guardia de cobertura corre sobre lo que se va a escribir: si
    `calcular` dejara de llamarla, un par faltante pasaría en silencio."""
    llamadas = []
    original = CAT.verificar_por_categoria

    def espia(fichas, por_cat):
        llamadas.append({(f.category_id, f.brand_id) for f in fichas})
        return original(fichas, por_cat)
    monkeypatch.setattr(CAT, "verificar_por_categoria", espia)
    marcas, con_grupos, esperado = SOLO_MULTI
    _calcular(monkeypatch, tmp_path, marcas, con_grupos)
    assert llamadas == [_pares(esperado)]


def test_poblar_indice_dice_la_version_de_cada_escenario(
        monkeypatch, tmp_path, bq, capsys):
    """La huella lleva los pesos: cada escenario escribe otra
    `formula_version`. El seco nombra las cuatro, cada una con su escenario,
    para que la de D (la que fija el panel) se pueda comparar con el pin."""
    from segunlaia.scoring import formula as F
    from segunlaia.scoring import pesos as PESOS
    from scripts import dimension_alpha as DA
    from scripts import poblar_indice as PI
    marcas, con_grupos, _ = SOLO_MULTI
    _datos(monkeypatch, tmp_path, marcas, con_grupos, DA, PI)
    from segunlaia.universo_version import huella_universo
    sintetico = f"alias-v7+{huella_universo(CAT.cargar_universo(tmp_path)[0])}"
    assert PI.main(["--matcher-version", sintetico, "--dimension",
                    "visibilidad", "--confianza", "90"]) == 0
    out = capsys.readouterr().out
    for e in sorted(PESOS.ESCENARIOS):
        assert f"  escenario {e} · {F.de_dimension('visibilidad', e).version}" \
            in out
