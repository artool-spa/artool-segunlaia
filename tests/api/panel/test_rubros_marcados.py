"""La grilla del panel interno marca los rubros publicados y los candidatos
a publicar; el sitio público no marca nada.

* **Servidor:** `/api/categorias/orden` lleva `publicacion` («publicado» o
  «candidato») solo en el panel interno (`modo_interno`), y solo en los rubros
  que corresponde (`store.publicacion_de`). El sitio público y los hosts con
  login sin modo interno no lo reciben.
* **La lista de candidatos del código** (`store.CATEGORIAS_CANDIDATAS`, la
  siembra y el respaldo de la que edita Administración) no se cruza con
  `CATEGORIAS_LISTADAS` y sus ids son del catálogo. De los diez del
  2026-12-03 se publicaron nueve ese día y `ecommerce` el 2026-12-04: no
  queda ninguno. Un id que no está no rompe nada.

La pantalla (clases, bordes y leyenda) la mira `test_panel_interno_navegador.py`.
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from segunlaia.api.panel import store as st
from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.panel import datos_ficha as F

RAIZ = Path(__file__).resolve().parents[3]
#: Los rubros en que se divide `energia-electrica` (rama del complemento de
#: noviembre): todavía no están en el catálogo de esta rama.
ELECTRICOS = {"distribucion-electrica", "generacion-electrica", "transmision-electrica"}
AUTH = {"Authorization": "Bearer x"}


def _app(*, interno: bool, publico: bool, listadas=None):
    return create_panel_app(
        PanelStoreEstatico(F.datos(), categorias_listadas=listadas), logos=CatalogoLogos(),
        token_verifier=lambda _t: {"email": "local@ejemplo.org", "email_verified": True},
        resolutor=F.resolutor_del_equipo_y_altas(()),
        jerarquia=F.jerarquia(), oficiales=F.Oficiales(),
        store_confiabilidad=PanelStoreEstatico(F.datos_de_confiabilidad(), categorias_listadas=listadas),
        store_recomendacion=PanelStoreEstatico(F.datos_de_recomendacion(), categorias_listadas=listadas),
        portada_publica=publico, modo_interno=interno)


def _orden(app) -> list[dict]:
    r = TestClient(app).get("/api/categorias/orden", headers=AUTH)
    assert r.status_code == 200, r.text
    return r.json()["categorias"]


# ── Servidor ─────────────────────────────────────────────────────────────

def test_el_panel_interno_marca_publicados_y_candidatos(monkeypatch) -> None:
    # El fixture trae a Universidades, que ya no es candidata: se le da la marca.
    monkeypatch.setattr(st, "CATEGORIAS_CANDIDATAS", (*st.CATEGORIAS_CANDIDATAS, "universidades"))
    marcas = {c["category_id"]: c.get("publicacion") for c in _orden(_app(interno=True, publico=False))}
    # El fixture trae uno de cada clase: Banca (publicada), Universidades
    # (candidata) y Administradoras de inversión (ninguna).
    assert marcas == {"banca": "publicado", "universidades": "candidato",
                      "administradoras-de-inversion": None}


def test_un_rubro_sin_marca_no_lleva_el_campo() -> None:
    sin = [c for c in _orden(_app(interno=True, publico=False))
           if c["category_id"] == "administradoras-de-inversion"]
    assert sin and "publicacion" not in sin[0]


@pytest.mark.parametrize("cual", ["publico", "login_sin_modo_interno"])
def test_fuera_del_panel_interno_no_se_marca_nada(cual) -> None:
    app = (_app(interno=False, publico=True, listadas=st.CATEGORIAS_LISTADAS)
           if cual == "publico" else _app(interno=False, publico=False))
    cats = _orden(app)
    assert cats, "sin rubros no se prueba nada"
    assert [c["category_id"] for c in cats if "publicacion" in c] == []


def test_el_sitio_publico_no_se_marca_aunque_todo_fuera_publicado(monkeypatch) -> None:
    """Aunque cada rubro fuera publicado, la respuesta pública es la misma:
    no depende de la marca."""
    app = _app(interno=False, publico=True, listadas=st.CATEGORIAS_LISTADAS)
    antes = TestClient(app).get("/api/categorias/orden", headers=AUTH).json()
    monkeypatch.setattr(st, "publicacion_de", lambda _cid: "publicado")
    despues = TestClient(app).get("/api/categorias/orden", headers=AUTH).json()
    assert despues == antes
    assert all("publicacion" not in c for c in despues["categorias"])


# ── La lista ─────────────────────────────────────────────────────────────

def test_publicacion_de() -> None:
    for c in st.CATEGORIAS_LISTADAS:
        assert st.publicacion_de(c) == "publicado"
    for c in st.CATEGORIAS_CANDIDATAS:
        assert st.publicacion_de(c) == "candidato"
    assert st.publicacion_de("no-existe") is None
    assert st.publicacion_de("comercio-electronico") is None


def test_candidatos_y_publicados_no_se_cruzan() -> None:
    assert not set(st.CATEGORIAS_CANDIDATAS) & set(st.CATEGORIAS_LISTADAS)
    assert len(set(st.CATEGORIAS_CANDIDATAS)) == len(st.CATEGORIAS_CANDIDATAS)


def test_universidades_y_energia_electrica_no_son_candidatos() -> None:
    for c in ("universidades", "energia-electrica"):
        assert c not in st.CATEGORIAS_CANDIDATAS
        assert st.publicacion_de(c) is None


#: Los nueve candidatos del 2026-12-03 que se publicaron ese día.
PUBLICADOS_EL_3_DE_DICIEMBRE = {
    "forestal-celulosa", "estaciones-servicio", "gas", "sanitarias",
    "aerolineas", "courier-logistica", *ELECTRICOS}


def test_los_candidatos_son_los_pedidos() -> None:
    # Ya no queda ninguno: ecommerce se publicó el 2026-12-04.
    assert st.CATEGORIAS_CANDIDATAS == ()


def test_ecommerce_es_publicado_aunque_la_lista_vigente_lo_traiga() -> None:
    assert "ecommerce" in st.CATEGORIAS_LISTADAS
    assert st.publicacion_de("ecommerce") == "publicado"
    assert st.publicacion_de("ecommerce", ("ecommerce",)) == "publicado"


def test_los_nueve_publicados_dejaron_de_ser_candidatos() -> None:
    assert PUBLICADOS_EL_3_DE_DICIEMBRE <= set(st.CATEGORIAS_LISTADAS)
    for c in PUBLICADOS_EL_3_DE_DICIEMBRE:
        assert st.publicacion_de(c) == "publicado"
        # Aunque la lista vigente (Firestore) todavía los traiga.
        assert st.publicacion_de(c, tuple(PUBLICADOS_EL_3_DE_DICIEMBRE)) == "publicado"


def test_los_candidatos_son_del_catalogo_salvo_los_electricos_por_venir() -> None:
    cat = yaml.safe_load((RAIZ / "data/categories.alpha.yaml").read_text(encoding="utf-8"))
    ids = {c["category_id"] for c in cat["categories"]}
    faltan = set(st.CATEGORIAS_CANDIDATAS) - ids
    assert faltan <= ELECTRICOS, faltan
