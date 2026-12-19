"""El color de la mención en «Las respuestas de la IA» (`clase_de_mencion`).

En Confiabilidad (1.3) y Recomendación espontánea (1.2 y 1.4) el resaltado de
la marca toma la clase con que la respuesta entró al ranking; en las demás
preguntas, un amarillo propio. Lo que se mide:

1. La traducción valor → clase es la del ranking: cada valor que los jueces
   pueden emitir tiene clase (salvo `pendiente`) y el signo coincide con el
   de la fórmula; la columna y los reactivos son los de su `fuente`.
2. La consulta lleva el predicado del scoring (corrida, marca, pregunta,
   plataforma, sin eliminadas) y lee la vista de su pregunta.
3. El endpoint: clase por respuesta, `title` en cada `<mark>`, leyenda solo
   en las tres preguntas, el amarillo general en las demás, y el caso sin
   clase no afirma ninguna.
"""
from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel import clase_de_mencion as C
from segunlaia.api.panel import vista_ai_mode as V
from segunlaia.api.panel import vistas
from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.markdown import Resaltado, render
from segunlaia.api.panel.store import BigQueryPanelStore, PanelStoreEstatico
from tests.api.panel import datos_ai_mode as D
from tests.api.panel.altas_falsas import resolutor_del_equipo_y_altas
from tests.api.panel.datos_clase_de_mencion import CLASES, datos as _datos
from tests.api.panel.datos_panel import DATOS
from tests.api.panel.datos_respuestas import BID, _fila

TOKENS = {"t": {"email": "miembro-1@ejemplo.org", "email_verified": True}}


def _verificador(token: str) -> dict:
    if token not in TOKENS:
        raise ValueError("token inválido")
    return TOKENS[token]


class _Contador(PanelStoreEstatico):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.pedidas: list[tuple] = []

    def clases_de_mencion(self, *a):
        self.pedidas.append(a)
        return super().clases_de_mencion(*a)


def _cliente(store=None) -> TestClient:
    c = TestClient(create_panel_app(
        store or PanelStoreEstatico(_datos()), logos=CatalogoLogos(),
        token_verifier=_verificador, resolutor=resolutor_del_equipo_y_altas([])))
    c.headers.update({"Authorization": "Bearer t"})
    return c


def _pedir(c, pregunta, plataforma="chatgpt") -> dict:
    r = c.get(f"/api/marca/{BID}/respuestas",
              params={"plataforma": plataforma, "pregunta": pregunta})
    assert r.status_code == 200, r.text
    return r.json()


def _marks(html: str) -> list[str]:
    return re.findall(r"<mark [^>]*>", html)


# ── 1 · La traducción es la del ranking ──────────────────────────────────


def test_las_tres_preguntas_son_las_de_las_formulas_con_polaridad() -> None:
    from segunlaia.scoring import formula as F

    conf = F.de_dimension("confiabilidad")
    rec = F.de_dimension("recomendacion_espontanea")
    assert set(C.FUENTE) == set(conf.reactivos) | set(rec.reactivos)
    for r in conf.reactivos:
        assert C.FUENTE[r] == ("polaridad",
                               conf.regla_signo.fuente.split(".")[1])
    for r in rec.reactivos:
        assert C.FUENTE[r] == ("recomendacion",
                               rec.regla_etiqueta.fuente.split(".")[1])


def test_cada_valor_de_los_jueces_tiene_clase_y_el_signo_coincide() -> None:
    """Un valor nuevo del dominio no puede caer sin clase en silencio, y
    «positiva» y «negativa» son exactamente los signos +1 y −1 del
    ranking."""
    from segunlaia.scoring import formula as F
    from segunlaia.scoring import polaridad as P

    conf = F.de_dimension("confiabilidad").regla_signo
    rec = F.de_dimension("recomendacion_espontanea").regla_etiqueta
    for r, dominio in P.DOMINIO_P6.items():
        mapa = C.CLASE_DE_VALOR[r]
        assert set(mapa) == set(dominio), r
        assert set(mapa.values()) == set(C.CLASES), r
        for valor, clase in mapa.items():
            if r == "1.3":
                signo = (conf.signo(valor) if valor not in conf.excluidas
                         else None)
            else:
                signo = rec.signo(valor, r) if valor not in rec.excluidas else None
            if clase == "positiva":
                assert signo == 1, (r, valor)
            elif clase == "negativa":
                assert signo == -1, (r, valor)
            elif clase == "mixta":
                assert signo == 0, (r, valor)
            else:  # neutra: fuera del promedio
                assert signo is None, (r, valor)


