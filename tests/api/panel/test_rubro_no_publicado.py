"""Solo se publica lo que está en la lista del panel (`CATEGORIAS_LISTADAS`).

Qué se exige:

* **Las constantes**: la lista tiene 20 categorías, con Isapres y sin
  Alimentos; el almacén de BigQuery publica la lista (`categorias_publicadas`).
* **Una categoría no listada no existe para el panel** (las tres de
  Alimentos, construcción…): no aparece en ninguna lista ni en el buscador, y su ficha y
  toda ruta con `?categoria=` responden 404.
* **Una marca que no está en ninguna categoría listada no existe**: su ficha y
  todas sus rutas de datos responden 404, y no aparece en ninguna lista.
* **Una marca que también está en una categoría listada sigue visible ahí**,
  con sus chips recortados a lo listado.
* **Ningún grupo se publica**: la ficha de una madre pura o
  de una madre sin categoría publicada responde 404 con todas sus rutas; una
  marca publicada que es madre o hija se muestra sola, sin bloque `grupo`,
  sin madre ni hijas.
* **Una respuesta completa** (`/api/respuesta/{id}`, sin `?marca=`) de una
  categoría o una marca no publicada responde 404.
* **El almacén de BigQuery** recorta a lo publicado en TODA consulta de filas,
  con cualquier pin; sin lista declarada no recorta nada.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel import store as st
from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.jerarquia import Jerarquia
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.origenes import OficialesEnCache
from segunlaia.api.panel.store import BigQueryPanelStore, PanelStoreEstatico
from segunlaia.config import Brand
from tests.api.panel.datos_panel import _fila, _verificador_falso

PARTES = ("alimentos", "carnes-avicola", "lacteos")
NO_LISTADAS = (*PARTES, "construccion")


def _filas():
    return [
        # Alimentos: sus categorías (no listadas).
        _fila("a1", "Alimentos Uno", "alimentos", 60.0, 60.0, 100.0, 1, 2),
        _fila("mix", "Marca Mixta", "alimentos", 20.0, 20.0, 100.0, 2, 2),
        _fila("c1", "Carnes Uno", "carnes-avicola", 90.0, 90.0, 100.0, 1, 1),
        # Construcción (no listada).
        _fila("k1", "Constructora Uno", "construccion", 80.0, 80.0, 100.0, 1, 2),
        _fila("mix", "Marca Mixta", "construccion", 60.0, 60.0, 100.0, 2, 2),
        # Listadas.
        _fila("s1", "Super Uno", "supermercados", 70.0, 70.0, 100.0, 1, 3),
        _fila("mix", "Marca Mixta", "supermercados", 40.0, 40.0, 100.0, 2, 3),
        # Su config dice lácteos, pero tiene fila en una categoría listada.
        _fila("drift", "Deriva", "supermercados", 30.0, 30.0, 100.0, 3, 3),
        _fila("aq", "Asegura", "seguros", 35.0, 35.0, 100.0, 1, 1),
        # `s1` es además madre de `s2`, las dos publicadas.
        _fila("s2", "Super Dos", "supermercados", 20.0, 20.0, 100.0, 4, 4),
    ]


def _marca(bid, nombre, cats, madre=None):
    return Brand(brand_id=bid, name=nombre, aliases=[],
                 category_id=cats[0] if cats else "grupos-o-holdings",
                 categorias_extra=tuple(cats[1:]), marca_madre=madre)


#: `agro` es una marca de carnes que además agrupa a una de seguros; `pep` es
#: una madre pura cuyas hijas son de Alimentos según la config (una, `drift`,
#: tiene fila en supermercados); `gk` agrupa solo a una constructora.
#: `huerfana` no tiene categoría; `sinfila` tiene una listada sin filas.
JER = Jerarquia(
    (_marca("agro", "Agro", ["carnes-avicola"]),
     _marca("c1", "Carnes Uno", ["carnes-avicola"], "agro"),
     _marca("aq", "Asegura", ["seguros"], "agro"),
     _marca("pep", "Pep", []),
     _marca("a1", "Alimentos Uno", ["alimentos"], "pep"),
     _marca("drift", "Deriva", ["lacteos"], "pep"),
     _marca("mix", "Marca Mixta", ["alimentos", "supermercados", "construccion"]),
     _marca("s1", "Super Uno", ["supermercados"]),
     _marca("s2", "Super Dos", ["supermercados"], "s1"),
     _marca("gk", "Grupo K", []),
     _marca("k1", "Constructora Uno", ["construccion"], "gk"),
     _marca("huerfana", "Huerfana", []),
     _marca("sinfila", "Sin Fila", ["alimentos", "seguros"]),
     _marca("msf", "Madre Sin Fila", ["seguros"]),
     _marca("hsf", "Hija Sin Fila", ["seguros"], "msf")),
    {"agro": ("carnes-avicola",), "c1": ("carnes-avicola",),
     "aq": ("seguros",), "pep": (), "a1": ("alimentos",),
     "mix": ("alimentos", "supermercados", "construccion"),
     "s1": ("supermercados",), "s2": ("supermercados",),
     "drift": ("lacteos",), "gk": (),
     "k1": ("construccion",), "huerfana": (), "sinfila": ("alimentos", "seguros"),
     "msf": ("seguros",), "hsf": ("seguros",)})

RID_RUBRO, RID_MARCA_K1, RID_MARCA_S1 = "a" * 64, "b" * 64, "c" * 64


def _respuesta(rid, level, cid, bid, nombre):
    return {
        "response_id": rid, "level": level, "brand_id": bid, "category_id": cid,
        "plataforma": "chatgpt", "reactivo_id": "1.1" if level == "category" else "3.1",
        "registro": "base", "run_index": 1, "web_search": True, "captured_at": None,
        "prompt_text": "¿Qué marcas conoces?", "answer_text": f"{nombre}.",
        "fuentes": [], "menciones": [{"mencion": nombre, "pos_char": 1,
                                      "orden": 1, "veces": 1, "confianza": None}],
    }


#: Una respuesta de rubro de Alimentos que nombra a `a1`, una de marca de la
#: constructora y una de marca de una marca listada.
RESPUESTAS = {
    RID_RUBRO: _respuesta(RID_RUBRO, "category", "alimentos", None, "Alimentos Uno"),
    RID_MARCA_K1: _respuesta(RID_MARCA_K1, "brand", None, "k1", "Constructora Uno"),
    RID_MARCA_S1: _respuesta(RID_MARCA_S1, "brand", None, "s1", "Super Uno"),
}


def _cliente(listadas=st.CATEGORIAS_LISTADAS):
    store = PanelStoreEstatico(
        {"puntajes": _filas(), "respuesta_por_id": RESPUESTAS,
         # La celda de ChatGPT de las marcas no publicadas.
         "respuestas": {f"{b}|chatgpt": [RESPUESTAS[RID_RUBRO]]
                        for b in ("a1", "c1", "k1")}},
        categorias_listadas=listadas)
    app = create_panel_app(store, logos=CatalogoLogos(),
                           token_verifier=_verificador_falso, jerarquia=JER,
                           oficiales=OficialesEnCache(lambda: []))
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    return c


def _sin_lista():
    """El control: sin lista declarada se publica todo."""
    return _cliente(listadas=None)


# ── 1 · Las constantes ────────────────────────────────────────────────────


def test_isapres_reemplaza_a_alimentos_en_la_lista():
    assert "isapres" in st.CATEGORIAS_LISTADAS
    assert not set(NO_LISTADAS) & set(st.CATEGORIAS_LISTADAS)
    assert len(st.CATEGORIAS_LISTADAS) == 20  # 10 del lanzamiento + 9 del 2026-12-03 + ecommerce


def test_el_almacen_de_bigquery_publica_la_lista():
    s = BigQueryPanelStore(object(), confianza_umbral="sin_margen")
    assert set(s.categorias_publicadas) == set(st.CATEGORIAS_LISTADAS)


def test_sin_lista_declarada_no_se_recorta_nada():
    assert BigQueryPanelStore(object(), categorias_listadas=None).categorias_publicadas is None
    assert PanelStoreEstatico({"puntajes": []}).categorias_publicadas is None


# ── 2 · Ninguna lista enumera lo no listado ───────────────────────────────


def test_ni_la_lista_ni_la_grilla_traen_lo_no_listado():
    c = _cliente()
    cats = {x["category_id"] for x in c.get("/api/categorias").json()["categorias"]}
    grilla = {t["category_id"] for t in c.get("/api/grilla").json()["categorias"]}
    assert cats == grilla == {"supermercados", "seguros"}


def test_la_pagina_de_rubros_y_su_buscador_no_ven_lo_no_listado():
    j = _cliente().get("/api/categorias/orden").json()
    assert {c["category_id"] for c in j["categorias"]} == {"supermercados", "seguros"}
    marcas = {m["brand_id"] for c in j["categorias"] for m in c["marcas"]}
    assert marcas == {"s1", "s2", "mix", "drift", "aq"}


# ── 3 · Sus rutas: 404 ────────────────────────────────────────────────────


@pytest.mark.parametrize("cid", NO_LISTADAS)
def test_la_ficha_de_una_categoria_no_listada_y_su_categoria_responden_404(cid):
    c = _cliente()
    assert c.get(f"/api/categoria/{cid}").status_code == 404
    assert c.get(f"/api/categorias/orden?categoria={cid}").status_code == 404
    assert c.get(f"/api/marca/mix?categoria={cid}").status_code == 404
    assert c.get(f"/api/marca/mix/cartera?categoria={cid}").status_code == 404
    assert c.get(f"/api/marca/mix/cualitativa?categoria={cid}").status_code == 404


def test_sin_lista_la_categoria_no_listada_responde():
    c = _sin_lista()
    assert c.get("/api/categoria/construccion").status_code == 200
    assert c.get("/api/categorias/orden?categoria=construccion").status_code == 200


RUTAS_DE_MARCA = (
    "/api/marca/{b}",
    "/api/marca/{b}/fuentes",
    "/api/marca/{b}/cartera",
    "/api/marca/{b}/cartera/fuentes",
    "/api/marca/{b}/cualitativa",
    "/api/marca/{b}/superficie/chatgpt",
    "/api/marca/{b}/respuestas/opciones",
    "/api/marca/{b}/respuestas?plataforma=chatgpt&pregunta=1.1",
)


@pytest.mark.parametrize("ruta", RUTAS_DE_MARCA)
@pytest.mark.parametrize("bid", ["a1", "c1", "k1"])
def test_una_marca_sin_categoria_listada_responde_404_en_todas_sus_rutas(ruta, bid):
    assert _cliente().get(ruta.format(b=bid)).status_code == 404


@pytest.mark.parametrize("ruta", RUTAS_DE_MARCA)
def test_sin_lista_las_mismas_rutas_responden(ruta):
    """El control: lo que da 404 arriba es la lista, no el fixture."""
    assert _sin_lista().get(ruta.format(b="k1")).status_code == 200


def test_una_marca_no_publicada_no_abre_una_respuesta_con_su_resaltado():
    assert _cliente().get(f"/api/respuesta/{RID_MARCA_S1}?marca=k1").status_code == 404
    assert _sin_lista().get(f"/api/respuesta/{RID_MARCA_S1}?marca=k1").status_code == 200


@pytest.mark.parametrize("rid", [RID_RUBRO, RID_MARCA_K1])
def test_una_respuesta_de_lo_no_publicado_responde_404(rid):
    assert _cliente().get(f"/api/respuesta/{rid}").status_code == 404
    assert _sin_lista().get(f"/api/respuesta/{rid}").status_code == 200


def test_una_respuesta_de_una_marca_publicada_responde():
    assert _cliente().get(f"/api/respuesta/{RID_MARCA_S1}").status_code == 200


# ── 4 · La marca que también está en una categoría listada ────────────────


def test_la_marca_compartida_sigue_visible_con_sus_chips_recortados():
    c = _cliente()
    f = c.get("/api/marca/mix").json()
    # Sin la lista abriría en construcción (60), su mayor puntaje.
    assert f["category_id"] == "supermercados"
    assert f.get("categorias_de_la_marca") is None
    sup = c.get("/api/categoria/supermercados").json()
    marcas = {m["brand_id"]: m for b in sup["bandas"] for m in b["marcas"]}
    assert set(marcas) == {"s1", "s2", "mix", "drift"}
    assert "en_varias_categorias" not in marcas["mix"]
    grilla = c.get("/api/grilla").json()
    lista = next(t for t in grilla["categorias"] if t["category_id"] == "supermercados")
    assert "en_varias_categorias" not in next(
        m for m in lista["lista"] if m["brand_id"] == "mix")
    assert c.get("/api/marca/mix/fuentes").status_code == 200


def test_sin_lista_la_marca_compartida_tiene_sus_chips():
    f = _sin_lista().get("/api/marca/mix").json()
    ids = {x.get("id", x.get("category_id")) for x in f["categorias_de_la_marca"]}
    assert {f["category_id"]} | ids == {"supermercados", "construccion", "alimentos"}


def test_una_marca_con_fila_listada_se_sirve_aunque_su_config_no_lo_este():
    c = _cliente()
    assert c.get("/api/marca/drift").json()["category_id"] == "supermercados"
    assert c.get("/api/marca/drift/cualitativa").status_code == 200


@pytest.mark.parametrize("bid", ["sinfila", "hsf"])
def test_una_marca_sin_filas_con_una_categoria_listada_no_cambia(bid):
    assert _cliente().get(f"/api/marca/{bid}/cualitativa").status_code == 200


def test_una_marca_sin_ninguna_categoria_no_se_publica():
    assert _cliente().get("/api/marca/huerfana/cualitativa").status_code == 404
    assert _sin_lista().get("/api/marca/huerfana/cualitativa").status_code == 200


# ── 5 · Los grupos no se publican ─────────────────────────────────────────


RUTAS_DE_GRUPO = ("/api/marca/{b}", "/api/marca/{b}/fuentes", "/api/marca/{b}/cualitativa",
                  "/api/marca/{b}/cartera", "/api/marca/{b}/respuestas/opciones")


@pytest.mark.parametrize("ruta", RUTAS_DE_GRUPO)
@pytest.mark.parametrize("grupo", ["agro", "pep", "gk", "msf"])
def test_ningun_grupo_sin_fila_publicada_se_publica(grupo, ruta):
    """`agro` tiene una hija publicada (`aq`); `pep` y `gk` son madres puras;
    `msf` tiene una categoría listada en la config, pero ninguna fila."""
    assert _cliente().get(ruta.format(b=grupo)).status_code == 404


@pytest.mark.parametrize("grupo", ["agro", "pep", "gk", "msf"])
def test_sin_lista_los_grupos_se_publican(grupo):
    assert _sin_lista().get(f"/api/marca/{grupo}").status_code == 200


def test_una_madre_publicada_se_muestra_sola():
    f = _cliente().get("/api/marca/s1").json()
    assert f["category_id"] == "supermercados"
    assert "grupo" not in f
    assert f["jerarquia"] == {"madre": None, "hijas": []}
    assert "Super Dos" not in str({k: v for k, v in f.items() if k != "ranking"})


def test_sin_lista_la_madre_publicada_trae_su_grupo():
    f = _sin_lista().get("/api/marca/s1").json()
    assert "grupo" in f
    assert [h["brand_id"] for h in f["jerarquia"]["hijas"]] == ["s2"]


@pytest.mark.parametrize("hija", ["s2", "aq", "drift"])
def test_una_hija_publicada_no_nombra_a_su_madre(hija):
    f = _cliente().get(f"/api/marca/{hija}").json()
    assert f["jerarquia"] == {"madre": None, "hijas": []}
    assert "grupo" not in f


def test_sin_lista_la_hija_publicada_nombra_a_su_madre():
    assert _sin_lista().get("/api/marca/s2").json()["jerarquia"]["madre"]["brand_id"] == "s1"


# ── 6 · El almacén de BigQuery ────────────────────────────────────────────


class ClienteConFilas:
    def __init__(self):
        self.consultas: list[tuple[str, dict]] = []

    def query(self, sql, job_config=None):  # noqa: ANN001
        params = {p.name: getattr(p, "value", getattr(p, "values", None))
                  for p in (job_config.query_parameters if job_config else [])}
        self.consultas.append((sql, params))
        return [{}]


def _consultas_de_filas(s):
    s.ranking()
    s.ranking("banca")
    s.marca("bci")
    s.categorias_de_marca("bci")


@pytest.mark.parametrize("pin", [
    {"confianza_umbral": "sin_margen"},
    {"escenario_pesos": "D", "confianza_umbral": "90"}])
def test_toda_consulta_de_filas_recorta_a_lo_publicado_con_cualquier_pin(pin):
    c = ClienteConFilas()
    _consultas_de_filas(BigQueryPanelStore(c, **pin))
    assert len(c.consultas) == 4
    for sql, params in c.consultas:
        assert "category_id IN UNNEST(@categorias_publicadas)" in sql, sql[:160]
        assert set(params["categorias_publicadas"]) == set(st.CATEGORIAS_LISTADAS)


def test_sin_lista_ninguna_consulta_recorta_a_lo_publicado():
    c = ClienteConFilas()
    _consultas_de_filas(BigQueryPanelStore(c, categorias_listadas=None))
    for sql, params in c.consultas:
        assert "categorias_publicadas" not in sql and "categorias_publicadas" not in params


def test_las_categorias_de_la_procedencia_no_se_recortan():
    """`categorias()` da la fecha de la corrida entera (C22 §6): no se recorta;
    la lista la filtra el panel."""
    c = ClienteConFilas()
    BigQueryPanelStore(c).categorias()
    assert "categorias_publicadas" not in c.consultas[0][0]


# ── 7 · El ícono de cada categoría publicada ──────────────────────────────


def test_cada_categoria_listada_tiene_su_icono_en_la_lista_de_rubros():
    """Sin ícono propio, la fila sale con el genérico (cuatro cuadrados)."""
    import re
    from pathlib import Path

    js = (Path(st.__file__).parent / "static" / "rubros.js").read_text(encoding="utf-8")
    bloque = js[js.index("const ICONOS = {"):js.index("const ICONO_GENERICO")]
    con_icono = set(re.findall(r'^\s*"([a-z-]+)":\s*\[', bloque, re.M))
    assert set(st.CATEGORIAS_LISTADAS) <= con_icono, (
        set(st.CATEGORIAS_LISTADAS) - con_icono)


# ── 8 · Las fuentes nombran al grupo como texto ───────────────────────────


def test_la_seccion_de_fuentes_no_enlaza_a_ninguna_ficha():
    """Las fuentes aplican nombran a las marcas del grupo, pero como
    texto: un enlace a la ficha de una marca o de un
    grupo no publicado sería un 404 a la vista."""
    from pathlib import Path

    js = (Path(st.__file__).parent / "static" / "app.js").read_text(encoding="utf-8")
    seccion = js[js.index("function pintarFuentes("):js.index("const ordenarOficiales")]
    for enlace in ("verMarca(", "#/marca/", "irA(", "location.hash"):
        assert enlace not in seccion, enlace
