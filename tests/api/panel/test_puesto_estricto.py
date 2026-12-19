"""Puesto estricto (pin sin margen) y tramo por signo: C22.

Qué se exige:

* **El pin vigente es el sin margen**: las fórmulas `vis-f5`, `conf-f8`,
  `rec-f7` y `confianza_umbral = 'sin_margen'` son constantes del panel; el pin
  anterior (`90`) queda como respaldo.
* **Ninguna respuesta del panel trae margen ni ruido**: ni `umbral`,
  `umbral_empate`, `sensibilidad` ni `indistinguibles` como clave, ni las
  palabras «margen», «ruido» o «umbral» en un texto.
* **`posicion`** conserva puesto, de y `empatada_con` (solo puntajes idénticos).
* **Las bandas** (`hay_empate`, `texto_empate`) agrupan por puesto.
* **La ficha trae `ranking`** (Visibilidad) para la franja de la categoría.
* **El tramo lo da el signo**: positivo > 0, negativo < 0, cero == 0.
  No hay tramo intermedio ni constante de tendencia.
"""
from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel import store as st
from segunlaia.api.panel import vistas
from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import BigQueryPanelStore, PanelStoreEstatico
from tests.api.panel import datos_grupos as G
from tests.api.panel.datos_panel import DATOS, _verificador_falso
from tests.api.panel.test_panel_store import ClienteFalso


# ── 1 · El pin sin margen (activo) y el anterior (respaldo) ───────────────


def test_el_pin_vigente_es_el_sin_margen():
    assert st.CONFIANZA_SIN_MARGEN == "sin_margen"
    assert st.CONFIANZA_UMBRAL == st.CONFIANZA_SIN_MARGEN == "sin_margen"
    assert st.ESCENARIO_PESOS == "E"
    assert st.FORMULA_VERSION == {
        "visibilidad": "vis-f5+f-f3f850d2ce1f",
        "confiabilidad": "conf-f8+f-10338ebfc000"}
    assert st.FORMULA_VERSION_RECOMENDACION == "rec-f7+f-60580d6dcac4"
    assert st.formula_version_de("visibilidad") == "vis-f5+f-f3f850d2ce1f"


def test_el_pin_de_D_queda_para_volver_atras():
    """Con `ESCENARIO_PESOS=D` en el despliegue el panel sirve lo de antes
    del 2026-11-23, sin cambiar código."""
    assert st.FORMULA_VERSION_OTROS_ESCENARIOS == {"D": {
        "visibilidad": "vis-f5+f-50879da42341",
        "confiabilidad": "conf-f8+f-0ae647e9975d",
        "recomendacion_espontanea": "rec-f7+f-410c42188682"}}
    c = ClienteFalso()
    s = BigQueryPanelStore(c, escenario_pesos="D")
    s.ranking("banca")
    assert c.consultas[0][1]["formula_version"] == "vis-f5+f-50879da42341"
    assert c.consultas[0][1]["escenario_pesos"] == "D"


def test_el_pin_anterior_con_margen_queda_como_respaldo():
    assert st.CONFIANZA_CON_MARGEN == "90"
    assert st.FORMULA_VERSION_CON_MARGEN == {
        "visibilidad": "vis-f3+f-97d64e2c418a",
        "confiabilidad": "conf-f3+f-c1a24da6bc26",
        "recomendacion_espontanea": "rec-f1+f-2fd48eb19d5e"}
    s = BigQueryPanelStore(ClienteFalso(), escenario_pesos="D",
                           confianza_umbral="90")
    assert s.formula_version == "vis-f3+f-97d64e2c418a"
    # Las filas con margen son solo de D: con E no hay respaldo con margen.
    with pytest.raises(st.PinSinFormula):
        BigQueryPanelStore(ClienteFalso(), confianza_umbral="90")


@pytest.mark.parametrize("dimension,esperada", [
    ("visibilidad", "vis-f5+f-f3f850d2ce1f"),
    ("confiabilidad", "conf-f8+f-10338ebfc000"),
    ("recomendacion_espontanea", "rec-f7+f-60580d6dcac4")])
def test_cada_dimension_pide_su_formula_de_puesto_estricto(dimension, esperada):
    assert st.formula_version_de(dimension, "E", "sin_margen") == esperada
    c = ClienteFalso()
    s = BigQueryPanelStore(c, dimension=dimension)
    s.ranking("banca")
    assert s.huella["formula_version"] == esperada
    assert s.huella["confianza_umbral"] == "sin_margen"
    assert c.consultas[0][1]["formula_version"] == esperada
    assert c.consultas[0][1]["confianza_umbral"] == "sin_margen"