@pytest.mark.parametrize("valor", [None, "pendiente", "inventado", ""])
def test_sin_fila_o_sin_juicio_es_sin_clase(valor) -> None:
    for r in ("1.2", "1.3", "1.4"):
        assert C.clase(r, valor) == C.SIN_CLASE


def test_otra_pregunta_es_general_aunque_traiga_un_valor() -> None:
    assert C.clase("1.1", "positivo") == C.GENERAL
    assert C.clase("4.1", None) == C.GENERAL
    assert C.leyenda("1.1") is None


def test_la_leyenda_dice_siempre_las_cuatro() -> None:
    for r in ("1.2", "1.3", "1.4"):
        ley = C.leyenda(r)
        assert [i["id"] for i in ley["items"]] == list(C.CLASES)
        assert [i["nombre"] for i in ley["items"]] == [
            "Positiva", "Negativa", "Mixta", "Neutra"]
        assert all(i["descripcion"] for i in ley["items"])
    assert not C.resalta(C.SIN_CLASE)
    assert all(C.resalta(c) for c in (*C.CLASES, C.GENERAL))


# ── 2 · La consulta ──────────────────────────────────────────────────────


class _Captura(BigQueryPanelStore):
    def __init__(self, filas=()):
        super().__init__(client=None)
        self.sqls: list[tuple[str, dict]] = []
        self._filas = list(filas)

    def _q(self, sql, **extra):
        self.sqls.append((sql, extra))
        return self._filas


@pytest.mark.parametrize("reactivo,vista,columna", [
    ("1.3", "polaridad_consenso_p6", "polaridad"),
    ("1.2", "recomendacion_consenso_p6", "etiqueta"),
    ("1.4", "recomendacion_consenso_p6", "etiqueta"),
])
def test_la_consulta_lleva_el_predicado_del_ranking(reactivo, vista, columna) -> None:
    s = _Captura([{"response_id": "x", "valor": "mixta"}])
    assert s.clases_de_mencion("bci", "chatgpt", reactivo) == {"x": "mixta"}
    (sql, extra), = s.sqls
    plano = " ".join(sql.split())
    assert re.search(rf"FROM `[^`]*\.{vista}`", plano), plano
    assert f"SELECT response_id, {columna} AS valor" in plano
    for p in ("run_id = @run_id", "brand_id = @brand_id",
              "reactivo_id = @reactivo_id", "platform = @plataforma",
              "NOT mencion_eliminada"):
        assert p in plano, p
    assert extra == {"brand_id": "bci", "plataforma": "chatgpt",
                     "reactivo_id": reactivo}


def test_una_pregunta_sin_polaridad_no_tiene_consulta() -> None:
    with pytest.raises(KeyError):
        _Captura().clases_de_mencion("bci", "chatgpt", "1.1")


def test_el_store_estatico_filtra_marca_plataforma_pregunta_y_eliminadas() -> None:
    s = PanelStoreEstatico(_datos())
    assert s.clases_de_mencion(BID, "chatgpt", "1.3") == {
        "ch3-1": "positivo", "ch3-2": "mixto", "ch3-3": "pendiente"}
    assert s.clases_de_mencion(BID, "gemini", "1.3") == {}
    assert s.clases_de_mencion(BID, "chatgpt", "1.2") == {
        "ch2-1": "desaconsejada"}


# ── 3 · El endpoint ──────────────────────────────────────────────────────


def test_cada_respuesta_de_1_3_lleva_la_clase_de_su_fila() -> None:
    d = _pedir(_cliente(), "1.3")
    por_id = {r["response_id"]: r for r in d["respuestas"]}
    esperado = {"ch3-1": "positiva", "ch3-2": "mixta"}
    for rid, clase in esperado.items():
        r = por_id[rid]
        assert r["clase_mencion"] == {"id": clase, "nombre": C.ROTULO[clase]}
        marks = _marks(r["html"])
        assert marks, rid
        for m in marks:
            assert f'class="mencion mencion-{clase}"' in m, (rid, m)
            assert f'title="{C.ROTULO[clase]}"' in m, (rid, m)
    # Sin clase la marca está nombrada pero no se resalta: ni `<mark>`, ni
    # contorno, ni rótulo, ni clase en el payload.
    for rid in ("ch3-3",    # pendiente
                "ch3-4",    # eliminada
                "ch3-5"):   # la fila es de otra marca
        r = por_id[rid]
        assert r["aparece"] is True, rid
        assert r["clase_mencion"] is None, rid
        assert "<mark" not in r["html"] and "Mutual de Seguridad" in r["html"], rid
        assert r["menciones"], rid
    # Sin mención no hay clase que decir.
    assert por_id["ch3-6"]["clase_mencion"] is None
    assert not _marks(por_id["ch3-6"]["html"])


