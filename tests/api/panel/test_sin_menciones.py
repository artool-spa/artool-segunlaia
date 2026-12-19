"""Las marcas que ninguna respuesta nombró van al final, sin puesto.

Qué se exige:

* **Quién es «sin menciones»**: cero menciones en los reactivos de la
  dimensión, no `presencia = 0` ni `puntaje = 0`. Una marca nombrada cuyo
  puntaje da 0 conserva su 0 y su puesto.
* **El puesto se recalcula entre las nombradas** con la regla de scoring
  (puesto estricto), y el «de N» cuenta solo a las nombradas.
* **Las demás van al final, por orden alfabético**, con el texto
  «Sin menciones» y sin número de puesto, en todas las vistas del servidor.
* **Nada se escribe en BigQuery** y el total de marcas del rubro no cambia.
* **Lo que decide el equipo** (el «de N» y el rótulo) vive en dos constantes.
"""
from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel import sin_menciones as SM
from segunlaia.api.panel import vistas
from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import BigQueryPanelStore, PanelStoreEstatico
from tests.api.panel.datos_panel import DATOS, _verificador_falso


def _f(bid, nombre, puntaje, cat="clinicas"):
    return {"brand_id": bid, "nombre": nombre, "category_id": cat,
            "puntaje": puntaje}


# La categoría de control: 17 clínicas, 9 sin ninguna mención y una con
# puntaje negativo que hoy queda 17.ª.
CON = [("alemana", "Clínica Alemana", 93.5), ("christus", "UC CHRISTUS", 14.38),
       ("andes", "Clínica Universidad de los Andes", 5.0733),
       ("sta-maria", "Clínica Santa María", 3.9467),
       ("uchile", "Hospital Clínico Universidad de Chile", 3.4533),
       ("indisa", "Clínica Indisa", 1.7267),
       ("sanatorio", "Clínica Sanatorio Alemán", 0.4333),
       ("las-condes", "Clínica Las Condes", -20.26)]
SIN = [("meds", "Meds"), ("bupa-chile", "Bupa Chile"),
       ("davila", "Clínica Dávila"), ("vidaintegra", "Vidaintegra"),
       ("redsalud", "RedSalud"), ("integramedica", "Integramédica"),
       ("ciudad-del-mar", "Clínica Ciudad del Mar"),
       ("trabajador", "Hospital del Trabajador"),
       ("bupa-santiago", "Clínica Bupa Santiago")]


def _control():
    filas = [_f(b, n, p) for b, n, p in CON] + [_f(b, n, 0.0) for b, n in SIN]
    nombradas = {("clinicas", b) for b, _n, _p in CON}
    return filas, nombradas


# ── 1 · El cálculo ────────────────────────────────────────────────────────


def test_las_condes_queda_8_de_8_y_las_nueve_van_sin_puesto():
    filas, nombradas = _control()
    aj = SM.ajustes_de_dimension(filas, nombradas)
    assert aj[("clinicas", "las-condes")]["posicion_categoria"] == 8
    assert aj[("clinicas", "las-condes")]["marcas_con_menciones"] == 8
    for b, _n in SIN:
        a = aj[("clinicas", b)]
        assert a["sin_menciones"] is True
        assert a["posicion_categoria"] is None
        assert a["empatada_con"] == [] and a["percentil_en_categoria"] is None


def test_una_marca_nombrada_con_puntaje_cero_conserva_su_cero_y_su_puesto():
    filas = [_f("a", "A", 10.0), _f("b", "B", 0.0), _f("c", "C", 0.0),
             _f("d", "D", -5.0), _f("z", "Z", 0.0)]
    aj = SM.ajustes_de_dimension(filas, {("clinicas", b) for b in "abcd"})
    assert aj[("clinicas", "b")]["posicion_categoria"] == 2
    assert aj[("clinicas", "c")]["posicion_categoria"] == 2
    assert aj[("clinicas", "c")]["empatada_con"] == ["b"]
    assert aj[("clinicas", "d")]["posicion_categoria"] == 4
    assert aj[("clinicas", "z")]["sin_menciones"] is True


def test_el_percentil_se_mide_entre_las_nombradas():
    filas, nombradas = _control()
    aj = SM.ajustes_de_dimension(filas, nombradas)
    # Hazen sobre 8: la última tiene (8 - 8 + 0,5) / 8 = 6,25 %.
    assert aj[("clinicas", "las-condes")]["percentil_en_categoria"] == pytest.approx(6.25)
    assert aj[("clinicas", "alemana")]["percentil_en_categoria"] == pytest.approx(93.75)


def test_categoria_donde_nadie_fue_nombrado_no_inventa_puestos():
    aj = SM.ajustes_de_dimension([_f("a", "A", 0.0), _f("b", "B", 0.0)], set())
    assert all(a["sin_menciones"] and a["marcas_con_menciones"] == 0
               for a in aj.values())