def test_el_arranque_decide_el_store_de_recomendacion_con_la_confianza_del_panel():
    """Con la confianza `90` solo hay fórmulas en el escenario D: en E el
    arranque no construye el store de recomendación (la ficha dice «sin
    datos»). Si no se pasara la confianza del panel, se juzgaría con la
    vigente (`sin_margen`) y saldría un store con otro pin."""
    from types import SimpleNamespace

    from segunlaia.api.panel.__main__ import store_de_recomendacion

    base = SimpleNamespace(escenario_pesos="E", confianza_umbral="90",
                           categorias_listadas=None)
    assert store_de_recomendacion(ClienteFalso(), base) is None


def test_solo_los_escenarios_e_y_d_y_dimensiones_y_confianzas_fijadas():
    for esc in ("A", "B", "C"):
        with pytest.raises(st.PinSinFormula):
            st.formula_version_de("visibilidad", esc, "sin_margen")
    with pytest.raises(st.PinSinFormula):
        st.formula_version_de("recomendacion", "E", "sin_margen")
    with pytest.raises(st.PinSinFormula):
        st.formula_version_de("recomendacion", "D", "sin_margen")
    with pytest.raises(st.PinSinFormula):
        st.formula_version_de("visibilidad", "E", "95")


def test_el_arranque_busca_la_formula_de_la_recomendacion_con_la_confianza_del_store(
        monkeypatch):
    """Con puesto estricto el pin es `FORMULA_VERSION_RECOMENDACION`; con el
    anterior (`90`) es el de `FORMULA_VERSION_CON_MARGEN`, aunque la constante
    vigente quedara vacía."""
    from segunlaia.api.panel import __main__ as arranque

    monkeypatch.setattr(st, "FORMULA_VERSION_RECOMENDACION", None)
    sin = BigQueryPanelStore(ClienteFalso())
    assert arranque.store_de_recomendacion(ClienteFalso(), sin) is None
    con = BigQueryPanelStore(ClienteFalso(), escenario_pesos="D",
                             confianza_umbral="90")
    s = arranque.store_de_recomendacion(ClienteFalso(), con)
    assert s.formula_version == "rec-f1+f-2fd48eb19d5e"


def test_el_arranque_construye_la_recomendacion_con_el_pin_vigente():
    from segunlaia.api.panel import __main__ as arranque

    base = BigQueryPanelStore(ClienteFalso())
    s = arranque.store_de_recomendacion(ClienteFalso(), base)
    assert s.formula_version == "rec-f7+f-60580d6dcac4"
    assert s.confianza_umbral == "sin_margen"
    d = arranque.store_de_recomendacion(
        ClienteFalso(), BigQueryPanelStore(ClienteFalso(), escenario_pesos="D"))
    assert d.formula_version == "rec-f7+f-410c42188682"


# ── 2 · Nada de margen ni de ruido en lo que el panel contesta ────────────

CLAVES_PROHIBIDAS = {"umbral", "umbral_empate", "sensibilidad", "indistinguibles",
                     "texto_indistinguibles", "marcas_sensibles",
                     "umbral_empate_categoria", "sensibilidad_alta"}
PALABRAS = re.compile(r"margen|ruido|umbral|no distingue|indistingu|sensible",
                      re.IGNORECASE)


def _recorrer(o, ruta=""):
    if isinstance(o, dict):
        for k, v in o.items():
            yield ("clave", k, ruta)
            yield from _recorrer(v, f"{ruta}.{k}")
    elif isinstance(o, list):
        for v in o:
            yield from _recorrer(v, ruta)
    elif isinstance(o, str):
        yield ("texto", o, ruta)


def _store_signo(dimension, puntajes):
    return PanelStoreEstatico({"puntajes": [
        {**f, "dimension": dimension, "puntaje": puntajes[(f["brand_id"], f["category_id"])]}
        for f in G.filas() if (f["brand_id"], f["category_id"]) in puntajes]})


def _cliente():
    app = create_panel_app(
        PanelStoreEstatico(G.datos()), logos=CatalogoLogos(),
        token_verifier=_verificador_falso, jerarquia=G.jerarquia(),
        store_confiabilidad=_store_signo(
            "confiabilidad", {("a", "c1"): -20.0, ("b", "c1"): 80.0}),
        store_recomendacion=_store_signo(
            "recomendacion_espontanea", {("a", "c1"): 50.0, ("b", "c1"): -10.0}))
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    return c


RUTAS = ["/api/grilla", "/api/categorias", "/api/categoria/c1",
         "/api/marca/a", "/api/marca/b?categoria=c2", "/api/marca/puro"]


@pytest.mark.parametrize("ruta", RUTAS)
def test_ninguna_respuesta_trae_margen_ni_ruido(ruta):
    j = _cliente().get(ruta).json()
    for tipo, valor, donde in _recorrer(j):
        if tipo == "clave":
            assert valor not in CLAVES_PROHIBIDAS, (ruta, donde, valor)
        else:
            assert not PALABRAS.search(valor), (ruta, donde, valor)


