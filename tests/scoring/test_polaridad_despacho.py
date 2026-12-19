"""Despacho del juicio de anclas: selección, `--seco` y `--tope-usd`.

Nada acá llama a un proveedor ni a BigQuery: `secreto` y `PB.despachar`
son dobles que FALLAN si se los llama, y BigQuery se reemplaza por lo que
devuelven `traer`, `ya_pagado` y `anclas_faltantes`.

Lo que se fija:
* `--matcher-version` llega a `traer` y es obligatorio, sin default (regla de
  `test_matcher_version_explicita`);
* `--solo-faltantes-indice` pide solo las respuestas con anclas que exige la
  guardia `FaltanJuicios` (misma lógica: `faltan_out`), y cobra la respuesta
  entera;
* `--seco` imprime el plan y no toca proveedores ni secretos;
* `--tope-usd` aborta (código 3) antes de despachar si el estimado lo supera.
"""
from __future__ import annotations

import pytest

from segunlaia.scoring import polaridad as P
from segunlaia.scoring import polaridad_batch as PB
from scripts import dimension_alpha as DA
from scripts import polaridad_piloto as PP

M6 = "alias-v6+u-aaaaaaaaaaaa"


def _caso(rid, pos=(6, 13), reactivo="1.3"):
    texto = "Hola acme y beta " + "x" * 30
    ms = tuple(P.MencionCaso(brand_id=b, marca_nombre=b, mencion=b,
                             pos_char=p, mencion_id=f"{rid}-{b}")
               for b, p in zip(("acme", "beta"), pos))
    return P.RespuestaCaso(response_id=rid, run_id=PP.RUN_ID,
                           reactivo_id=reactivo, platform="chatgpt",
                           categoria="cat-a", answer_text=texto,
                           menciones=ms, matcher_version=M6)


@pytest.fixture
def mundo(monkeypatch):
    """Tres respuestas; solo r1 y r2 tienen anclas exigidas."""
    visto = {"matcher": [], "secretos": 0, "despachos": 0}
    casos = [_caso("r1"), _caso("r2"), _caso("r3")]

    def traer(reactivos, matcher):
        visto["matcher"].append(matcher)
        return [c for c in casos if c.reactivo_id in reactivos]

    def secreto(nombre):
        visto["secretos"] += 1
        raise AssertionError("se pidió un secreto: no debía llamarse")

    def despachar(*a, **k):
        visto["despachos"] += 1
        raise AssertionError("se despachó a un proveedor")

    monkeypatch.setattr(PP, "_cliente", lambda: object())
    monkeypatch.setattr(PP, "traer", traer)
    monkeypatch.setattr(PP, "ya_pagado", lambda c: set())
    monkeypatch.setattr(PP, "secreto", secreto)
    monkeypatch.setattr(PB, "despachar", despachar)
    monkeypatch.setattr(DA, "anclas_faltantes",
                        lambda *a, **k: ([("r1", "acme", 6),
                                          ("r2", "beta", 13)], ("1.3",)))
    return visto


def _args(**kw):
    base = dict(matcher_version=M6, solo_faltantes_indice=False,
                seco=False, tope_usd=None, limite=0, reactivos=["1.3"],
                etiqueta="t")
    base.update(kw)
    return type("A", (), base)()


# ---------------------------------------------------------------- selección

def test_sin_flag_el_alcance_es_el_de_hoy(mundo):
    casos, exig = PP._casos_del_despacho(object(), _args())
    assert [c.response_id for c in casos] == ["r1", "r2", "r3"]
    assert exig == frozenset()


def test_el_matcher_por_argumento_llega_a_traer(mundo):
    PP._casos_del_despacho(object(), _args(matcher_version=M6))
    assert mundo["matcher"] == [M6]


def test_solo_faltantes_trae_solo_las_respuestas_con_ancla_exigida(mundo):
    casos, exig = PP._casos_del_despacho(
        object(), _args(solo_faltantes_indice=True, matcher_version=M6))
    assert [c.response_id for c in casos] == ["r1", "r2"]
    assert exig == {("r1", "acme", 6), ("r2", "beta", 13)}
    # la respuesta se cobra ENTERA: las dos menciones de cada una
    assert all(len(c.menciones) == 2 for c in casos)


def test_ancla_exigida_que_traer_no_ve_para_la_corrida(mundo, monkeypatch):
    monkeypatch.setattr(DA, "anclas_faltantes",
                        lambda *a, **k: ([("r1", "acme", 99)], ("1.3",)))
    with pytest.raises(SystemExit, match="no están en las respuestas"):
        PP._casos_del_despacho(object(), _args(solo_faltantes_indice=True))


def test_faltan_out_es_la_misma_guardia_de_FaltanJuicios():
    """`faltan_out` vuelca las que la guardia contaría, y no levanta."""
    from segunlaia.scoring.visibilidad import Respuesta
    r = Respuesta(response_id="r1", platform="chatgpt",
                  menciones={"a": 10, "otra": 5}, grupos_lista=(),
                  polaridades={})
    por_cat = {"cat-a": ["a"]}
    with pytest.raises(DA.FaltanJuicios, match="faltan 1 anclas"):
        DA.adjuntar_polaridades({"cat-a": [(1, r)]}, [], por_cat)
    out = []
    DA.adjuntar_polaridades({"cat-a": [(1, r)]}, [], por_cat, faltan_out=out)
    assert out == [("r1", "a", 10)]       # la de otra categoría no se exige