def test_el_orden_pone_las_nombradas_por_puntaje_y_las_demas_alfabeticas():
    filas, nombradas = _control()
    aj = SM.ajustes_de_dimension(filas, nombradas)
    ordenadas = SM.ordenar([{**f, **aj[(f["category_id"], f["brand_id"])]}
                            for f in filas])
    assert [f["nombre"] for f in ordenadas[:8]][-1] == "Clínica Las Condes"
    assert [f["nombre"] for f in ordenadas[8:]] == [
        "Bupa Chile", "Clínica Bupa Santiago", "Clínica Ciudad del Mar",
        "Clínica Dávila", "Hospital del Trabajador", "Integramédica",
        "Meds", "RedSalud", "Vidaintegra"]


def test_aplicar_falla_fuerte_si_la_fila_no_esta_en_el_calculo():
    with pytest.raises(LookupError):
        SM.aplicar(_f("x", "X", 1.0), {})
    # Una fila que no es de la dimensión pasa tal cual.
    assert SM.aplicar({}, {}) == {}


# ── 2 · Lo que decide el equipo, en un solo lugar ────────────────────────────────


def test_el_de_cuenta_solo_las_marcas_con_menciones_por_defecto(monkeypatch):
    fila = {"categoria_marcas": 17, "marcas_con_menciones": 8}
    assert SM.de_del_puesto(fila) == 8
    monkeypatch.setattr(SM, "DE_CUENTA_SOLO_CON_MENCIONES", False)
    assert SM.de_del_puesto(fila) == 17


def test_el_texto_de_la_etiqueta_es_exacto():
    assert SM.ROTULO == "Sin menciones"


# ── 3 · Las vistas del servidor ───────────────────────────────────────────


def _ficha(brand_id, aj_filas=None):
    filas, nombradas = _control()
    aj = SM.ajustes_de_dimension(filas, nombradas)
    out = []
    for f in filas:
        full = {**f, "categoria_marcas": 17, "respuestas": 18,
                **aj[(f["category_id"], f["brand_id"])]}
        out.append(full)
    return SM.ordenar(out)


def test_posicion_de_una_nombrada_dice_8_de_8(monkeypatch):
    f = next(x for x in _ficha(None) if x["brand_id"] == "las-condes")
    assert vistas.posicion(f)["texto"] == "8º de las 8 mencionadas"
    assert vistas.posicion(f)["de_texto"] == "de las 8 mencionadas"
    monkeypatch.setattr(SM, "DE_CUENTA_SOLO_CON_MENCIONES", False)
    assert vistas.posicion(f)["texto"] == "8º de 17"
    assert vistas.posicion(f)["de_texto"] == "de 17 marcas"


def test_posicion_de_una_sin_menciones_no_lleva_numero():
    f = next(x for x in _ficha(None) if x["brand_id"] == "meds")
    p = vistas.posicion(f)
    assert p["texto"] == "Sin menciones"
    assert p["puesto"] is None and p["de"] is None and not p["hay_empate"]
    assert not any(ch.isdigit() for ch in p["detalle"])
    assert vistas.percentil(f)["texto"] is None


def test_las_bandas_dejan_a_las_sin_menciones_en_una_banda_final_sin_puesto():
    bandas = vistas.bandas_de_empate(_ficha(None))
    assert [b["texto"] for b in bandas][-2:] == [
        "8º de las 8 mencionadas", "Sin menciones"]
    ultima = bandas[-1]
    assert ultima["puesto"] is None and not ultima["hay_empate"]
    assert len(ultima["marcas"]) == 9
    assert all("None" not in b["texto"] for b in bandas)


def test_el_podio_no_llena_casilleros_con_marcas_sin_menciones():
    filas = [{**f, "categoria_marcas": 4} for f in SM.ordenar([
        {**_f("a", "A", 50.0), "sin_menciones": False, "posicion_categoria": 1,
         "empatada_con": [], "marcas_con_menciones": 1},
        {**_f("b", "B", 0.0), "sin_menciones": True, "posicion_categoria": None,
         "empatada_con": [], "marcas_con_menciones": 1},
        {**_f("c", "C", 0.0), "sin_menciones": True, "posicion_categoria": None,
         "empatada_con": [], "marcas_con_menciones": 1}])]
    p = vistas.podio(filas)
    en_podio = [bid for c in [p["arriba"], *p["abajo"]] if c
                for bid in c["brand_ids"]]
    assert en_podio == ["a"]


def test_la_franja_de_la_categoria_no_dibuja_a_las_sin_menciones():
    r = vistas.ranking_de_categoria(_ficha(None))
    assert len(r) == 8 and r[7]["nombre"] == "Clínica Las Condes"
    assert r[7]["puesto"] == 8
    assert {x["brand_id"] for x in r}.isdisjoint({b for b, _n in SIN})


def test_la_franja_de_una_marca_sin_menciones_no_existe():
    propia = next(x for x in _ficha(None) if x["brand_id"] == "meds")
    assert vistas.ranking_de_categoria(_ficha(None), propia) == []


def test_la_serie_de_atras_no_es_una_marca_sin_menciones():
    filas = _ficha(None)
    # La primera fila que no es la marca y sí fue nombrada.
    assert vistas.marca_de_comparacion("alemana", filas)["brand_id"] == "christus"
    # Aun cuando las sin menciones vinieran primero.
    primeras = sorted(filas, key=lambda f: not f["sin_menciones"])
    assert not vistas.marca_de_comparacion("alemana", primeras)["sin_menciones"]