def test_el_mismo_barrido_ve_lo_que_busca():
    """Control del detector: una clave o un texto prohibido se detectan."""
    hallazgos = list(_recorrer({"umbral": 1, "x": ["no hay margen de ruido"]}))
    assert any(t == "clave" and v in CLAVES_PROHIBIDAS for t, v, _ in hallazgos)
    assert any(t == "texto" and PALABRAS.search(v) for t, v, _ in hallazgos)


# ── 3 · La posición ───────────────────────────────────────────────────────


def _fila(puesto=1, de=3, empatadas=()):
    return {"posicion_categoria": puesto, "categoria_marcas": de,
            "empatada_con": list(empatadas), "umbral_empate_categoria": 5.0}


def test_la_posicion_conserva_puesto_de_y_empatadas_y_pierde_el_umbral():
    p = vistas.posicion(_fila(1, 11))
    assert set(p) == {"puesto", "de", "de_texto", "sin_menciones",
                      "empatada_con", "hay_empate", "texto", "detalle",
                      "texto_empate", "detalle_empate"}
    assert p["puesto"] == 1 and p["de"] == 11 and p["empatada_con"] == []
    assert p["hay_empate"] is False and p["texto"] == "1º de las 11 mencionadas"
    assert p["texto_empate"] is None and p["detalle_empate"] is None


def test_un_empate_es_de_puntajes_identicos_y_se_dice_asi():
    p = vistas.posicion(_fila(1, 5, ["x"]))
    assert p["hay_empate"] and p["empatada_con"] == ["x"]
    assert p["texto_empate"] == "empatada con 1 marca"
    assert p["detalle_empate"] == (
        "Comparte el puesto 1 con otra marca: tienen exactamente el mismo "
        "puntaje.")
    p3 = vistas.posicion(_fila(1, 5, ["x", "y"]))
    assert p3["detalle_empate"] == (
        "Comparte el puesto 1 con otras 2 marcas: tienen exactamente el mismo "
        "puntaje.")


def test_la_posicion_no_falla_con_las_columnas_de_margen_en_null():
    f = {**_fila(2, 4), "umbral_empate_categoria": None, "sensibilidad_alta": None,
         "sensibilidad_pesos": None}
    assert vistas.posicion(f)["texto"] == "2º de las 4 mencionadas"
    assert "sensibilidad" not in vistas.fila_de_ranking(
        {**DATOS["puntajes"][0], "umbral_empate_categoria": None,
         "sensibilidad_alta": None})


# ── 4 · Bandas y cabecera ─────────────────────────────────────────────────


def _con(f, **k):
    return {**f, **k}


def test_las_bandas_agrupan_por_puesto_y_dicen_mismo_puntaje():
    base = DATOS["puntajes"][0]
    filas = [_con(base, brand_id="a", nombre="A", puntaje=50.0, posicion_categoria=1,
                  categoria_marcas=3),
             _con(base, brand_id="b", nombre="B", puntaje=50.0, posicion_categoria=1,
                  categoria_marcas=3),
             _con(base, brand_id="c", nombre="C", puntaje=10.0, posicion_categoria=3,
                  categoria_marcas=3)]
    b1, b3 = vistas.bandas_de_empate(filas)
    assert set(b1) == {"puesto", "de", "de_texto", "sin_menciones",
                       "hay_empate", "texto", "texto_empate", "detalle",
                       "marcas"}
    assert b1["hay_empate"] is True and b1["puesto"] == 1
    assert b1["texto_empate"] == "2 marcas con el mismo puntaje"
    assert b1["detalle"] == (
        "Estas 2 marcas tienen exactamente el mismo puntaje, por eso "
        "comparten puesto.")
    assert b3["hay_empate"] is False and b3["texto_empate"] is None
    assert b3["detalle"] is None and b3["texto"] == "3º de las 3 mencionadas"


def test_la_cabecera_de_categoria_dice_que_se_ordena_por_puntaje():
    # El número es el de las marcas que se muestran (las filas que llegan).
    assert vistas.cabecera_de_categoria([{"categoria_marcas": 11}] * 11) == (
        "11 marcas. Se ordenan por puntaje; solo comparten puesto las que "
        "tienen exactamente el mismo.")
    assert vistas.cabecera_de_categoria([{"categoria_marcas": 1}]).startswith("1 marca.")
    assert vistas.cabecera_de_categoria([]) is None
    assert vistas.cabecera_de_categoria([{"categoria_marcas": None}]) is None