def test_varias_menciones_de_la_marca_llevan_el_mismo_color() -> None:
    texto = ("Mutual de Seguridad lidera; además, Mutual de Seguridad "
             "tiene la red más amplia.")
    fila = _fila("ch3-1", "chatgpt", "1.3", 1, level="category", texto=texto)
    fila["menciones"] = [
        {"mencion": "Mutual de Seguridad", "pos_char": 1, "orden": 1,
         "veces": 2, "confianza": "bajo"},
        {"mencion": "Mutual de Seguridad", "pos_char": texto.rfind("Mutual") + 1,
         "orden": 1, "veces": 2, "confianza": "bajo"}]
    datos = {**DATOS, "respuestas_crudas": [fila],
             "clases_de_mencion": CLASES}
    r, = _pedir(_cliente(PanelStoreEstatico(datos)), "1.3")["respuestas"]
    marks = _marks(r["html"])
    assert len(marks) == 2
    assert all('mencion-positiva"' in m for m in marks)


def test_1_2_traduce_la_etiqueta_de_recomendacion() -> None:
    d = _pedir(_cliente(), "1.2")
    r, sin = d["respuestas"]
    assert sin["response_id"] == "ch2-2" and sin["clase_mencion"] is None
    assert r["clase_mencion"]["id"] == "negativa"
    assert 'class="mencion mencion-negativa"' in r["html"]
    assert 'title="Mención negativa"' in r["html"]


def test_la_leyenda_va_solo_en_las_preguntas_con_polaridad() -> None:
    c = _cliente()
    ley = _pedir(c, "1.3")["pregunta"]["leyenda"]
    # Hay menciones sin clase en la página y aun así son solo las cuatro.
    assert [i["id"] for i in ley["items"]] == list(C.CLASES)
    ley12 = _pedir(c, "1.2")["pregunta"]["leyenda"]
    assert [i["id"] for i in ley12["items"]] == list(C.CLASES)
    assert _pedir(c, "1.1", "gemini")["pregunta"]["leyenda"] is None
    assert _pedir(c, "4.1", "gemini")["pregunta"]["leyenda"] is None


def test_las_demas_preguntas_usan_el_amarillo_general_sin_consultar() -> None:
    s = _Contador(_datos())
    c = _cliente(s)
    for preg in ("1.1", "4.1", "2.2"):
        for r in _pedir(c, preg, "gemini")["respuestas"]:
            if not r["aparece"]:
                assert r["clase_mencion"] is None, r["response_id"]
                continue
            assert r["clase_mencion"]["id"] == C.GENERAL
            for m in _marks(r["html"]):
                assert 'class="mencion mencion-general"' in m
                assert 'title="Mención de la marca"' in m
    assert s.pedidas == []
    _pedir(c, "1.3")
    assert s.pedidas == [(BID, "chatgpt", "1.3")]


def test_ai_mode_dibujado_desde_el_crudo_lleva_la_clase() -> None:
    """En Google AI Mode el `<mark>` lo dibuja `vista_ai_mode`, no
    `markdown.py`: la clase tiene que llegar también por ese camino."""
    fila = _fila("aim-3", "google_ai_mode", "1.3", 1, level="category",
                 texto=D.ANSWER, aparece=False)
    fila["menciones"] = [{"mencion": D.ALEMANA, "pos_char": D.pos(D.ALEMANA),
                          "orden": 1, "veces": 2, "confianza": "bajo"}]
    fila["raw_item"] = D.raw_json()
    fila["fuentes"] = D.FUENTES
    d = {**DATOS, "respuestas_crudas": [fila], "clases_de_mencion": [
        {"response_id": "aim-3", "brand_id": BID, "plataforma": "google_ai_mode",
         "reactivo_id": "1.3", "valor": "negativo"}]}
    r, = _pedir(_cliente(PanelStoreEstatico(d)), "1.3",
                "google_ai_mode")["respuestas"]
    assert 'class="aim-lugar"' in r["html"]  # sí salió del crudo
    marks = _marks(r["html"])
    assert marks and all(
        'class="mencion mencion-negativa" title="Mención negativa"' in m
        for m in marks), marks