def test_la_cabecera_cuenta_el_total_del_rubro_y_avisa_de_las_sin_menciones():
    txt = vistas.cabecera_de_categoria(_ficha(None))
    assert txt.startswith("17 marcas.")
    assert "9 marcas sin menciones van al final, sin puesto" in txt


def _rubros():
    filas = _ficha(None)
    return vistas.categorias_para_ordenar(filas, filas, filas)["categorias"][0]


def test_la_pagina_de_rubros_declara_cuales_no_fueron_nombradas_y_el_de():
    c = _rubros()
    sin = [m["brand_id"] for m in c["marcas"] if m["sin_menciones"]["visibilidad"]]
    assert len(sin) == 9
    assert [m["nombre"] for m in c["marcas"]][8:] == [
        "Bupa Chile", "Clínica Bupa Santiago", "Clínica Ciudad del Mar",
        "Clínica Dávila", "Hospital del Trabajador", "Integramédica",
        "Meds", "RedSalud", "Vidaintegra"]
    assert c["de_del_puesto"] == {"visibilidad": 8, "confiabilidad": 8,
                                  "recomendacion": 8}
    ultima_con = c["marcas"][7]
    assert ultima_con["nombre"] == "Clínica Las Condes" and ultima_con["puesto"] == 8
    assert all(m["puesto"] is None for m in c["marcas"][8:])


# ── 4 · El store estático (fixtures) y la API ─────────────────────────────


def _datos_con_cero_sin_menciones():
    d = copy.deepcopy(DATOS)
    d["sin_menciones"] = [["chica", "cero"]]
    return d


def test_un_fixture_sin_la_lista_no_cambia():
    s = PanelStoreEstatico(DATOS)
    assert all("sin_menciones" not in f for f in s.ranking("chica"))


def test_el_store_estatico_aplica_la_regla():
    s = PanelStoreEstatico(_datos_con_cero_sin_menciones())
    filas = s.ranking("chica")
    assert [f["brand_id"] for f in filas] == ["uno", "dos", "cero"]
    cero = filas[-1]
    assert cero["sin_menciones"] and cero["posicion_categoria"] is None
    assert filas[0]["marcas_con_menciones"] == 2
    assert s.marca("cero", "chica")["sin_menciones"] is True
    assert s.marca("uno", "chica")["sin_menciones"] is False


def _cliente(datos):
    app = create_panel_app(PanelStoreEstatico(datos), logos=CatalogoLogos(),
                           token_verifier=_verificador_falso)
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    return c


def test_la_ficha_de_una_marca_sin_menciones_no_trae_puesto():
    c = _cliente(_datos_con_cero_sin_menciones())
    j = c.get("/api/marca/cero?categoria=chica").json()
    assert j["posicion"]["texto"] == "Sin menciones"
    assert j["posicion"]["puesto"] is None


def test_la_ficha_de_una_marca_con_menciones_dice_de_las_nombradas():
    c = _cliente(_datos_con_cero_sin_menciones())
    j = c.get("/api/marca/uno?categoria=chica").json()
    assert j["posicion"]["texto"] == "1º de las 2 mencionadas"


def test_la_categoria_trae_la_banda_final_y_mantiene_el_total():
    c = _cliente(_datos_con_cero_sin_menciones())
    j = c.get("/api/categoria/chica").json()
    assert j["marcas"] == 3
    assert [b["texto"] for b in j["bandas"]][-1] == "Sin menciones"


# ── 5 · BigQuery: una consulta por proceso, con el pin y los reactivos ────


class ClienteConMenciones:
    """Contesta según el SQL: la lista de filas de la dimensión, la de marcas
    nombradas o la consulta de la grilla."""

    def __init__(self, filas, nombradas):
        self.filas, self.nombradas = filas, nombradas
        self.consultas: list[tuple[str, dict]] = []

    def query(self, sql, job_config=None):
        params = {p.name: getattr(p, "value", getattr(p, "values", None))
                  for p in (job_config.query_parameters if job_config else [])}
        self.consultas.append((sql, params))
        if "nombradas AS (" in sql:
            return [{"category_id": c, "brand_id": b} for c, b in self.nombradas]
        if "SELECT category_id, brand_id, puntaje" in sql:
            return [{"category_id": f["category_id"], "brand_id": f["brand_id"],
                     "puntaje": f["puntaje"]} for f in self.filas]
        filas = [dict(f, categoria_marcas=len(self.filas)) for f in self.filas]
        if "d.brand_id = @brand_id" in sql:
            filas = [f for f in filas if f["brand_id"] == params["brand_id"]]
        return filas


def test_bigquery_ranking_pone_al_final_a_las_sin_menciones_y_consulta_una_vez():
    filas, nombradas = _control()
    c = ClienteConMenciones(filas, nombradas)
    s = BigQueryPanelStore(c)
    r = s.ranking("clinicas")
    assert [f["nombre"] for f in r][7] == "Clínica Las Condes"
    assert r[7]["posicion_categoria"] == 8 and r[8]["sin_menciones"]
    n = len(c.consultas)
    s.ranking("clinicas")
    s.marca("meds", "clinicas")
    # Las dos consultas de la regla se hacen una sola vez por proceso.
    assert sum("nombradas AS (" in q for q, _p in c.consultas) == 1
    assert len(c.consultas) == n + 2