def test_el_podio_parte_una_banda_con_texto_de_mismo_puntaje():
    base = DATOS["puntajes"][0]
    filas = [_con(base, brand_id=f"m{i}", nombre=f"M{i}", puntaje=50.0,
                  posicion_categoria=1, categoria_marcas=4) for i in range(4)]
    p = vistas.podio(filas)
    c = p["arriba"]
    assert c["tipo"] == "empate" and c["cuantas"] == 4
    assert c["texto"] == "4 marcas con el mismo puntaje"
    assert "mismo puntaje" in c["detalle"] and "azar" in c["detalle"]


def test_la_comparacion_de_la_arana_no_habla_de_margen():
    txt = vistas._detalle_de_comparacion(
        {"nombre": "A", "posicion_categoria": 1},
        {"nombre": "B", "category_id": "c1", "posicion_categoria": 1,
         "categoria_marcas": 3, "empatada_con": ["a"]}, True, True)
    assert "mismo puntaje" in txt and not PALABRAS.search(txt)
    txt2 = vistas._detalle_de_comparacion(
        {"nombre": "A", "posicion_categoria": 3},
        {"nombre": "B", "category_id": "c1", "posicion_categoria": 2,
         "categoria_marcas": 4, "empatada_con": ["c"]}, False, True)
    assert "mismo puntaje" in txt2 and not PALABRAS.search(txt2)


# ── 5 · La franja ─────────────────────────────────────────────────────────


def test_la_ficha_trae_el_ranking_de_su_categoria_de_mayor_a_menor():
    j = _cliente().get("/api/marca/a").json()
    r = j["ranking"]
    assert [m["brand_id"] for m in r] == ["a", "b"]
    assert set(r[0]) == {"brand_id", "nombre", "puntaje", "puesto"}
    assert r[0]["puntaje"] == 80.0 and r[0]["puesto"] == 1
    assert j["confiabilidad"]["ranking"] and j["recomendacion"]["ranking"]
    j2 = _cliente().get("/api/marca/b?categoria=c2").json()
    assert {m["brand_id"] for m in j2["ranking"]} == {"b", "sub", "c"}


# ── 6 · El tramo lo da el signo ─────────────────────────────────


@pytest.mark.parametrize("valor,tramo", [
    (0.01, "positivo"), (5.0, "positivo"), (10.18, "positivo"), (80.0, "positivo"),
    (-0.01, "negativo"), (-5.0, "negativo"), (-10.18, "negativo"),
    (0.0, "cero")])
def test_el_tramo_de_confiabilidad_es_el_signo(valor, tramo):
    assert vistas.confiabilidad(valor)["tramo"] == tramo


def test_el_cero_no_se_presenta_como_juicio():
    c = vistas.confiabilidad(0.0)
    assert c["frase"] == "Ni a favor ni en contra"
    assert c["texto"] == "0,0"
    assert vistas.confiabilidad(1.0)["frase"] == vistas.FRASE_POSITIVA
    assert vistas.confiabilidad(-1.0)["frase"] == vistas.FRASE_NEGATIVA
    assert vistas.confiabilidad(None)["tramo"] is None


def test_no_queda_tramo_intermedio_ni_constante_de_tendencia():
    assert not hasattr(vistas, "UMBRAL_TENDENCIA_CONFIABILIDAD")
    assert not hasattr(vistas, "FRASE_SIN_TENDENCIA")
    texto = " ".join(vistas.confiabilidad_de_marca({"puntaje": 3.0})["ayuda"].split())
    assert "Entre" not in texto and "tendencia" not in texto
    assert "−100 a 100" in texto


def test_la_recomendacion_tambien_se_lee_por_el_signo_sin_mirar_la_fila():
    base = {"posicion_categoria": 1, "categoria_marcas": 2}
    chico = vistas.recomendacion_de_marca({**base, "puntaje": 2.0,
                                           "umbral_empate_categoria": 50.0})
    assert chico["tramo"] == "positivo"
    assert vistas.recomendacion_de_marca({**base, "puntaje": -2.0})["tramo"] == "negativo"
    cero = vistas.recomendacion_de_marca({**base, "puntaje": 0.0})
    assert cero["tramo"] == "cero" and cero["frase"] == "Ni a favor ni en contra"
    assert "Entre" not in cero["ayuda"] and "tendencia" not in cero["ayuda"]


# ── 7 · Casos que la mutación exigió ──────────────────────────────────────


def test_el_selector_de_categorias_no_pide_margen_ni_sensibilidad():
    from tests.api.panel.test_alimentos import ClienteConFilas

    c = ClienteConFilas()
    BigQueryPanelStore(c).categorias()
    sql = c.consultas[0][0].lower()
    for prohibida in ("umbral_empate", "sensib", "marcas_sensibles"):
        assert prohibida not in sql, prohibida
    c2 = ClienteConFilas()
    BigQueryPanelStore(c2).ranking()
    assert "umbral_empate" not in c2.consultas[0][0]
    assert "sensibilidad" not in c2.consultas[0][0]