def test_ai_mode_sin_clase_no_resalta() -> None:
    fila = _fila("aim-4", "google_ai_mode", "1.3", 1, level="category",
                 texto=D.ANSWER, aparece=False)
    fila["menciones"] = [{"mencion": D.ALEMANA, "pos_char": D.pos(D.ALEMANA),
                          "orden": 1, "veces": 2, "confianza": "bajo"}]
    fila["raw_item"] = D.raw_json()
    fila["fuentes"] = D.FUENTES
    d = {**DATOS, "respuestas_crudas": [fila], "clases_de_mencion": [
        {"response_id": "aim-4", "brand_id": BID, "plataforma": "google_ai_mode",
         "reactivo_id": "1.3", "valor": "pendiente"}]}
    r, = _pedir(_cliente(PanelStoreEstatico(d)), "1.3",
                "google_ai_mode")["respuestas"]
    assert 'class="aim-lugar"' in r["html"]
    assert "<mark" not in r["html"] and r["clase_mencion"] is None


def test_sin_respuestas_no_se_consulta_la_clase() -> None:
    s = _Contador(_datos())
    _pedir(_cliente(s), "1.3", "gemini")
    assert s.pedidas == []


# ── Los dos dibujos del `<mark>` ─────────────────────────────────────────


def test_el_mark_lleva_tono_y_title_y_sin_ellos_queda_como_siempre() -> None:
    con = render("La marca X.", [Resaltado(10, 1, tono="mixta",
                                          rotulo="Mención mixta")])
    assert '<mark class="mencion mencion-mixta" title="Mención mixta">X</mark>' in con
    sin = render("La marca X.", [Resaltado(10, 1)])
    assert '<mark class="mencion">X</mark>' in sin


def test_ai_mode_dibuja_el_mismo_mark_con_su_clase() -> None:
    ini = D.pos(D.ALEMANA)
    v = V.render(D.ANSWER, D.raw_json(),
                 [Resaltado(ini, len(D.ALEMANA), tono="neutra",
                            rotulo="Mención neutra")],
                 [{**vistas.fuente(s), "position": s["position"]}
                  for s in D.FUENTES])
    assert v is not None
    assert '<mark class="mencion mencion-neutra" title="Mención neutra">' in v.html


# ── El mismo predicado que el ranking ────────────────────────────────────


@pytest.mark.parametrize("dimension,reactivo", [
    ("confiabilidad", "1.3"),
    ("recomendacion_espontanea", "1.2"),
    ("recomendacion_espontanea", "1.4"),
])
def test_vista_columna_y_predicado_son_los_del_scoring(dimension, reactivo) -> None:
    """El panel no puede importar `scripts/` (la imagen no lo trae), así que
    la consulta se escribe aparte y aquí se cruza con la del scoring: la
    misma vista (`dimension_alpha.vista_de`), la misma columna, la corrida y
    la pregunta, y la mención eliminada fuera (el scoring la saca en Python,
    `adjuntar_polaridades`; el panel, en el WHERE)."""
    from segunlaia.scoring import formula as F
    from scripts import dimension_alpha as DA

    formula = F.de_dimension(dimension)
    vista = DA.vista_de(formula)
    scoring = " ".join(DA.consulta_polaridades("p", "d", formula).split())
    s = _Captura()
    s.clases_de_mencion("bci", "chatgpt", reactivo)
    (sql, _), = s.sqls
    panel = " ".join(sql.split())
    assert re.search(rf"FROM `[^`]*\.{vista}`", panel), (vista, panel)
    columna = C.FUENTE[reactivo][1]
    assert (f"{columna} AS polaridad" in scoring
            or f"SELECT response_id, brand_id, pos_char, {columna}," in scoring)
    for p in ("run_id = @run_id", "reactivo_id"):
        assert p in scoring and p in panel
    assert "mencion_eliminada" in scoring and "NOT mencion_eliminada" in panel


def test_el_ranking_toma_una_aparicion_por_respuesta_y_marca() -> None:
    """La clase es por `(response_id, brand_id)` porque el ranking toma UNA
    aparición por ese par (la primera que cuenta) y la cruza con su ancla.
    Si esto cambia, leer la clase por respuesta deja de ser lo mismo."""
    from segunlaia.scoring.supresiones import menciones_que_cuentan_sql

    sql = " ".join(menciones_que_cuentan_sql("p", "d").split())
    assert ("QUALIFY ROW_NUMBER() OVER (PARTITION BY a.response_id, a.brand_id "
            "ORDER BY a.pos_char, a.ancla_id) = 1") in sql