def test_la_consulta_de_nombradas_lleva_el_pin_y_los_reactivos():
    filas, nombradas = _control()
    c = ClienteConMenciones(filas, nombradas)
    s = BigQueryPanelStore(c)
    s.ranking("clinicas")
    sql, params = next((q, p) for q, p in c.consultas if "nombradas AS (" in q)
    assert "m.matcher_version = @matcher_version" in sql
    assert "run_id = @run_id" in sql and "m.run_id = @run_id" in sql
    assert "reactivo_id IN UNNEST(@reactivos)" in sql
    assert params["reactivos"] == list(s.reactivos)
    assert params["matcher_version"] == s.matcher_version
    # Cada rubro lee sus propias respuestas: no hay categorías inventadas.
    assert "'alimentos" not in sql
    # Solo lectura.
    assert not any(w in sql.upper() for w in ("INSERT ", "UPDATE ", "DELETE ", "MERGE "))


def test_la_dimension_decide_los_reactivos():
    from segunlaia.api.panel import store as st
    for dim in ("visibilidad", "confiabilidad", "recomendacion_espontanea"):
        c = ClienteConMenciones(*_control())
        s = BigQueryPanelStore(c, dimension=dim,
                               confianza_umbral=st.CONFIANZA_SIN_MARGEN)
        s.ranking("clinicas")
        _q, p = next((q, p) for q, p in c.consultas if "nombradas AS (" in q)
        assert p["reactivos"] == list(st.reactivos_de(dim)) and p["reactivos"]


def test_una_seleccion_que_no_cuadra_con_la_consulta_de_menciones_falla():
    filas, nombradas = _control()

    class Desfasado(ClienteConMenciones):
        def query(self, sql, job_config=None):
            if "SELECT category_id, brand_id, puntaje" in sql:
                return [r for r in super().query(sql, job_config)[:3]]
            return super().query(sql, job_config)

    s = BigQueryPanelStore(Desfasado(filas, nombradas))
    with pytest.raises(LookupError):
        s.ranking("clinicas")


# ── 6 · Lo copiado de scoring coincide con scoring ────────────────────────


def test_la_regla_de_puesto_es_la_de_scoring():
    import random
    from segunlaia.scoring.ranking import puestos_por_puntaje
    rnd = random.Random(7)
    for _ in range(200):
        n = rnd.randint(1, 12)
        p = {f"m{i}": round(rnd.choice([0.0, 1.5, -3.2, rnd.uniform(-50, 100)]),
                            rnd.choice([0, 2, 6])) for i in range(n)}
        assert SM.puestos_por_puntaje(p, 4) == puestos_por_puntaje(p, 4)


def test_los_decimales_son_los_de_las_formulas_vigentes():
    from segunlaia.scoring import formula as F
    vigentes = [F.vis_f5(), F.conf_f8(), F.rec_f7()]
    assert {f.decimales for f in vigentes} == {SM.DECIMALES_DEL_PUESTO}


# ── 7 · La pantalla de rubros, ejecutada ──────────────────────────────────

RAIZ = Path(__file__).resolve().parents[3]
ARNES_RUBROS = Path(__file__).parent / "front_arnes_rubros.mjs"
RUBROS_JS = RAIZ / "segunlaia/api/panel/static/rubros.js"