def test_faltan_out_trae_todas_no_solo_la_primera():
    from segunlaia.scoring.visibilidad import Respuesta
    rs = [(1, Respuesta(response_id=f"r{i}", platform="chatgpt",
                        menciones={"a": 10, "b": 20}, grupos_lista=(),
                        polaridades={})) for i in (1, 2)]
    out = []
    DA.adjuntar_polaridades({"cat-a": rs}, [], {"cat-a": ["a", "b"]},
                            faltan_out=out)
    assert len(out) == 4


def test_anclas_faltantes_usa_la_guardia_y_los_reactivos_de_la_formula(
        monkeypatch):
    from segunlaia.scoring.visibilidad import Respuesta
    r = Respuesta(response_id="r1", platform="chatgpt",
                  menciones={"a": 10}, grupos_lista=(), polaridades={})
    monkeypatch.setattr(DA.CAT, "cargar_universo", lambda d: ([], []))
    monkeypatch.setattr(DA.CAT, "marcas_por_categoria",
                        lambda b, c: {"cat-a": ["a"]})
    monkeypatch.setattr(DA, "cargar_corpus",
                        lambda *a, **k: {"cat-a": [(1, r)]})
    monkeypatch.setattr(DA, "cargar_polaridades", lambda *a, **k: [])
    faltan, reactivos = DA.anclas_faltantes(
        object(), "p", "d", "run", M6)
    assert faltan == [("r1", "a", 10)] and reactivos == ("1.3",)


# --------------------------------------------------------------------- plan

def test_el_plan_cuenta_respuestas_anclas_y_costo(mundo):
    casos, exig = PP._casos_del_despacho(
        object(), _args(solo_faltantes_indice=True))
    plan = PP.plan_despacho(casos, set(), PP.tasas_proyectadas(
        PP.cargar_tasas()), exig)
    assert plan["respuestas"] == 2 and plan["exigidas"] == 2
    assert plan["menciones"] == 4
    corren = {j.modelo for j in P.jueces_de("chatgpt")}
    assert set(plan["por_juez"]) == {j.modelo for j in P.JUECES_PILOTO}
    for m, j in plan["por_juez"].items():
        if m not in corren:
            # Regla de familia: el juez de la casa no se pide ni se cobra.
            assert (j["respuestas"], j["usd_batch"]) == (0, 0), m
            continue
        assert (j["respuestas"], j["menciones"],
                j["exigidas_cubiertas"]) == (2, 4, 2)
        assert j["usd_directo"] > j["usd_batch"] > 0
    assert plan["total_usd"] == pytest.approx(
        sum(j["usd_batch"] for j in plan["por_juez"].values()))


def test_lo_ya_pagado_por_un_juez_no_se_le_cobra(mundo):
    casos = [_caso("r1")]
    j0, j1 = P.jueces_de("chatgpt")[:2]
    pagado = {(P.ancla_id(PP.RUN_ID, "r1", b, p), P.juez_version(j0))
              for b, p in (("acme", 6), ("beta", 13))}
    plan = PP.plan_despacho(casos, pagado, PP.tasas_proyectadas(
        PP.cargar_tasas()))
    assert plan["por_juez"][j0.modelo]["respuestas"] == 0
    assert plan["por_juez"][j0.modelo]["usd_batch"] == 0
    assert plan["por_juez"][j1.modelo]["respuestas"] == 1


# --------------------------------------------------------------- seco / tope

def test_seco_imprime_el_plan_y_no_llama_a_nada(mundo, capsys):
    rc = PP.despachar(_args(solo_faltantes_indice=True, seco=True))
    assert rc == 0
    salida = capsys.readouterr().out
    assert "PLAN · 2 respuestas" in salida and "TOTAL batch" in salida
    assert "no se llamó a ningún proveedor" in salida
    assert mundo["secretos"] == 0 and mundo["despachos"] == 0


def test_tope_vencido_aborta_antes_de_pedir_secretos(mundo, capsys):
    rc = PP.despachar(_args(solo_faltantes_indice=True, tope_usd=0.0001))
    assert rc == 3
    assert "ABORTADO" in capsys.readouterr().out
    assert mundo["secretos"] == 0 and mundo["despachos"] == 0


def test_tope_holgado_deja_pasar_hasta_el_secreto(mundo):
    """Con tope suficiente sí se intenta despachar: el doble falla ahí."""
    with pytest.raises(AssertionError, match="secreto"):
        PP.despachar(_args(solo_faltantes_indice=True, tope_usd=100.0))
    assert mundo["secretos"] == 1


def test_main_seco_solo_no_necesita_despachar(mundo, monkeypatch, capsys):
    assert PP.main(["--seco", "--solo-faltantes-indice",
                    "--matcher-version", M6]) == 0
    assert "PLAN" in capsys.readouterr().out
    assert mundo["matcher"] == [M6]


def test_sin_matcher_version_el_script_no_corre(capsys):
    with pytest.raises(SystemExit) as e:
        PP.main(["--seco"])
    assert e.value.code == 2
    assert "--matcher-version" in capsys.readouterr().err
