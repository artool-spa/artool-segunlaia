"""La ficha con categoría explícita y la ficha de grupo (puntaje al vuelo).

Dos cosas distintas que comparten universo (`datos_grupos.py`):

1. **Una marca en dos categorías.** `marca()` tomaba `filas[0]` sin orden, y
   `superficies`/`apertura` filtraban solo por marca: la ficha podía mostrar
   el puntaje de una categoría con las superficies de la otra. Ahora todo lo
   que cuelga de la ficha se pide con la categoría de la fila.
2. **El grupo.** Puntaje de la madre = promedio simple de sus marcas a
   hijas directas (`scoring.grupos`), calculado al vuelo sobre las filas del
   pin; una madre pura tiene ficha de grupo en vez de 404; y un grupo cuyas
   marcas no están todas en el pin LO DICE.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel import feedback as fb
from segunlaia.api.panel import jerarquia as J
from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.panel import datos_grupos as G
from tests.api.panel.datos_panel import _verificador_falso

RAIZ = Path(__file__).resolve().parents[3]


def _cliente(datos=None, jerarquia="por-defecto"):
    jer = G.jerarquia() if jerarquia == "por-defecto" else jerarquia
    app = create_panel_app(
        PanelStoreEstatico(datos or G.datos()), logos=CatalogoLogos(),
        token_verifier=_verificador_falso, jerarquia=jer)
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    return c


# ── 1 · La categoría explícita ────────────────────────────────────────────


def test_la_ficha_con_categoria_explicita_trae_TODO_de_esa_categoria():
    c = _cliente()
    for cat, puntaje, resp in (("c1", 60.0, "r-c1"), ("c2", 40.0, "r-c2")):
        d = c.get(f"/api/marca/b?categoria={cat}").json()
        assert d["category_id"] == cat
        assert d["puntaje"]["valor"] == puntaje
        # Las superficies y la araña son las de ESA categoría, no las de la
        # otra: con el defecto, mostraban una mezcla.
        assert [s["puntaje"] for s in d["superficies"]] == [puntaje]
        celda = c.get(
            f"/api/marca/b/superficie/chatgpt?categoria={cat}").json()
        assert celda["category_id"] == cat
        assert [r["response_id"] for r in celda["respuestas"]] == [resp]


def test_sin_categoria_la_regla_es_determinista_y_no_depende_del_orden():
    """El puntaje más alto; la fila `c2` (más baja) viene PRIMERA en los datos
    y no se elige por eso."""
    d = _cliente().get("/api/marca/b").json()
    assert d["category_id"] == "c1" and d["puntaje"]["valor"] == 60.0
    assert [s["puntaje"] for s in d["superficies"]] == [60.0]
    invertido = G.datos()
    invertido["puntajes"].reverse()
    assert _cliente(invertido).get("/api/marca/b").json()["category_id"] == "c1"


def test_el_empate_de_puntaje_se_resuelve_por_categoria():
    datos = G.datos()
    for f in datos["puntajes"]:
        if f["brand_id"] == "b":
            f["puntaje"] = 50.0
    assert _cliente(datos).get("/api/marca/b").json()["category_id"] == "c1"


def test_la_ficha_ofrece_las_otras_categorias_solo_si_hay_otras():
    d = _cliente().get("/api/marca/b?categoria=c2").json()
    assert [(x["id"], x["actual"]) for x in d["categorias_de_la_marca"]] == [
        ("c1", False), ("c2", True)]
    una = _cliente().get("/api/marca/a").json()
    assert "categorias_de_la_marca" not in una


def test_categoria_que_la_marca_no_tiene_es_404_con_su_nombre():
    r = _cliente().get("/api/marca/a?categoria=c2")
    assert r.status_code == 404
    assert "no está en la categoría" in r.json()["error"]["message"]
    assert _cliente().get("/api/marca/no-existe?categoria=c2").status_code == 404
    assert _cliente().get("/api/marca/no-existe").status_code == 404


def test_una_marca_de_una_categoria_sale_igual_con_o_sin_categoria():
    c = _cliente()
    sin = c.get("/api/marca/a").json()
    con = c.get("/api/marca/a?categoria=c1").json()
    assert sin == con
    assert set(sin) == {
        "rotulo", "brand_id", "nombre", "category_id", "categoria", "puntaje",
        "presencia", "prominencia", "prominencia_no_aplica", "posicion",
        "percentil_en_categoria", "percentil", "logo",
        "superficies", "corpus", "arana",
        # C22: el promedio de la categoría y la Recomendación (`null` sin datos).
        "promedio_categoria", "recomendacion", "nombres_de_dimension",
        "jerarquia", "ranking"}


def test_el_store_estatico_y_la_regla_coinciden_con_la_de_bigquery():
    s = PanelStoreEstatico(G.datos())
    assert s.marca("b")["category_id"] == "c1"
    assert s.marca("b", "c2")["category_id"] == "c2"
    assert s.marca("b", "zzz") is None
    assert [x["category_id"] for x in s.categorias_de_marca("b")] == ["c1", "c2"]


def test_el_sql_de_la_marca_ordena_y_filtra_por_categoria():
    from tests.api.panel.test_panel_store import ClienteFalso
    from segunlaia.api.panel.store import BigQueryPanelStore

    c = ClienteFalso()
    s = BigQueryPanelStore(c)
    s.marca("b")
    s.marca("b", "c2")
    s.superficies("b", "c2")
    s.apertura_por_reactivo("b", "c2")
    s.respuestas_de_celda("b", "chatgpt", "c2")
    sql0, par0 = c.consultas[0]
    sql1, par1 = c.consultas[1]
    assert "ORDER BY d.puntaje DESC, d.category_id" in sql0 and "LIMIT 1" in sql0
    assert "category_id" not in par0
    assert "d.category_id = @category_id" in sql1 and par1["category_id"] == "c2"
    for sql, par in c.consultas[2:]:
        assert "category_id = @category_id" in sql, sql[:80]
        assert par["category_id"] == "c2"


def test_la_lista_marca_a_las_que_estan_en_varias_categorias_y_solo_a_ellas():
    """Desde una lista de categoría hay que abrir la ficha de ESA categoría:
    el servidor lo avisa, y solo cuando es cierto (aditivo)."""
    c = _cliente()
    grilla = c.get("/api/grilla").json()["categorias"]
    marcas = {m["brand_id"]: m for t in grilla for m in t["lista"]}
    assert marcas["b"].get("en_varias_categorias") is True
    assert "en_varias_categorias" not in marcas["a"]
    cat = c.get("/api/categoria/c2").json()
    en_c2 = {m["brand_id"]: m for b in cat["bandas"] for m in b["marcas"]}
    assert en_c2["b"].get("en_varias_categorias") is True      # por la config
    assert "en_varias_categorias" not in en_c2["c"]


def test_el_arranque_le_pasa_la_jerarquia_del_yaml_al_panel(monkeypatch):
    from google.cloud import bigquery

    from segunlaia.api.panel import __main__ as m

    visto = {}
    monkeypatch.setattr(bigquery, "Client", lambda **kw: object())
    monkeypatch.setattr(
        m.Jerarquia, "desde_yaml",
        classmethod(lambda cls, marcas, cats: visto.update(
            marcas=marcas, cats=cats) or G.jerarquia()))
    monkeypatch.setattr(
        m, "create_panel_app", lambda store, **kw: visto.update(kw) or "app")
    # El resolutor de `segunlaia_roles` exige proyecto y credenciales; acá
    # se mira la jerarquía, no la puerta (la puerta: `test_acceso_externos`).
    monkeypatch.setattr(m, "resolutor_de_roles", lambda env, tv=None: "resolutor")
    panel = m.construir()
    assert (panel.publica, panel.interna) == ("app", "app")
    assert visto["resolutor"] == "resolutor"
    assert visto["jerarquia"].es_grupo("puro")
    assert visto["marcas"].name == "brands.alpha.yaml" and visto["marcas"].exists()
    assert visto["cats"].name == "categories.alpha.yaml" and visto["cats"].exists()


def test_el_yaml_real_carga_como_jerarquia():
    jer = J.Jerarquia.desde_yaml(
        RAIZ / "data" / "brands.alpha.yaml",
        RAIZ / "data" / "categories.alpha.yaml")
    assert len(jer.marcas) > 100
    assert all(isinstance(v, tuple) for v in jer.preguntables.values())


# ── 2 · La ficha de grupo ─────────────────────────────────────────────────


def test_madre_con_fila_propia_trae_su_ficha_y_el_bloque_de_grupo():
    d = _cliente().get("/api/marca/sub").json()
    assert d["category_id"] == "c2" and "posicion" in d and "arana" in d
    (dim,) = d["grupo"]["dimensiones"]
    # sub (50) y c (30): promedio 40. La madre operativa entra como una más.
    assert dim["puntaje"]["valor"] == pytest.approx(40.0)
    assert {m["brand_id"]: m["puntaje"]["valor"] for m in dim["marcas"]} == {
        "sub": 50.0, "c": 30.0}
    assert dim["texto"] == "Puntaje del grupo: promedio de sus 2 marcas"
    assert dim["aviso"] is None and dim["parcial"] is False


def test_el_grupo_promedia_solo_sus_hijas_directas_y_una_marca_pesa_una_vez():
    d = _cliente().get("/api/marca/puro").json()
    (dim,) = d["grupo"]["dimensiones"]
    # b está en dos categorías: 50 (su propio promedio), no 60 y 40 por
    # separado. c (nieta, hija de `sub`) no entra: (80 + 50 + 50) / 3.
    assert dim["puntaje"]["valor"] == pytest.approx(60.0)
    # De mayor a menor puntaje; el empate (b y sub, 50) por nombre.
    assert [m["brand_id"] for m in dim["marcas"]] == ["a", "b", "sub"]
    assert [m["puntaje"]["valor"] for m in dim["marcas"]] == [80.0, 50.0, 50.0]
    assert dim["texto"] == "Puntaje del grupo: promedio de sus 3 marcas"


def test_madre_pura_tiene_ficha_de_grupo_sin_categoria_posicion_ni_arana():
    r = _cliente().get("/api/marca/puro")
    assert r.status_code == 200
    d = r.json()
    assert d["solo_grupo"] is True and d["nombre"] == "Grupo Puro"
    for ausente in ("category_id", "categoria", "posicion", "percentil",
                    "arana", "superficies", "corpus", "puntaje"):
        assert ausente not in d, ausente
    assert d["grupo"]["dimensiones"][0]["puntaje"]["valor"] == pytest.approx(60.0)


def test_sin_jerarquia_la_madre_pura_sigue_siendo_404():
    """Lo que había: sin config de grupos, el panel sirve lo de antes."""
    c = _cliente(jerarquia=None)
    assert c.get("/api/marca/puro").status_code == 404
    assert "grupo" not in c.get("/api/marca/sub").json()


def test_una_marca_que_no_es_madre_no_trae_bloque_de_grupo():
    assert "grupo" not in _cliente().get("/api/marca/a").json()


def test_grupo_sin_ninguna_marca_con_puntaje_no_inventa_un_cero():
    datos = G.datos(sin=("a", "b", "sub", "c"))
    # Queda una marca ajena al grupo para que el pin no esté vacío.
    datos["puntajes"].append(G._fila("otra", "Otra", "c9", 10.0, 10.0, 100.0, 1, 1))
    d = _cliente(datos).get("/api/marca/puro").json()
    dim = d["grupo"]["dimensiones"][0]
    assert dim["puntaje"] == {"valor": None, "sin_dato": True}
    assert dim["marcas"] == [] and "ninguna de sus marcas" in dim["texto"]


# ── 3 · La guardia: jerarquía contra marcas del pin ───────────────────────


def test_si_calza_la_guardia_no_dice_nada():
    assert J.divergencias(G.jerarquia(), G.filas()) == {}


def test_marcas_del_grupo_sin_fila_en_el_pin_se_declaran():
    filas = [f for f in G.filas() if f["brand_id"] != "a"]
    assert J.divergencias(G.jerarquia(), filas) == {
        "puro": {"faltan": ("a",), "incompletas": ()}}
    # `sub` no espera a `a`; y al revés, sin `c` (hija directa de `sub`)
    # `sub` está incompleto, pero `puro` no: `sub` entra con su fila propia.
    filas = [f for f in G.filas() if f["brand_id"] != "c"]
    assert J.divergencias(G.jerarquia(), filas) == {
        "sub": {"faltan": ("c",), "incompletas": ()}}


def test_la_nieta_de_una_hija_con_fila_propia_no_se_espera_en_el_grupo_de_arriba():
    assert J.Jerarquia.esperadas(G.jerarquia(), "puro") == ("a", "b", "sub")
    assert J.Jerarquia.esperadas(G.jerarquia(), "sub") == ("c", "sub")


def test_los_miembros_son_las_hijas_directas_y_la_madre():
    assert G.jerarquia().miembros("puro") == ("a", "b", "puro", "sub")
    assert G.jerarquia().miembros("sub") == ("c", "sub")


def test_las_marcas_del_grupo_salen_de_mayor_a_menor_puntaje():
    datos = G.datos()
    next(f for f in datos["puntajes"] if f["brand_id"] == "a")["puntaje"] = 20.0
    (dim,) = _cliente(datos).get("/api/marca/puro").json()["grupo"]["dimensiones"]
    assert [m["brand_id"] for m in dim["marcas"]] == ["b", "sub", "a"]


def _jer_con_hija_que_solo_agrupa():
    """q → {x (se pregunta), p (solo agrupa) → {c1, pp (solo agrupa) → c2}}."""
    from segunlaia.config import Brand
    ms = tuple(Brand(brand_id=i, name=i, aliases=[], marca_madre=m)
               for i, m in (("q", None), ("x", "q"), ("p", "q"),
                            ("c1", "p"), ("pp", "p"), ("c2", "pp")))
    return J.Jerarquia(ms, {"q": (), "x": ("k",), "p": (), "c1": ("k",),
                            "pp": (), "c2": ("k",)})


def test_la_hija_que_solo_agrupa_espera_a_sus_hijas_de_forma_recursiva():
    jer = _jer_con_hija_que_solo_agrupa()
    assert jer.esperadas("q") == ("c1", "c2", "x")
    assert jer.esperadas("p") == ("c1", "c2")
    # y es lo que el puntaje usa: sin la fila de c2 el grupo es parcial.
    filas = [{"brand_id": b, "category_id": "k", "puntaje": 10.0}
             for b in ("x", "c1")]
    (r,) = J.puntaje_de_grupo(jer, "q", filas)
    assert r.faltan == ("c2",) and r.puntaje == pytest.approx(10.0)


def test_la_madre_pura_sin_fila_no_es_una_falta():
    """`puro` no se pregunta: que no tenga fila es lo normal."""
    assert "puro" not in J.puntaje_de_grupo(
        G.jerarquia(), "puro", G.filas())[0].faltan


def test_una_marca_con_solo_una_de_sus_dos_categorias_es_incompleta():
    filas = [f for f in G.filas()
             if not (f["brand_id"] == "b" and f["category_id"] == "c2")]
    assert J.divergencias(G.jerarquia(), filas)["puro"] == {
        "faltan": (), "incompletas": ("b",)}


def test_una_fila_sin_puntaje_cuenta_como_falta_en_vez_de_reventar():
    filas = G.filas()
    next(f for f in filas if f["brand_id"] == "c")["puntaje"] = None
    assert J.divergencias(G.jerarquia(), filas) == {
        "sub": {"faltan": ("c",), "incompletas": ()}}


def test_el_panel_dice_que_el_grupo_es_parcial_en_vez_de_callarlo():
    d = _cliente(G.datos(sin=("c", "a"))).get("/api/marca/puro").json()
    dim = d["grupo"]["dimensiones"][0]
    assert dim["parcial"] is True
    assert dim["aviso"] == (
        "Puntaje parcial: faltan datos de 1 marca del grupo (Marca A).")
    # y el puntaje es el de las que sí están: (50 + 50) / 2
    assert dim["puntaje"]["valor"] == pytest.approx(50.0)
    una = _cliente(G.datos(sin=("c",))).get("/api/marca/sub").json()
    assert "faltan datos de 1 marca del grupo (Marca C)" in \
        una["grupo"]["dimensiones"][0]["aviso"]


def test_la_incompleta_se_dice_con_el_nombre_de_la_marca():
    datos = G.datos()
    datos["puntajes"] = [f for f in datos["puntajes"]
                         if not (f["brand_id"] == "b" and f["category_id"] == "c2")]
    dim = _cliente(datos).get("/api/marca/puro").json()["grupo"]["dimensiones"][0]
    assert dim["aviso"] == (
        "Puntaje parcial: de Marca B faltan datos de alguna de sus categorías.")


def test_filas_repetidas_en_el_pin_fallan_fuerte():
    datos = G.datos()
    datos["puntajes"].append(dict(datos["puntajes"][1]))
    r = _cliente(datos).get("/api/marca/puro")
    assert r.status_code == 500
    assert "No se pudo calcular el grupo" in r.json()["error"]["message"]


def test_una_jerarquia_con_ciclo_o_madre_inexistente_no_arranca():
    from segunlaia.scoring.grupos import ErrorGrupos

    mala = (G._marca("x", "X", ["c1"], "y"), G._marca("y", "Y", ["c1"], "x"))
    with pytest.raises(ErrorGrupos):
        J.Jerarquia(mala, {})
    with pytest.raises(ErrorGrupos):
        J.Jerarquia((G._marca("x", "X", ["c1"], "no-esta"),), {})


def test_la_madre_operativa_sin_fila_tambien_es_una_falta():
    """`sub` se pregunta (está en c2): sin su fila, su grupo es parcial."""
    filas = [f for f in G.filas() if f["brand_id"] != "sub"]
    assert "sub" in J.divergencias(G.jerarquia(), filas)["sub"]["faltan"]
    assert J.divergencias(G.jerarquia(), filas)["puro"]["faltan"] == ("sub",)


def test_las_filas_sin_columna_dimension_toman_la_del_store():
    filas = [{k: v for k, v in f.items() if k != "dimension"} for f in G.filas()]
    (p,) = J.puntaje_de_grupo(G.jerarquia(), "puro", filas)
    assert p.puntaje == pytest.approx(60.0) and not p.parcial


def test_la_lista_marca_las_marcas_en_varias_categorias_aunque_no_haya_config():
    """Sin jerarquía, lo dicen las filas del pin: `b` tiene dos."""
    grilla = _cliente(jerarquia=None).get("/api/grilla").json()["categorias"]
    marcas = {m["brand_id"]: m for t in grilla for m in t["lista"]}
    assert marcas["b"].get("en_varias_categorias") is True
    assert "en_varias_categorias" not in marcas["a"]


# ── 3b · La guardia contra el dato vivo ───────────────────────────────────

EXIGIR = os.environ.get("PANEL_DIMENSION_VIVA") == "exigir"


@pytest.mark.servicio_real
def test_la_jerarquia_del_yaml_corresponde_a_las_marcas_del_pin_vivo():
    """La config de marcas contra lo que el pin sirve de verdad.

    **Se pone rojo el día que la jerarquía entra a `main` (PR de datos) y el
    pin todavía no se repobló**: es lo que tiene que decir, porque ese
    panel mostraría grupos con marcas faltando. Hoy `main` no tiene madres y
    pasa vacío. Sin acceso a BigQuery se salta DICIENDO por qué;
    `PANEL_DIMENSION_VIVA=exigir` lo vuelve un fallo.
    """
    try:
        from google.cloud import bigquery

        from segunlaia.api.panel.store import BigQueryPanelStore

        store = BigQueryPanelStore(bigquery.Client(project="mi-proyecto"))
        # Como las promedia la ficha de grupo.
        filas = store.ranking()
    except Exception as e:  # sin credenciales, sin red, sin permiso
        motivo = f"no se pudo abrir BigQuery para comparar la jerarquía: {e!r}"
        if EXIGIR:
            pytest.fail(motivo)
        pytest.skip(motivo)
    jer = J.Jerarquia.desde_yaml(
        RAIZ / "data" / "brands.alpha.yaml",
        RAIZ / "data" / "categories.alpha.yaml")
    assert J.divergencias(jer, filas, store.dimension) == {}


@pytest.mark.servicio_real
def test_la_jerarquia_del_yaml_corresponde_a_las_marcas_del_pin_vivo_en_confiabilidad():
    """La misma guardia, para la Confiabilidad del grupo.

    La ficha de grupo calcula DOS puntajes al vuelo (`_bloque_de_grupo`):
    Visibilidad con las filas del store principal y Confiabilidad con las de
    un segundo store, el MISMO pin con `dimension=confiabilidad`
    (`__main__.py`). Que las marcas del grupo estén en las filas de
    Visibilidad no dice nada de las de Confiabilidad: son otra selección y
    scoring las puebla por separado. Si faltan, el grupo muestra una
    Confiabilidad parcial. Se arma el store como lo arma `__main__.py` y se
    compara con la misma función.
    """
    try:
        from google.cloud import bigquery

        from segunlaia.api.panel.store import BigQueryPanelStore
        from segunlaia.api.panel.vistas import DIMENSION_CONFIABILIDAD

        cli = bigquery.Client(project="mi-proyecto")
        vis = BigQueryPanelStore(cli)
        store = BigQueryPanelStore(
            cli, run_id=vis.run_id, matcher_version=vis.matcher_version,
            escenario_pesos=vis.escenario_pesos,
            dimension=DIMENSION_CONFIABILIDAD,
            confianza_umbral=vis.confianza_umbral,
            supresiones_version=vis.supresiones_version)
        filas = store.ranking()
    except Exception as e:  # sin credenciales, sin red, sin permiso
        motivo = ("no se pudo abrir BigQuery para comparar la jerarquía con "
                  f"la Confiabilidad: {e!r}")
        if EXIGIR:
            pytest.fail(motivo)
        pytest.skip(motivo)
    assert store.dimension == DIMENSION_CONFIABILIDAD
    jer = J.Jerarquia.desde_yaml(
        RAIZ / "data" / "brands.alpha.yaml",
        RAIZ / "data" / "categories.alpha.yaml")
    assert J.divergencias(jer, filas, store.dimension) == {}


# ── 4 · Lo que se ve ──────────────────────────────────────────────────────

PROHIBIDO = re.compile(
    r"DEC-\d|matcher|\bpin\b|run_id|\.py\b|brand_id|category_id|_id\b|"
    r"scoring|BigQuery|calculado al vuelo|de d[oó]nde sale", re.I)


def _textos(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for k in ("texto", "aviso", "nombre"):
            if isinstance(x.get(k), str):
                yield x[k]
        for v in x.values():
            yield from _textos(v) if isinstance(v, (dict, list)) else ()
    elif isinstance(x, list):
        for v in x:
            yield from _textos(v)


def test_los_textos_de_grupo_no_traen_jerga_de_desarrollo():
    c = _cliente(G.datos(sin=("c",)))
    for bid in ("puro", "sub"):
        for t in _textos(c.get(f"/api/marca/{bid}").json()["grupo"]):
            assert not PROHIBIDO.search(t), t


# ── 5 · El correo de «opinar» no se pierde la categoría ──────────────────


def test_el_contexto_de_opinar_respeta_la_categoria_de_la_direccion():
    s = PanelStoreEstatico(G.datos())
    ctx = fb.ruta_a_contexto("#/marca/b?categoria=c2", s)
    assert (ctx.brand_id, ctx.category_id, ctx.reconocida) == ("b", "c2", True)
    ctx = fb.ruta_a_contexto("#/marca/b/superficie/chatgpt?categoria=c2", s)
    assert (ctx.category_id, ctx.plataforma) == ("c2", "chatgpt")
    assert fb.ruta_a_contexto("#/marca/b", s).category_id == "c1"
    assert fb.ruta_a_contexto("#/marca/a?categoria=c2", s).reconocida is False


# ── 6 · El front, ejecutado ───────────────────────────────────────────────


@pytest.fixture(scope="module")
def front(tmp_path_factory) -> dict:
    if shutil.which("node") is None:
        motivo = "no hay `node` para ejecutar el front"
        if EXIGIR:
            pytest.fail(motivo)
        pytest.skip(motivo)
    from segunlaia.api.panel import vistas
    from tests.api.panel.test_front_ejecutado import ARNES, _payload

    c = _cliente(G.datos(sin=("c",)))
    # El grupo parcial: falta `a`, hija directa de `puro`.
    ficha = _cliente(G.datos(sin=("a",))).get("/api/marca/puro").json()
    b = c.get("/api/marca/b?categoria=c2").json()
    carga = _payload()
    marca = dict(carga["marcas"][0])
    carga["fichaDeGrupo"] = {
        "grupo": ficha["grupo"],
        "categoriasDeLaMarca": b["categorias_de_la_marca"],
        "marcaEnVarias": {**marca, "category_id": "c2",
                          "en_varias_categorias": True},
        "marcaEnUna": {**marca, "category_id": "c1"},
    }
    carga["fichaDeGrupo"]["pantallas"] = {
        "/api/marca/b?categoria=c2": b,
        "/api/marca/b/superficie/chatgpt?categoria=c2": c.get(
            "/api/marca/b/superficie/chatgpt?categoria=c2").json(),
        "/api/marca/a": c.get("/api/marca/a").json(),
        "/api/marca/a/superficie/chatgpt": c.get(
            "/api/marca/a/superficie/chatgpt").json(),
        "/api/marca/puro": ficha,
    }
    tmp = tmp_path_factory.mktemp("front_grupo") / "panel_front_grupo.json"
    tmp.write_text(json.dumps(carga, ensure_ascii=False), encoding="utf-8")
    r = subprocess.run(["node", str(ARNES), str(tmp)], cwd=RAIZ,
                       capture_output=True, text=True)
    assert r.returncode == 0, (r.stderr or "")[-2000:]
    salida = json.loads(r.stdout)
    return {**salida["grupo"], "pantallas": salida["pantallas"]}


def test_el_front_pinta_el_grupo_con_su_aviso_y_sus_marcas(front):
    assert front["filas"] == 2                      # b y sub; a no está
    assert "Puntaje del grupo: promedio de sus 2 marcas" in front["texto"]
    assert any("Puntaje parcial" in a for a in front["avisos"])
    assert not PROHIBIDO.search(front["texto"])


def test_el_front_pide_la_ficha_con_categoria_solo_cuando_hay_varias(front):
    # Un click por origen, en este orden: una marca del grupo, el botón de la
    # OTRA categoría, una fila de lista de una marca en varias categorías, y
    # una fila de una marca en una sola.
    assert front["llamadas"] == [
        ["b", None], ["b", "c1"], ["achs", "c2"], ["achs", None]]


def test_el_front_no_ofrece_otras_categorias_si_solo_hay_una(front):
    assert front["otrasHay"] is True and front["sinOtras"] is True
    assert [b["deshabilitado"] for b in front["otrasBotones"]] == [False, True]
    # Cada botón lleva el NOMBRE de su categoría: el que no se puede pinchar
    # es el de la categoría en que ya se está.
    assert all(b["texto"].strip() for b in front["otrasBotones"])


def test_la_categoria_viaja_en_la_direccion(front):
    r = front["rutas"]
    assert r["marca"]["categoria"] == "c2" and r["marca"]["brand_id"] == "b"
    assert r["marcaSola"]["categoria"] is None
    assert r["celda"]["categoria"] == "c2" and r["celda"]["plataforma"] == "chatgpt"
    assert r["aHashMarca"] == "#/marca/b?categoria=c2"
    assert r["aHashMarcaSola"] == "#/marca/b"
    assert r["aHashCelda"] == "#/marca/b/superficie/chatgpt?categoria=c2"


def test_el_boton_de_superficie_lleva_la_categoria_solo_cuando_hay_varias(front):
    # «Ver las N respuestas» abre la celda de ESA categoría si la marca está
    # en varias; si está en una sola, la abre sin categoría.
    assert front["celdas"] == [["b", "chatgpt", "c2"], ["a", "chatgpt", None]]


def test_las_pantallas_piden_y_publican_la_categoria_cuando_hay_varias(front):
    p = front["pantallas"]
    assert p["fichaEnVarias"] == {
        "pedida": "/api/marca/b?categoria=c2", "hash": "#/marca/b?categoria=c2"}
    assert p["celda"] == {
        "pedida": "/api/marca/b/superficie/chatgpt?categoria=c2",
        "hash": "#/marca/b/superficie/chatgpt?categoria=c2"}
    # La miga de la celda vuelve a la MISMA categoría, no a la de por defecto.
    assert p["vueltaALaFicha"] == p["fichaEnVarias"]


def test_las_pantallas_de_una_marca_de_una_categoria_no_cambian(front):
    p = front["pantallas"]
    assert p["fichaDeUna"] == {"pedida": "/api/marca/a", "hash": "#/marca/a"}
    assert p["celdaDeUna"] == {
        "pedida": "/api/marca/a/superficie/chatgpt",
        "hash": "#/marca/a/superficie/chatgpt"}


def test_la_ficha_de_una_madre_pura_es_solo_el_grupo(front):
    g = front["pantallas"]["grupoPuro"]
    assert g["hash"] == "#/marca/puro"
    assert "Grupo de marcas" in g["texto"] and "Puntaje parcial" in g["texto"]
    assert g["sinAraña"] is True
    assert "posición" not in g["texto"].lower() and "percentil" not in g["texto"].lower()
    assert g["migas"].endswith("Grupo Puro")