def _desglose_ejecutado(payload, *marcas):
    node = shutil.which("node")
    if node is None:
        if os.environ.get("PANEL_FRONT_EJECUTADO") == "exigir":
            pytest.fail("PANEL_FRONT_EJECUTADO=exigir y no hay `node`")
        pytest.skip("sin `node` no se puede ejecutar rubros.js")
    r = subprocess.run([node, str(ARNES_RUBROS), str(RUBROS_JS), *marcas],
                       input=json.dumps(payload), capture_output=True,
                       text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_rubros_js_pone_al_final_con_ND_a_las_sin_menciones():
    payload = vistas.categorias_para_ordenar(
        _ficha(None), _ficha(None), _ficha(None))
    out = _desglose_ejecutado(payload, "las-condes", "meds")
    vis = out["filas"]["Visibilidad"]
    assert len(vis) == 17
    assert [f["num"] for f in vis[:8]] == [str(k) for k in range(1, 9)]
    assert vis[7]["nombre"] == "Clínica Las Condes"
    ultimas = vis[8:]
    assert [f["nombre"] for f in ultimas] == [
        "Bupa Chile", "Clínica Bupa Santiago", "Clínica Ciudad del Mar",
        "Clínica Dávila", "Hospital del Trabajador", "Integramédica",
        "Meds", "RedSalud", "Vidaintegra"]
    assert all(f["num"] == "ND" and f["val"] == "Sin menciones" for f in ultimas)
    assert all("sin-menciones" in f["clases"] for f in ultimas)
    assert not any("0,0" in f["val"] for f in ultimas)


def test_rubros_js_el_resumen_dice_8_de_8_y_sin_menciones():
    payload = vistas.categorias_para_ordenar(
        _ficha(None), _ficha(None), _ficha(None))
    out = _desglose_ejecutado(payload, "las-condes", "meds")
    assert all("8º de las 8 mencionadas" in p
               for p in out["resumenes"]["las-condes"])
    assert all("Sin menciones" in p and "de 17" not in p and "º" not in p
               for p in out["resumenes"]["meds"])


# ── 8 · Lo que las mutaciones dejaron vivo ────────────────────────────────


def test_la_consulta_une_por_la_categoria_de_la_respuesta_y_exige_marca():
    filas, nombradas = _control()
    c = ClienteConMenciones(filas, nombradas)
    BigQueryPanelStore(c).ranking("clinicas")
    sql = next(q for q, _p in c.consultas if "nombradas AS (" in q)
    assert "SELECT DISTINCT r.category_id, m.brand_id" in sql
    assert "JOIN respuestas r USING (response_id)" in sql
    assert "m.brand_id IS NOT NULL" in sql


def test_bigquery_marca_trae_la_regla_puesta():
    filas, nombradas = _control()
    s = BigQueryPanelStore(ClienteConMenciones(filas, nombradas))
    assert s.marca("meds", "clinicas")["sin_menciones"] is True
    las_condes = s.marca("las-condes", "clinicas")
    assert las_condes["sin_menciones"] is False
    assert las_condes["posicion_categoria"] == 8
    assert las_condes["marcas_con_menciones"] == 8


def test_el_store_estatico_pone_a_la_sin_menciones_debajo_aunque_valga_mas():
    from tests.api.panel.datos_panel import _fila
    d = {"puntajes": [
        _fila("a", "A", "c", 10.0, 50.0, 20.0, 1, 3),
        _fila("b", "B", "c", -4.0, 50.0, -8.0, 3, 3),
        _fila("z", "Z", "c", 0.0, 0.0, None, 2, 3)],
        "sin_menciones": [["c", "z"]]}
    assert [f["brand_id"] for f in PanelStoreEstatico(d).ranking("c")] == [
        "a", "b", "z"]


def test_el_percentil_dice_la_base_de_las_nombradas():
    f = next(x for x in _ficha(None) if x["brand_id"] == "las-condes")
    assert "de las 8 marcas" in vistas.percentil(f)["detalle"]
    assert "de las 17 marcas" not in vistas.percentil(f)["detalle"]


def test_el_comparador_no_dice_que_comparten_puesto_dos_sin_menciones():
    sin_a = {"nombre": "A", "category_id": "clinicas", "posicion_categoria": None,
             "sin_menciones": True}
    sin_b = {**sin_a, "nombre": "B"}
    txt = vistas._detalle_de_comparacion(sin_a, sin_b, True, True)
    assert "Comparte el puesto" not in txt


# ── 9 · El texto del «de N» y el promedio ─────────────────────────────────


def test_el_texto_del_puesto_con_una_sola_mencionada():
    assert SM.texto_del_puesto(1, 1) == "1º de 1 mencionada"
    assert SM.de_texto(1) == "de 1 mencionada"
    assert SM.texto_del_puesto(2, 2) == "2º de las 2 mencionadas"
    assert SM.de_texto(None) is None


def test_el_comparador_dice_el_puesto_entre_las_mencionadas():
    fila = {"nombre": "A", "category_id": "clinicas", "posicion_categoria": 1}
    comp = {"nombre": "B", "category_id": "clinicas", "posicion_categoria": 8,
            "marcas_con_menciones": 8, "categoria_marcas": 17}
    txt = vistas._detalle_de_comparacion(fila, comp, False, True)
    assert "8º de las 8 mencionadas" in txt and "de 17" not in txt


def test_la_ficha_declara_el_de_texto_para_la_pantalla():
    j = _cliente(_datos_con_cero_sin_menciones()).get(
        "/api/marca/uno?categoria=chica").json()
    assert j["posicion"]["de_texto"] == "de las 2 mencionadas"


def test_el_promedio_de_categoria_es_solo_entre_las_mencionadas():
    con = PanelStoreEstatico(_datos_con_cero_sin_menciones())
    antes = PanelStoreEstatico(DATOS)
    p = con.promedio_de_categoria("chica")
    assert p["marcas"] == 2 and p["puntaje"] == pytest.approx((40.0 + 38.0) / 2)
    assert antes.promedio_de_categoria("chica")["marcas"] == 3
    assert antes.promedio_de_categoria("chica")["puntaje"] == pytest.approx(
        (40.0 + 38.0 + 0.0) / 3)
    # La cartera (promedio de marcas elegidas) sigue la misma regla.
    assert con.promedio_de_marcas("chica", ("dos", "cero"))["marcas"] == 1


def test_el_promedio_de_bigquery_excluye_a_las_sin_menciones():
    filas, nombradas = _control()

    class ConPromedio(ClienteConMenciones):
        def query(self, sql, job_config=None):
            if "NOT IN UNNEST(@excluir)" in sql:
                self.consultas.append((sql, {
                    p.name: getattr(p, "value", getattr(p, "values", None))
                    for p in job_config.query_parameters}))
                return [{"plataforma": None, "peso": None, "marcas": 8,
                         "filas": 8, "suma": 80.0, "sin_dato": 0}]
            return super().query(sql, job_config)

    c = ConPromedio(filas, nombradas)
    r = BigQueryPanelStore(c).promedio_de_categoria("clinicas")
    sql, params = next((q, p) for q, p in c.consultas if "@excluir" in q)
    assert params["excluir"] == sorted(b for b, _n in SIN)
    assert r["marcas"] == 8 and r["puntaje"] == pytest.approx(10.0)


def test_rubros_js_el_promedio_dice_cuantas_mencionadas():
    js = (RAIZ / "segunlaia/api/panel/static/app.js").read_text()
    assert js.count('"marca mencionada", "marcas mencionadas"') == 2


# ── 10 · La lista del rubro numera con el puesto, no con la posición ──────


def test_rubros_js_dos_marcas_empatadas_muestran_el_mismo_numero():
    def m(b, v):
        return {"brand_id": b, "nombre": b.upper(), "visibilidad": v,
                "confiabilidad": v, "recomendacion": v, "puesto": None,
                "sin_menciones": {"visibilidad": False, "confiabilidad": False,
                                  "recomendacion": False}}
    payload = {"categorias": [{
        "category_id": "c", "nombre": "C", "respuestas": 18, "preguntas": {},
        "de_del_puesto": {"visibilidad": 4, "confiabilidad": 4, "recomendacion": 4},
        "de_texto": {"visibilidad": "de las 4 mencionadas",
                     "confiabilidad": "de las 4 mencionadas",
                     "recomendacion": "de las 4 mencionadas"},
        "marcas": [m("a", 50.0), m("b", 40.0), m("c", 40.0), m("d", 10.0)]}]}
    out = _desglose_ejecutado(payload, "c")
    for col in ("Visibilidad", "Confiabilidad"):
        assert [f["num"] for f in out["filas"][col]] == ["1", "2", "2", "4"]
    # El tercero empata en el segundo puesto: lleva su medalla.
    assert "cg-rk-medalla m2" in out["filas"]["Visibilidad"][2]["numClases"]
    assert out["resumenes"]["c"][0].startswith("Visibilidad")
    assert "2º de las 4 mencionadas" in out["resumenes"]["c"][0]


# ── 11 · Sin menciones en las tres dimensiones: la marca no se muestra ────

from tests.api.panel import datos_grupos as G  # noqa: E402


def _app_con_ocultas(vis=(), conf=(), rec=(), listadas=None):
    """Tres stores sobre las mismas filas; cada uno declara qué pares
    `[rubro, marca]` ninguna respuesta nombró en su dimensión."""
    def con_signo(dimension):
        return [{**f, "dimension": dimension} for f in G.filas()]
    d = G.datos()
    d["sin_menciones"] = [list(p) for p in vis]
    store_conf = PanelStoreEstatico({
        "puntajes": con_signo("confiabilidad"),
        "sin_menciones": [list(p) for p in conf]})
    store_rec = PanelStoreEstatico({
        "puntajes": con_signo("recomendacion_espontanea"),
        "sin_menciones": [list(p) for p in rec]})
    app = create_panel_app(PanelStoreEstatico(d, categorias_listadas=listadas),
                           logos=CatalogoLogos(),
                           token_verifier=_verificador_falso,
                           jerarquia=G.jerarquia(), store_confiabilidad=store_conf,
                           store_recomendacion=store_rec)
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    return c


TRES = [("c2", "c")]


def test_la_lista_del_rubro_no_trae_a_la_marca_sin_menciones_en_las_tres():
    c = _app_con_ocultas(TRES, TRES, TRES)
    j = c.get("/api/categoria/c2").json()
    ids = [m["brand_id"] for b in j["bandas"] for m in b["marcas"]]
    assert "c" not in ids and sorted(ids) == ["b", "sub"]
    assert j["marcas"] == 2 and j["cabecera"].startswith("2 marcas")
    marcas = {m["brand_id"] for cat in c.get("/api/categorias/orden").json()["categorias"]
              if cat["category_id"] == "c2" for m in cat["marcas"]}
    assert marcas == {"b", "sub"}


def test_con_menciones_en_una_sola_dimension_la_marca_se_muestra():
    for vis, conf, rec in ((TRES, TRES, ()), (TRES, (), TRES), ((), TRES, TRES)):
        j = _app_con_ocultas(vis, conf, rec).get("/api/categoria/c2").json()
        assert "c" in [m["brand_id"] for b in j["bandas"] for m in b["marcas"]]


def test_la_ficha_de_una_marca_oculta_redirige_a_la_lista_del_rubro():
    c = _app_con_ocultas(TRES, TRES, TRES)
    for url in ("/api/marca/c", "/api/marca/c?categoria=c2"):
        r = c.get(url)
        assert r.status_code == 200
        assert r.json()["redirigir_a"]["categoria"] == "c2"
        assert "puntaje" not in r.json()


def test_una_marca_en_dos_rubros_se_evalua_por_rubro():
    c = _app_con_ocultas([("c1", "b")], [("c1", "b")], [("c1", "b")])
    # En c1 no se muestra; en c2 sí.
    assert c.get("/api/marca/b?categoria=c1").json()["redirigir_a"]["categoria"] == "c1"
    j = c.get("/api/marca/b?categoria=c2").json()
    assert j["category_id"] == "c2" and "redirigir_a" not in j
    # Sin categoría abre la que se muestra, y no ofrece saltar a la oculta.
    j = c.get("/api/marca/b").json()
    assert j["category_id"] == "c2"
    assert "categorias_de_la_marca" not in j
    # Y en la lista de c1 no aparece.
    ids = [m["brand_id"] for b in c.get("/api/categoria/c1").json()["bandas"]
           for m in b["marcas"]]
    assert ids == ["a"]


def test_la_ficha_de_otra_marca_no_la_ofrece_ni_en_la_franja_ni_en_el_comparador():
    c = _app_con_ocultas(TRES, TRES, TRES)
    j = c.get("/api/marca/b?categoria=c2").json()
    assert "c" not in [m["brand_id"] for m in j["ranking"]]
    assert j["arana"]["comparada"]["brand_id"] != "c" if j["arana"].get("comparada") else True
    r = c.get("/api/marca/b/cartera?categoria=c2&marcas=c,sub").json()
    assert [m["brand_id"] for m in r["marcas"]] == ["b", "sub"]
    assert "c" in r["ignoradas"]


def test_el_contador_de_marcas_del_rubro_cuenta_las_que_se_muestran():
    c = _app_con_ocultas(TRES, TRES, TRES)
    cats = {x["category_id"]: x for x in c.get("/api/categorias").json()["categorias"]}
    assert cats["c2"]["marcas"] == 2
    assert cats["c1"]["marcas"] == 2


def test_app_js_lleva_el_enlace_de_una_ficha_oculta_a_la_lista_del_rubro():
    js = (RAIZ / "segunlaia/api/panel/static/app.js").read_text()
    assert "if (d.redirigir_a)" in js
    assert "verCategoria(d.redirigir_a.categoria)" in js


def test_la_franja_de_la_ficha_no_dibuja_a_las_sin_menciones_de_esa_dimension():
    # `c` sin menciones solo en visibilidad: se muestra en el rubro, pero no
    # en la franja de visibilidad de las demás marcas.
    c = _app_con_ocultas(vis=TRES)
    j = c.get("/api/marca/b?categoria=c2").json()
    assert "c" not in [m["brand_id"] for m in j["ranking"]]
    assert "c" in [m["brand_id"] for m in j["confiabilidad"]["ranking"]]
    # Y su propia ficha no trae franja de visibilidad.
    assert c.get("/api/marca/c?categoria=c2").json()["ranking"] == []


def test_la_franja_de_confiabilidad_de_una_marca_sin_menciones_ahi_no_existe():
    c = _app_con_ocultas(conf=TRES)
    j = c.get("/api/marca/c?categoria=c2").json()
    assert j["confiabilidad"]["ranking"] == []
    assert j["ranking"] != []


# ── 12 · Ocultas por decisión, todos los rubros y las rutas de datos ──────


def test_ekono_esta_en_la_lista_de_ocultas_por_decision():
    assert ("supermercados", "ekono") in SM.OCULTAS_POR_DECISION


def test_alsea_esta_oculta_en_comida_rapida_y_en_ningun_otro_rubro():
    # La marca no debe llegar a producción. El rubro secundario
    # (`grupos-holdings`) queda fuera de este par a propósito.
    assert ("comida-rapida", "alsea-chile") in SM.OCULTAS_POR_DECISION
    assert SM.es_oculta_por_decision("comida-rapida", "alsea-chile")
    assert not SM.es_oculta_por_decision("grupos-holdings", "alsea-chile")
    assert SM.ocultas_por_decision_en("comida-rapida") == {"alsea-chile"}
    # Sus hijas (Burger King, Domino's…) siguen visibles.
    assert not SM.es_oculta_por_decision("comida-rapida", "burger-king-chile")


def _con_oculta_por_decision(monkeypatch, par=("c2", "sub")):
    monkeypatch.setattr(SM, "OCULTAS_POR_DECISION", frozenset({par}))
    return _app_con_ocultas()


def test_una_oculta_por_decision_sale_de_la_lista_aunque_tenga_menciones(monkeypatch):
    c = _con_oculta_por_decision(monkeypatch)
    j = c.get("/api/categoria/c2").json()
    ids = [m["brand_id"] for b in j["bandas"] for m in b["marcas"]]
    assert ids == ["b", "c"] and j["marcas"] == 2
    assert j["cabecera"].startswith("2 marcas")
    cats = {x["category_id"]: x for x in c.get("/api/categorias").json()["categorias"]}
    assert cats["c2"]["marcas"] == 2
    orden = {m["brand_id"] for cat in c.get("/api/categorias/orden").json()["categorias"]
             if cat["category_id"] == "c2" for m in cat["marcas"]}
    assert orden == {"b", "c"}


def test_la_oculta_por_decision_no_cuenta_en_el_puesto_ni_en_el_promedio(monkeypatch):
    c = _con_oculta_por_decision(monkeypatch)
    j = c.get("/api/marca/b?categoria=c2").json()
    # Con `sub` (50) b era 2.º de 3; sin ella es 1.º de 2.
    assert j["posicion"]["puesto"] == 1 and j["posicion"]["de"] == 2
    assert j["posicion"]["texto"] == "1º de las 2 mencionadas"
    assert j["recomendacion"]["posicion"]["puesto"] == 1
    assert j["recomendacion"]["posicion"]["de"] == 2
    # Promedio solo entre b (40) y c (30): 35, sobre 2 marcas.
    for dim in ("visibilidad", "confiabilidad", "recomendacion"):
        p = j["promedio_categoria"][dim]
        assert p["marcas"] == 2 and p["puntaje"] == pytest.approx(35.0), dim
    assert "sub" not in [m["brand_id"] for m in j["ranking"]]


def test_la_ficha_de_una_oculta_por_decision_redirige(monkeypatch):
    c = _con_oculta_por_decision(monkeypatch)
    r = c.get("/api/marca/sub?categoria=c2").json()
    assert r["redirigir_a"]["categoria"] == "c2"


def test_las_rutas_de_datos_de_una_marca_oculta_responden_404(monkeypatch):
    c = _con_oculta_por_decision(monkeypatch)
    for url in ("/api/marca/sub/fuentes", "/api/marca/sub/cartera?categoria=c2",
                "/api/marca/sub/cualitativa", "/api/marca/sub/respuestas/opciones",
                "/api/marca/sub/superficie/chatgpt?categoria=c2"):
        assert c.get(url).status_code == 404, url
    # Las demás marcas siguen respondiendo.
    assert c.get("/api/marca/b/cartera?categoria=c2").status_code == 200


def test_las_rutas_de_datos_de_una_oculta_por_no_tener_menciones_dan_404():
    c = _app_con_ocultas(TRES, TRES, TRES)
    assert c.get("/api/marca/c/fuentes").status_code == 404
    assert c.get("/api/marca/c/cartera?categoria=c2").status_code == 404


def test_una_marca_oculta_en_un_rubro_responde_en_el_otro():
    c = _app_con_ocultas([("c1", "b")], [("c1", "b")], [("c1", "b")])
    assert c.get("/api/marca/b/cartera?categoria=c1").status_code == 404
    assert c.get("/api/marca/b/cartera?categoria=c2").status_code == 200
    # Sin rubro, una marca oculta solo en uno de los suyos sigue respondiendo.
    assert c.get("/api/marca/b/cualitativa").status_code == 200


def test_la_regla_vale_para_un_rubro_listado_que_no_es_el_primero():
    c = _app_con_ocultas(TRES, TRES, TRES, listadas=("c1", "c2"))
    j = c.get("/api/categoria/c2").json()
    assert "c" not in [m["brand_id"] for b in j["bandas"] for m in b["marcas"]]
    assert c.get("/api/marca/c?categoria=c2").json()["redirigir_a"]["categoria"] == "c2"
    orden = c.get("/api/categorias/orden?categoria=c2").json()["categorias"][0]
    assert "c" not in [m["brand_id"] for m in orden["marcas"]]


def test_un_rubro_que_la_lista_no_muestra_no_se_publica():
    c = _app_con_ocultas(TRES, TRES, TRES, listadas=("c1",))
    assert c.get("/api/categoria/c2").status_code == 404
    assert c.get("/api/categorias/orden?categoria=c2").status_code == 404


def test_bigquery_la_oculta_por_decision_no_cuenta_en_puesto_total_ni_promedio(monkeypatch):
    monkeypatch.setattr(SM, "OCULTAS_POR_DECISION",
                        frozenset({("supermercados", "ekono")}))
    filas = [_f("lider", "Líder", 50.0, "supermercados"),
             _f("jumbo", "Jumbo", 10.0, "supermercados"),
             _f("ekono", "Ekono", -1.1, "supermercados")]
    nombradas = {("supermercados", b) for b in ("lider", "jumbo", "ekono")}
    c = ClienteConMenciones(filas, nombradas)
    s = BigQueryPanelStore(c)
    r = s.ranking("supermercados")
    assert [f["brand_id"] for f in r] == ["lider", "jumbo"]
    assert all(f["marcas_con_menciones"] == 2 for f in r)
    assert all(f["categoria_marcas"] == 2 for f in r)
    assert s.marca("ekono", "supermercados") is None
    assert s.marca("jumbo", "supermercados")["posicion_categoria"] == 2
    ajustes = s._ajustes_sin_menciones()
    assert ("supermercados", "ekono") not in ajustes
    # Y el promedio pide excluirla.
    class ConPromedio(ClienteConMenciones):
        def query(self, sql, job_config=None):
            if "NOT IN UNNEST(@excluir)" in sql:
                self.consultas.append((sql, {
                    p.name: getattr(p, "value", getattr(p, "values", None))
                    for p in job_config.query_parameters}))
                return [{"plataforma": None, "peso": None, "marcas": 2,
                         "filas": 2, "suma": 60.0, "sin_dato": 0}]
            return super().query(sql, job_config)
    c2 = ConPromedio(filas, nombradas)
    BigQueryPanelStore(c2).promedio_de_categoria("supermercados")
    params = next(p for q, p in c2.consultas if "@excluir" in q)
    assert params["excluir"] == ["ekono"]
