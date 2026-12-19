"""«Fuentes citadas» en la ficha de la marca: orígenes de las citas (contrato C17).

Qué se exige:

* **Solo citas de preguntas sobre la marca**: la consulta filtra
  `level = 'brand'` y `brand_id` de la ficha, sobre la vista `fuentes` (C12), nunca
  sobre `raw_responses`.
* **Corporativas partidas**: propias (oficial de ESTA marca según
  C16) y de terceros (oficial de OTRA); una cuenta oficial no es «redes sociales».
  Sin regla de concentración.
* **Visible para todos los invitados**: la ruta pasa por la misma puerta.
* **Lectura de C16 con copia**: una lectura dentro del plazo, relectura al vencer,
  copia vieja si Firestore falla, error claro si falla sin copia.
* **Textos en llano**, sin jerga de desarrollo ni voseo.
* **Sin datos o sin acceso a C16**: lo dice, y la ficha sigue entera.

Sin BigQuery ni Firestore: dobles que capturan SQL y cuentan lecturas.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from segunlaia import clasificacion_fuentes as cf
from segunlaia.api.panel import origenes as O
from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.jerarquia import Jerarquia
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import BigQueryPanelStore, PanelStoreEstatico
from tests.api.panel import datos_grupos as G
from tests.api.panel.datos_panel import _verificador_falso
from tests.api.panel.test_fichas_de_grupo import PROHIBIDO
from tests.api.panel.test_panel_store import ClienteFalso
from tests.api.panel.altas_falsas import resolutor_del_equipo_y_altas

RAIZ = Path(__file__).resolve().parents[3]


def _doc(marca, tipo, clave):
    return {"brand_id": marca, "tipo": tipo, "clave": clave}


OFICIALES = [
    _doc("a", "sitio", "marca-a.cl"),
    _doc("a", "red", "instagram:marca_a"),
    _doc("b", "sitio", "marca-b.cl"),
    _doc("b", "red", "linkedin:company/grupo"),
    _doc("a", "red", "linkedin:company/grupo"),   # una misma cuenta, dos marcas
]


def _cita(plat, url, dominio, n):
    return {"plataforma": plat, "url_final": url, "dominio_real": dominio, "citas": n}


# Citas de la marca «a»: 11 propias (sitio 6 + instagram 4 + LinkedIn 1), 2 de terceros
# (el sitio de b), 5 medios, 2 gobierno, 4 de una cuenta NO oficial, 6 de Otras fuentes.
CITAS_A = [
    _cita("chatgpt", "https://www.marca-a.cl/personas", "marca-a.cl", 4),
    _cita("gemini", "https://ir.marca-a.cl/", "ir.marca-a.cl", 2),
    _cita("chatgpt", "https://www.instagram.com/marca_a/p/XYZ/", "instagram.com", 4),
    _cita("gemini", "https://www.marca-b.cl/", "marca-b.cl", 2),
    _cita("chatgpt", "https://www.linkedin.com/company/grupo/", "linkedin.com", 1),
    _cita("gemini", "https://www.latercera.com/x", "latercera.com", 5),
    _cita("chatgpt", "https://www.sernac.cl/y", "sernac.cl", 2),
    _cita("gemini", "https://www.instagram.com/otra_cuenta/", "instagram.com", 4),
    _cita("chatgpt", "https://sitio-raro.cl/z", "sitio-raro.cl", 6),
]
TOTAL_A = 30


def _por_id(d):
    return {c["id"]: c for c in d["categorias"]}


# ── 1 · La clasificación y las cifras ─────────────────────────────────────


def test_propias_y_de_terceros_salen_separadas_y_la_cuenta_oficial_no_es_redes_sociales():
    d = O.origenes_de_marca("a", CITAS_A, OFICIALES)
    c = _por_id(d)
    assert c["corp_propia"]["citas"] == 11      # sitio (6) + instagram oficial (4) + LinkedIn compartido (1)
    assert c["corp_terceros"]["citas"] == 2     # el sitio de b
    assert c["ugc"]["citas"] == 4               # la cuenta que nadie declaró
    assert c["main"]["citas"] == 5 and c["gob"]["citas"] == 2
    assert c["otro"]["citas"] == 6
    # LinkedIn «grupo» es oficial de a Y de b: para la ficha de a es propia.
    assert d["total"] == TOTAL_A


def test_una_cuenta_oficial_de_dos_marcas_es_propia_en_la_ficha_de_cada_una():
    cita = [_cita("chatgpt", "https://www.linkedin.com/company/grupo/", "linkedin.com", 3)]
    para_a = _por_id(O.origenes_de_marca("a", cita, OFICIALES))
    para_b = _por_id(O.origenes_de_marca("b", cita, OFICIALES))
    para_c = _por_id(O.origenes_de_marca("c", cita, OFICIALES))
    assert (para_a["corp_propia"]["citas"], para_b["corp_propia"]["citas"]) == (3, 3)
    assert (para_c["corp_propia"]["citas"], para_c["corp_terceros"]["citas"]) == (0, 3)


def test_la_concentracion_ya_no_hace_corporativo_a_un_sitio():
    # Un sitio que solo cita una marca, pero que nadie declaró oficial.
    cita = [_cita("chatgpt", "https://solo-de-a.cl/", "solo-de-a.cl", 50)]
    c = _por_id(O.origenes_de_marca("a", cita, OFICIALES))
    assert c["otro"]["citas"] == 50
    assert c["corp_propia"]["citas"] == 0 and c["corp_terceros"]["citas"] == 0


def test_el_total_es_la_suma_de_las_categorias_y_cada_superficie_cuadra():
    d = O.origenes_de_marca("a", CITAS_A, OFICIALES)
    assert d["total"] == sum(c["citas"] for c in d["categorias"]) == TOTAL_A
    assert {c["id"] for c in d["categorias"]} == set(cf.CATEGORIAS)
    for c in d["categorias"]:
        assert sum(c["por_superficie"].values()) == c["citas"]
    assert sum(s["citas"] for s in d["superficies"]) == d["total"]
    assert d["superficies"][0]["citas"] >= d["superficies"][1]["citas"]


def test_los_porcentajes_son_sobre_el_total_con_coma_decimal():
    d = O.origenes_de_marca("a", CITAS_A, OFICIALES)
    c = _por_id(d)["corp_propia"]
    assert c["porcentaje"] == 36.7 and c["porcentaje_texto"] == "36,7 %"
    assert c["citas_texto"] == "11"


def test_miles_con_punto():
    cita = [_cita("chatgpt", "https://latercera.com/x", "latercera.com", 1234)]
    d = O.origenes_de_marca("a", cita, [])
    assert _por_id(d)["main"]["citas_texto"] == "1.234"
    assert "1.234 citas" in d["texto"]


def test_orden_fijo_con_propias_y_terceros_primero():
    d = O.origenes_de_marca("a", CITAS_A, OFICIALES)
    ids = [c["id"] for c in d["categorias"]]
    assert ids[:2] == ["corp_propia", "corp_terceros"] and ids[-1] == "otro"


def test_filas_con_cero_citas_se_ignoran():
    d = O.origenes_de_marca("a", [_cita("chatgpt", "https://latercera.com/", "latercera.com", 0)], [])
    assert d["hay_datos"] is False and d["total"] == 0


def test_sin_citas_lo_dice_y_no_trae_categorias():
    d = O.origenes_de_marca("a", [], OFICIALES)
    assert d["hay_datos"] is False and d["categorias"] == [] and d["superficies"] == []
    assert d["texto"] == O.TEXTO_SIN_DATOS


def test_sin_sitios_ni_cuentas_registrados_avisa_que_no_se_distingue():
    d = O.origenes_de_marca("a", CITAS_A, [_doc("b", "sitio", "marca-b.cl")])
    assert d["oficiales"] == {"sitios": 0, "cuentas": 0, "del_grupo": {"sitios": 0, "cuentas": 0},
                              "sin_registrar": True, "aviso": O.TEXTO_SIN_OFICIALES}
    con = O.origenes_de_marca("a", CITAS_A, OFICIALES)
    assert con["oficiales"] == {"sitios": 1, "cuentas": 2, "del_grupo": {"sitios": 0, "cuentas": 0},
                                "sin_registrar": False, "aviso": None}


# ── 1b · Regla de grupo: lo oficial de todo el grupo es propio ──

GRUPO_OFICIALES = OFICIALES + [_doc("madre", "sitio", "madre.cl"),
                               _doc("madre", "red", "instagram:madre"),
                               _doc("abuela", "sitio", "abuela.cl"),
                               _doc("hija", "sitio", "hija.cl"),
                               _doc("hermana", "red", "instagram:hermana"),
                               _doc("ajena", "sitio", "ajena.cl")]
CITAS_GRUPO = [
    _cita("chatgpt", "https://www.madre.cl/x", "madre.cl", 3),
    _cita("chatgpt", "https://www.abuela.cl/", "abuela.cl", 2),
    _cita("gemini", "https://www.marca-b.cl/", "marca-b.cl", 4),
]
TODO_EL_GRUPO = ("madre", "hermana")  # madre directa y hermana de `hija`


def test_lo_oficial_de_la_madre_es_propio_y_el_de_la_abuela_de_terceros_en_la_ficha_de_la_hija():
    d = O.origenes_de_marca("hija", CITAS_GRUPO, GRUPO_OFICIALES, grupo=TODO_EL_GRUPO)
    c = _por_id(d)
    assert c["corp_propia"]["citas"] == 3 and c["corp_terceros"]["citas"] == 6


def test_sin_grupo_lo_de_la_madre_sigue_siendo_de_terceros():
    c = _por_id(O.origenes_de_marca("hija", CITAS_GRUPO, GRUPO_OFICIALES))
    assert c["corp_propia"]["citas"] == 0 and c["corp_terceros"]["citas"] == 9


def test_la_hija_y_la_hermana_en_la_ficha_de_la_madre_son_propias():
    citas = [_cita("chatgpt", "https://www.hija.cl/", "hija.cl", 7),
             _cita("chatgpt", "https://www.instagram.com/hermana/", "instagram.com", 1),
             _cita("chatgpt", "https://www.ajena.cl/", "ajena.cl", 5)]
    c = _por_id(O.origenes_de_marca("madre", citas, GRUPO_OFICIALES,
                                    grupo=("hija", "hermana")))
    assert c["corp_propia"]["citas"] == 8 and c["corp_terceros"]["citas"] == 5


def test_lo_de_una_marca_fuera_del_grupo_es_de_terceros():
    cita = [_cita("chatgpt", "https://www.ajena.cl/", "ajena.cl", 2)]
    c = _por_id(O.origenes_de_marca("hija", cita, GRUPO_OFICIALES, grupo=TODO_EL_GRUPO))
    assert c["corp_propia"]["citas"] == 0 and c["corp_terceros"]["citas"] == 2


def test_una_marca_sin_oficiales_propios_pero_con_los_de_su_grupo_no_avisa_que_no_hay():
    docs = [d for d in GRUPO_OFICIALES if d["brand_id"] != "hija"]
    d = O.origenes_de_marca("hija", CITAS_GRUPO, docs, grupo=TODO_EL_GRUPO)
    assert d["oficiales"]["sin_registrar"] is False and d["oficiales"]["aviso"] is None
    assert (d["oficiales"]["sitios"], d["oficiales"]["cuentas"]) == (0, 0)
    # madre (1 sitio, 1 cuenta) y hermana (1 cuenta); la abuela y la ajena no cuentan
    assert d["oficiales"]["del_grupo"] == {"sitios": 1, "cuentas": 2}
    sin = O.origenes_de_marca("hija", CITAS_GRUPO, docs)
    assert sin["oficiales"]["sin_registrar"] is True and sin["oficiales"]["del_grupo"] == {"sitios": 0, "cuentas": 0}


def test_del_grupo_no_cuenta_los_oficiales_de_la_propia_marca():
    d = O.origenes_de_marca("hija", CITAS_GRUPO, GRUPO_OFICIALES, grupo=TODO_EL_GRUPO)
    assert d["oficiales"]["sitios"] == 1 and d["oficiales"]["del_grupo"]["sitios"] == 1


# uchile.cl es de la Universidad de Chile y no se comparte con su grupo: en la ficha
# del Hospital Clínico (su hija) no es propio, ni se cuenta ni se lista como del grupo.
UCHILE_OFICIALES = [_doc("universidad-de-chile", "sitio", "uchile.cl"),
                    _doc("universidad-de-chile", "sitio", "admisionuchile.cl"),
                    _doc("hospital-clinico-uchile", "sitio", "redclinica.cl")]
CITAS_HOSPITAL = [_cita("chatgpt", "https://www.uchile.cl/x", "uchile.cl", 5),
                  _cita("chatgpt", "https://medicina.uchile.cl/x", "medicina.uchile.cl", 2),
                  _cita("chatgpt", "https://admisionuchile.cl/", "admisionuchile.cl", 1),
                  _cita("chatgpt", "https://www.redclinica.cl/", "redclinica.cl", 4)]


def test_en_la_ficha_del_hospital_uchile_no_es_propio_ni_del_grupo():
    d = O.origenes_de_marca("hospital-clinico-uchile", CITAS_HOSPITAL, UCHILE_OFICIALES,
                            grupo=("universidad-de-chile",))
    c = _por_id(d)
    assert c["corp_propia"]["citas"] == 5 and c["acad"]["citas"] == 7
    assert {p["clave"] for p in d["propias"]} == {"redclinica.cl", "admisionuchile.cl"}
    assert d["oficiales"]["del_grupo"] == {"sitios": 1, "cuentas": 0}
    assert [m["sitios"] for m in d["oficiales_por_marca"]] == [1]
    assert "uchile.cl" not in {r["clave"] for r in d["registrados_sin_citas"]}


def test_en_la_ficha_del_hospital_uchile_no_se_lista_aunque_no_tenga_citas():
    d = O.origenes_de_marca("hospital-clinico-uchile", CITAS_HOSPITAL[3:], UCHILE_OFICIALES,
                            grupo=("universidad-de-chile",))
    assert {r["clave"] for r in d["registrados_sin_citas"]} == {"admisionuchile.cl"}


def test_el_detalle_atribuye_lo_propio_a_la_marca_del_grupo_que_si_lo_comparte():
    # medicina.uchile.cl lo cubren uchile.cl (de la universidad, que no se comparte)
    # y un sitio de otra marca del grupo: el detalle lo atribuye a esta última.
    docs = UCHILE_OFICIALES + [_doc("otra-del-grupo", "sitio", "medicina.uchile.cl")]
    citas = [_cita("chatgpt", "https://medicina.uchile.cl/x", "medicina.uchile.cl", 3)]
    d = O.origenes_de_marca("hospital-clinico-uchile", citas, docs,
                            grupo=("universidad-de-chile", "otra-del-grupo"))
    assert [(p["marca"], p["clave"], p["citas"]) for p in d["propias"]] == [
        ("otra-del-grupo", "medicina.uchile.cl", 3)]


def _jer_abuela_madre_hija():
    return Jerarquia((
        G._marca("abuela", "Abuela", ["g"]),
        G._marca("madre", "Madre", ["g"], "abuela"),
        G._marca("hija", "Hija", ["c1"], "madre"),
        G._marca("hermana", "Hermana", ["c1"], "madre"),
    ))


def _jer_dos_grupos():
    return Jerarquia((
        G._marca("abuela", "Abuela", ["g"]),
        G._marca("madre", "Madre", ["g"], "abuela"),
        G._marca("hija", "Hija", ["c1"], "madre"),
        G._marca("hermana", "Hermana", ["c1"], "madre"),
        G._marca("tia", "Tia", ["c1"], "abuela"),
        G._marca("sola", "Sola", ["c1"]),
        G._marca("ajena", "Ajena", ["g"]),
        G._marca("ajena-hija", "Ajena hija", ["c1"], "ajena"),
    ))


def test_del_grupo_madre_e_hija_directas_se_juntan_en_ambos_sentidos():
    j = _jer_dos_grupos()
    assert "madre" in j.del_grupo("hija") and "hija" in j.del_grupo("madre")
    assert "ajena" in j.del_grupo("ajena-hija") and "ajena-hija" in j.del_grupo("ajena")


def test_del_grupo_las_hermanas_se_juntan():
    j = _jer_dos_grupos()
    assert "hermana" in j.del_grupo("hija") and "hija" in j.del_grupo("hermana")
    assert "tia" in j.del_grupo("madre") and "madre" in j.del_grupo("tia")


def test_del_grupo_la_abuela_y_la_nieta_no_se_juntan():
    j = _jer_dos_grupos()
    assert "abuela" not in j.del_grupo("hija") and "hija" not in j.del_grupo("abuela")
    assert "abuela" not in j.del_grupo("hermana") and "hermana" not in j.del_grupo("abuela")


def test_del_grupo_las_primas_y_las_sobrinas_no_se_juntan():
    j = _jer_dos_grupos()
    assert "tia" not in j.del_grupo("hija") and "hija" not in j.del_grupo("tia")


def test_del_grupo_una_marca_intermedia_esta_en_ambos_grupos():
    j = _jer_dos_grupos()
    # con su madre y su hermana (tia) y con sus hijas directas, sin ella misma
    assert j.del_grupo("madre") == ("abuela", "hermana", "hija", "tia")
    assert j.del_grupo("abuela") == ("madre", "tia")
    assert j.del_grupo("hija") == ("hermana", "madre")
    assert j.del_grupo("hermana") == ("hija", "madre")
    assert j.del_grupo("tia") == ("abuela", "madre")


def test_del_grupo_de_una_marca_sola_o_desconocida_es_vacio():
    j = _jer_dos_grupos()
    assert j.del_grupo("ajena-hija") == ("ajena",)
    assert j.del_grupo("sola") == () and j.del_grupo("desconocida") == ()


def test_del_grupo_caso_quinenco_cristal_no_es_del_grupo_de_quinenco():
    j = Jerarquia((
        G._marca("quinenco", "Quinenco", ["g"]),
        G._marca("ccu", "CCU", ["c1"], "quinenco"),
        G._marca("banco-de-chile", "Banco de Chile", ["c1"], "quinenco"),
        G._marca("cristal", "Cristal", ["c1"], "ccu"),
        G._marca("escudo", "Escudo", ["c1"], "ccu"),
    ))
    assert j.del_grupo("cristal") == ("ccu", "escudo")
    assert j.del_grupo("quinenco") == ("banco-de-chile", "ccu")
    assert j.del_grupo("ccu") == ("banco-de-chile", "cristal", "escudo", "quinenco")
    assert "quinenco" not in j.del_grupo("cristal") and "banco-de-chile" not in j.del_grupo("cristal")


def test_sin_jerarquia_origenes_o_error_no_hereda_nada():
    store = PanelStoreEstatico({"citas": {"hija": CITAS_GRUPO}})
    cache = O.OficialesEnCache(lambda: list(GRUPO_OFICIALES))
    d = O.origenes_o_error("hija", store, cache)
    assert _por_id(d)["corp_propia"]["citas"] == 0
    d = O.origenes_o_error("hija", store, cache, _jer_abuela_madre_hija())
    assert _por_id(d)["corp_propia"]["citas"] == 3


def test_origenes_o_error_deja_pasar_lo_de_la_hija_en_la_ficha_de_la_madre():
    store = PanelStoreEstatico({"citas": {"madre": [_cita("chatgpt", "https://www.hija.cl/", "hija.cl", 6)]}})
    cache = O.OficialesEnCache(lambda: list(GRUPO_OFICIALES))
    d = O.origenes_o_error("madre", store, cache, _jer_abuela_madre_hija())
    assert _por_id(d)["corp_propia"]["citas"] == 6


def test_la_ruta_usa_la_jerarquia_del_panel():
    app = _app(oficiales=O.OficialesEnCache(lambda: list(GRUPO_OFICIALES)),
               citas={"hija": CITAS_GRUPO}, jerarquia=_jer_abuela_madre_hija())
    d = _cliente(app).get("/api/marca/hija/fuentes").json()
    assert _por_id(d)["corp_propia"]["citas"] == 3
    assert _por_id(d)["corp_terceros"]["citas"] == 6


def test_la_ruta_sin_jerarquia_no_hereda_nada():
    # Modificado (seguridad, 2026-11-23): sin ninguna jerarquía, «hija» no
    # existe ni en la medición ni en la configuración y hoy es un 404 sin
    # consulta. La jerarquía de acá la declara SIN madre: la marca existe y
    # no tiene grupo del que heredar, que es lo que este test mira.
    app = _app(oficiales=O.OficialesEnCache(lambda: list(GRUPO_OFICIALES)),
               citas={"hija": CITAS_GRUPO},
               jerarquia=Jerarquia((G._marca("hija", "Hija", ["c1"]),)))
    assert _por_id(_cliente(app).get("/api/marca/hija/fuentes").json())["corp_propia"]["citas"] == 0


# ── 2 · La consulta ───────────────────────────────────────────────────────


def _consulta():
    c = ClienteFalso()
    BigQueryPanelStore(c).citas_de_marca("bci")
    return c.consultas[0]


def test_la_consulta_es_de_nivel_marca_sobre_la_vista_de_fuentes():
    sql, params = _consulta()
    assert "segunlaia.fuentes" in sql                        # C12
    assert "raw_responses" not in sql and "sources" not in sql.replace("fuentes", "")
    assert re.search(r"level\s*=\s*'brand'", sql)            # solo preguntas sobre la marca
    assert re.search(r"brand_id\s*=\s*@brand_id", sql) and params["brand_id"] == "bci"
    assert re.search(r"run_id\s*=\s*@run_id", sql) and params["run_id"] == BigQueryPanelStore(
        ClienteFalso()).run_id
    assert "COUNT(*)" in sql and "SELECT *" not in sql


def test_la_consulta_agrupa_por_superficie_y_url():
    sql, _ = _consulta()
    assert re.search(r"SELECT f\.platform AS plataforma, f\.url_final, f\.dominio_real", sql)
    assert re.search(r"GROUP BY 1, 2, 3", sql)


def test_la_consulta_no_filtra_por_categoria():
    sql, _ = _consulta()
    assert "category_id" not in sql     # las preguntas de marca no la llevan en la vista


def test_las_citas_de_una_marca_se_piden_una_sola_vez():
    c = ClienteFalso()
    s = BigQueryPanelStore(c)
    s.citas_de_marca("bci")
    s.citas_de_marca("bci")
    s.citas_de_marca("chile")
    assert [p["brand_id"] for _, p in c.consultas] == ["bci", "chile"]


def test_la_copia_de_citas_tiene_tope(monkeypatch):
    from segunlaia.api.panel import store as st
    monkeypatch.setattr(st, "MARCAS_EN_CACHE_DE_CITAS", 2)
    c = ClienteFalso()
    s = BigQueryPanelStore(c)
    for b in ("a", "b", "c", "a"):
        s.citas_de_marca(b)
    assert [p["brand_id"] for _, p in c.consultas] == ["a", "b", "c", "a"]   # a salió al entrar c
    assert len(s._citas) == 2


def test_el_store_estatico_devuelve_las_citas_de_la_marca_y_una_copia():
    s = PanelStoreEstatico({"citas": {"a": CITAS_A}})
    filas = s.citas_de_marca("a")
    assert filas == CITAS_A and s.citas_de_marca("z") == []
    filas.clear()
    assert s.citas_de_marca("a") == CITAS_A


# ── 3 · La copia de C16 ───────────────────────────────────────────────────


class Reloj:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_c16_se_lee_una_vez_dentro_del_plazo_y_se_relee_al_vencer():
    lecturas, reloj = [], Reloj()
    cache = O.OficialesEnCache(lambda: lecturas.append(1) or list(OFICIALES), 600, reloj)
    cache.documentos(); reloj.t = 599; cache.documentos()
    assert len(lecturas) == 1
    reloj.t = 600; cache.documentos()
    assert len(lecturas) == 2


def test_el_plazo_por_defecto_es_de_diez_minutos():
    assert O.SEGUNDOS_DE_CACHE == 600
    assert O.OficialesEnCache(lambda: [])._segundos == 600


def test_si_firestore_falla_se_sirve_la_copia_vieja_y_se_reintenta():
    estado, reloj = {"falla": False, "lecturas": 0}, Reloj()

    def cargar():
        estado["lecturas"] += 1
        if estado["falla"]:
            raise RuntimeError("sin servicio")
        return list(OFICIALES)

    cache = O.OficialesEnCache(cargar, 10, reloj)
    assert cache.documentos() == OFICIALES
    estado["falla"] = True; reloj.t = 11
    assert cache.documentos() == OFICIALES            # la copia vieja
    cache.documentos()
    assert estado["lecturas"] == 3                     # reintenta en cada petición


def test_sin_copia_y_con_fallo_se_levanta_un_error_propio():
    def cargar():
        raise RuntimeError("sin servicio")
    with pytest.raises(O.LecturaDeOficialesFallida):
        O.OficialesEnCache(cargar).documentos()


def test_varias_fichas_a_la_vez_leen_firestore_una_sola_vez():
    import threading
    import time

    lecturas = []

    def lenta():
        lecturas.append(1)
        time.sleep(0.05)
        return list(OFICIALES)

    cache = O.OficialesEnCache(lenta)
    hilos = [threading.Thread(target=cache.documentos) for _ in range(8)]
    [h.start() for h in hilos]
    [h.join() for h in hilos]
    assert len(lecturas) == 1


def test_la_copia_no_deja_que_quien_la_recibe_la_modifique():
    cache = O.OficialesEnCache(lambda: list(OFICIALES))
    cache.documentos().clear()
    assert cache.documentos() == OFICIALES


class _Snap:
    def __init__(self, d):
        self._d = d

    def to_dict(self):
        return self._d


class _Coleccion:
    def __init__(self, docs):
        self._docs = docs

    def stream(self):
        return [_Snap(d) for d in self._docs]


class _Firestore:
    def __init__(self, docs):
        self.docs, self.pedidas = docs, []

    def collection(self, nombre):
        self.pedidas.append(nombre)
        return _Coleccion(self.docs)


def test_la_lectura_de_firestore_pide_la_coleccion_de_c16_y_se_queda_con_lo_necesario():
    fs = _Firestore([
        {**_doc("a", "sitio", "marca-a.cl"), "nota": "x", "creado_por": "miembro-1@ejemplo.org"},
        {"brand_id": "a", "tipo": "sitio"},                 # sin clave: se ignora
        {"brand_id": "a", "tipo": "otro", "clave": "z"},    # tipo desconocido
        {"tipo": "sitio", "clave": "y"},                    # sin marca
        None,
    ])
    docs = O.cargar_de_firestore(fs)()
    assert fs.pedidas == ["segunlaia_fuentes_oficiales"]
    assert docs == [_doc("a", "sitio", "marca-a.cl")]


# ── 4 · La ruta ───────────────────────────────────────────────────────────


def _app(oficiales="por-defecto", citas=None, invitados=None, **kw):
    store = PanelStoreEstatico({**G.datos(), "citas": {"a": CITAS_A} if citas is None else citas})
    if oficiales == "por-defecto":
        oficiales = O.OficialesEnCache(lambda: list(OFICIALES))
    return create_panel_app(store, logos=CatalogoLogos(), token_verifier=_verificador_falso,
                            oficiales=oficiales,
                            resolutor=resolutor_del_equipo_y_altas(invitados or ()), **kw)


def _cliente(app):
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    return c


def test_la_ruta_devuelve_los_origenes_de_la_marca():
    r = _cliente(_app()).get("/api/marca/a/fuentes")
    assert r.status_code == 200
    d = r.json()
    assert d["brand_id"] == "a" and d["total"] == TOTAL_A
    assert _por_id(d)["corp_propia"]["citas"] == 11


def test_pedir_con_categoria_da_lo_mismo_porque_las_citas_no_dependen_de_ella():
    c = _cliente(_app())
    assert c.get("/api/marca/a/fuentes?categoria=c1").json() == c.get("/api/marca/a/fuentes").json()


def test_sin_credencial_es_401():
    assert TestClient(_app()).get("/api/marca/a/fuentes").status_code == 401


def test_un_invitado_ve_la_seccion():
    """la ven todos los invitados del panel, no solo @ejemplo.org."""
    from tests.api.panel.test_acceso_externos import INVITADA, TOKENS, _verificador
    app = create_panel_app(
        PanelStoreEstatico({**G.datos(), "citas": {"a": CITAS_A}}), logos=CatalogoLogos(),
        token_verifier=_verificador(TOKENS),
        resolutor=resolutor_del_equipo_y_altas([INVITADA]),
        oficiales=O.OficialesEnCache(lambda: list(OFICIALES)))
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer t-invitada"})
    assert c.get("/api/marca/a/fuentes").status_code == 200
    c.headers.update({"Authorization": "Bearer t-ajena"})
    assert c.get("/api/marca/a/fuentes").status_code == 403


def test_marca_sin_citas_responde_200_y_lo_dice():
    # Modificado (seguridad, 2026-11-23): era «sin-citas», una marca que no
    # existe y hoy es un 404 sin consulta. «b» existe y no tiene citas.
    d = _cliente(_app()).get("/api/marca/b/fuentes").json()
    assert d["hay_datos"] is False and d["texto"] == O.TEXTO_SIN_DATOS


def test_sin_acceso_a_c16_la_ruta_lo_dice_en_llano_y_la_ficha_sigue():
    c = _cliente(_app(oficiales=None))
    r = c.get("/api/marca/a/fuentes")
    assert r.status_code == 404 and r.json()["error"]["message"] == O.TEXTO_NO_DISPONIBLE
    assert c.get("/api/marca/a").status_code == 200


def test_si_firestore_falla_sin_copia_es_500_con_mensaje_en_llano_y_la_ficha_sigue():
    def cargar():
        raise RuntimeError("PermissionDenied: 403 secreto-interno")
    c = _cliente(_app(oficiales=O.OficialesEnCache(cargar)))
    r = c.get("/api/marca/a/fuentes")
    assert r.status_code == 500
    assert r.json()["error"]["message"] == O.TEXTO_NO_DISPONIBLE
    assert "secreto" not in r.text and "Permission" not in r.text
    assert c.get("/api/marca/a").status_code == 200


def test_un_cambio_en_c16_se_ve_al_vencer_la_copia():
    docs, reloj = [_doc("a", "sitio", "marca-a.cl")], Reloj()
    c = _cliente(_app(oficiales=O.OficialesEnCache(lambda: list(docs), 600, reloj)))
    antes = _por_id(c.get("/api/marca/a/fuentes").json())
    docs.append(_doc("a", "sitio", "sitio-raro.cl"))
    igual = _por_id(c.get("/api/marca/a/fuentes").json())
    reloj.t = 601
    despues = _por_id(c.get("/api/marca/a/fuentes").json())
    assert antes["corp_propia"]["citas"] == igual["corp_propia"]["citas"] == 6
    assert despues["corp_propia"]["citas"] == 12          # + el sitio nuevo (6)


def test_una_sola_cita_se_dice_en_singular():
    d = O.origenes_de_marca("a", [_cita("chatgpt", "https://latercera.com/", "latercera.com", 1)], [])
    assert d["texto"].startswith("1 cita en las respuestas")


def test_el_alcance_dice_que_son_preguntas_sobre_la_marca_y_la_corrida_viaja_con_la_cifra():
    d = _cliente(_app()).get("/api/marca/a/fuentes").json()
    assert "preguntas sobre esta marca" in d["alcance"]
    assert d["corrida"] == PanelStoreEstatico({}).run_id


# ── 4b · El arranque ──────────────────────────────────────────────────────


def _arrancar(monkeypatch, firestore_client):
    from google.cloud import bigquery, firestore

    from segunlaia.api.panel import __main__ as arranque

    monkeypatch.setattr(bigquery, "Client", lambda project=None: object())
    monkeypatch.setattr(firestore, "Client", firestore_client)
    capturado = {}
    monkeypatch.setattr(arranque, "create_panel_app",
                        lambda store, **kw: capturado.update(store=store, **kw))
    arranque.construir(token_verifier=_verificador_falso)
    return capturado


def test_el_arranque_conecta_la_copia_de_c16_al_firestore_del_proyecto(monkeypatch):
    fs = _Firestore([_doc("a", "sitio", "marca-a.cl")])
    proyectos = []

    def cliente(project=None):
        proyectos.append(project)
        return fs

    oficiales = _arrancar(monkeypatch, cliente)["oficiales"]
    assert isinstance(oficiales, O.OficialesEnCache) and proyectos == ["mi-proyecto"]
    assert oficiales.documentos() == [_doc("a", "sitio", "marca-a.cl")]
    assert fs.pedidas == ["segunlaia_fuentes_oficiales"]


def test_si_no_se_puede_crear_el_cliente_de_firestore_el_panel_arranca_igual(monkeypatch, capsys):
    def sin_credenciales(project=None):
        raise RuntimeError("sin credenciales")

    capturado = _arrancar(monkeypatch, sin_credenciales)
    assert capturado["oficiales"] is None and capturado["store"] is not None
    assert "AVISO" in capsys.readouterr().out


# ── 5 · Lo que se lee ─────────────────────────────────────────────────────

JERGA = re.compile(
    PROHIBIDO.pattern + r"|\bDEC\b|\bC1[0-9]\b|\bcorp\b|\bugc\b|concentraci[oó]n|\bfirestore\b|"
    r"segunlaia_|\bhay_datos\b|\bUGC\b|raw_responses|\bvista\b|\bcolecci[oó]n\b|\brun\b|\bnivel\b",
    re.I)
VOSEO = re.compile(
    r"\b(vos|tenés|podés|querés|sabés|entrá|mirá|hacé|pedí|agregá|elegí|intentá|revisá|"
    r"escribí|copiá|fijate|andá|volvé|probá)\b", re.I)


def _todos_los_textos(d):
    if isinstance(d, str):
        yield d
    elif isinstance(d, dict):
        for k, v in d.items():
            # Identificadores que el front usa y no escribe: `tipo` es el id
            # del tipo de fuente (C22), `marca` el de la marca, `clave` la
            # clave del sitio o cuenta registrados. Lo que se lee es
            # `tipo_nombre`, `nombre` y `texto`, que sí se revisan.
            if k in ("brand_id", "id", "corrida", "tipo", "marca", "clave"):
                continue
            yield from _todos_los_textos(v)
    elif isinstance(d, list):
        for v in d:
            yield from _todos_los_textos(v)


@pytest.mark.parametrize("citas,oficiales", [
    (CITAS_A, OFICIALES), (CITAS_A, []), ([], OFICIALES)])
def test_los_textos_no_traen_jerga_de_desarrollo_ni_voseo(citas, oficiales):
    d = O.origenes_de_marca("a", citas, oficiales, "alpha-v1-20260919")
    textos = list(_todos_los_textos(d)) + [
        O.TEXTO_ALCANCE, O.TEXTO_SIN_DATOS, O.TEXTO_SIN_OFICIALES, O.TEXTO_NO_DISPONIBLE,
        *[x for p in O.PRESENTACION for x in p[1:]]]
    for t in textos:
        assert not JERGA.search(t), t
        assert not VOSEO.search(t), t


def test_los_nombres_de_pantalla_no_son_los_del_artefacto():
    nombres = {p[0]: p[1] for p in O.PRESENTACION}
    assert nombres["corp_propia"] == "Fuentes corporativas propias"
    assert nombres["corp_terceros"] == "Fuentes corporativas de terceros"
    assert nombres["otro"] == "Otras fuentes"
    assert "UGC" not in " ".join(nombres.values()) and "RRSS" not in " ".join(nombres.values())
    assert set(nombres) == set(cf.CATEGORIAS)


def test_las_superficies_salen_con_su_nombre_de_producto():
    d = O.origenes_de_marca("a", CITAS_A, OFICIALES)
    nombres = {s["id"]: s["nombre"] for s in d["superficies"]}
    assert nombres["chatgpt"] == "ChatGPT" and nombres["gemini"] == "Gemini"


# ── 6 · La pantalla ───────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def pantalla() -> dict:
    if shutil.which("node") is None:
        if os.environ.get("PANEL_FRONT_EJECUTADO") == "exigir":
            pytest.fail("no hay `node`")
        pytest.skip("no hay `node` para ejecutar el front")
    from tests.api.panel.test_front_ejecutado import ARNES, _payload

    ok = O.origenes_de_marca("a", CITAS_A, OFICIALES)
    sin = O.origenes_de_marca("a", [], OFICIALES)
    sin_of = O.origenes_de_marca("a", CITAS_A, [])
    carga = _payload()
    ficha = _cliente(_app()).get("/api/marca/a").json()
    carga["origenes"] = {"ok": ok, "sin": sin, "sinOficiales": sin_of, "ficha": ficha,
                        "mensajeFalla": O.TEXTO_NO_DISPONIBLE}
    # Un directorio propio por corrida: con xdist cada worker corre este fixture, y un nombre
    # fijo en TMPDIR hacía que uno truncara el archivo mientras otro lo leía (en el CI: «Unexpected
    # end of JSON input» en 5 tests a la vez). Tampoco se pisa con otro checkout de la misma máquina.
    with tempfile.TemporaryDirectory(prefix="panel_front_fuentes_") as d:
        tmp = Path(d) / "carga.json"
        tmp.write_text(json.dumps(carga, ensure_ascii=False), encoding="utf-8")
        r = subprocess.run(["node", str(ARNES), str(tmp)], cwd=RAIZ, capture_output=True, text=True)
    assert r.returncode == 0, (r.stderr or "")[-2000:]
    return json.loads(r.stdout)["origenes"]


def test_la_pantalla_dibuja_una_barra_por_categoria_con_la_cifra_del_servidor(pantalla):
    p = pantalla["ok"]
    assert p["filas"] == 10         # una fila de leyenda por categoría
    # La barra apilada reparte por citas, de más a menos, y solo con las que tienen.
    flex = [int(x.split()[0]) for x in p["segmentos"]]
    citas = sorted((c["citas"] for c in O.origenes_de_marca("a", CITAS_A, OFICIALES)["categorias"] if c["citas"]), reverse=True)
    assert flex == citas and 0 < len(flex) < 10
    assert "Fuentes citadas" in p["texto"]
    assert "11 · 36,7 %" in p["texto"] and "Fuentes corporativas de terceros" in p["texto"]
    assert p["sinCitas"] >= 1       # las categorías en cero siguen en la leyenda


def test_la_pantalla_trae_la_tabla_por_superficie_plegada(pantalla):
    p = pantalla["ok"]
    assert p["detalle"] == 1 and p["encabezados"] == ["Tipo", "ChatGPT", "Gemini"]
    assert p["filasDeTabla"] == 10 + 1


def test_la_pantalla_pide_las_fuentes_de_la_marca_con_el_identificador_codificado(pantalla):
    assert pantalla["urls"] == ["/api/marca/a%20b%2Fc/fuentes"]


def test_cada_categoria_explica_en_un_hover_que_incluye_y_la_tabla_se_pliega(pantalla):
    p = pantalla["ok"]
    for _id, _nombre, descripcion in O.PRESENTACION:
        assert descripcion in p["titulos"]
    assert p["detalleEs"] == "details"


def test_la_pantalla_sin_citas_lo_dice_y_no_dibuja_barras(pantalla):
    p = pantalla["sin"]
    assert p["filas"] == 0 and O.TEXTO_SIN_DATOS in p["texto"] and p["detalle"] == 0


def test_la_pantalla_avisa_cuando_no_hay_oficiales_registrados(pantalla):
    assert O.TEXTO_SIN_OFICIALES in pantalla["sinOficiales"]["texto"]
    assert O.TEXTO_SIN_OFICIALES not in pantalla["ok"]["texto"]


def test_si_el_servidor_falla_la_tarjeta_lo_dice_con_el_mensaje_del_servidor_y_la_ficha_sigue(pantalla):
    p = pantalla["falla"]
    assert O.TEXTO_NO_DISPONIBLE in p["texto"] and p["reintento"] == 1
    assert p["fichaEntera"] is True


def test_si_falla_la_red_no_se_muestra_el_texto_en_ingles_del_navegador(pantalla):
    p = pantalla["red"]
    assert "Failed to fetch" not in p["texto"] and "No se pudieron cargar" in p["texto"]


def test_una_respuesta_tardia_de_otra_ficha_no_se_pinta(pantalla):
    assert pantalla["tardia"]["pintada_en_la_ficha_vieja"] is False


def test_el_reintento_vuelve_a_pedir_y_pinta(pantalla):
    assert pantalla["reintento"]["pedidas"] == 2 and pantalla["reintento"]["filas"] == 10


def test_el_front_no_escribe_cifras_ni_jerga_en_la_seccion():
    js = (RAIZ / "segunlaia/api/panel/static/app.js").read_text(encoding="utf-8")
    ini = js.index("function tarjetaDeFuentes")
    fin = js.index("/* ── Lo que dicen las IA: la zona cualitativa")
    bloque = js[ini:fin]
    assert not re.search(r"\b(corp|ugc|C16|DEC-)\b", bloque)
    assert "innerHTML" not in bloque


# ── 7 · Directorios y rankings, reclasificaciones y paridad con el back-office ──

from urllib.parse import quote  # noqa: E402

CASOS_NUEVOS = [
    ("https://www.legal500.com/x", "legal500.com", "dir"),
    ("https://www.fitchratings.com/r", "fitchratings.com", "dir"),
    ("https://finance.yahoo.com/q", "finance.yahoo.com", "esp"),
    ("https://www.yahoo.com/n", "www.yahoo.com", "main"),
    ("https://play.google.com/store/a", "play.google.com", "ugc"),
    ("https://www.google.com/search", "www.google.com", "otro"),
    ("https://translate.google.com/translate?u=" + quote("https://www.latercera.com/x", safe=""),
     "translate.google.com", "main"),
    ("https://translate.google.com/translate?u=" + quote("https://www.marca-a.cl/p", safe=""),
     "translate.google.com", "corp_propia"),
    ("https://translate.google.com/translate", "translate.google.com", "otro"),
]


def test_el_tipo_directorios_se_presenta_despues_de_wikipedia_con_su_nombre():
    ids = [p[0] for p in O.PRESENTACION]
    assert ids.index("dir") == ids.index("wiki") + 1
    nombre = {p[0]: p for p in O.PRESENTACION}["dir"]
    assert nombre[1] == "Directorios y rankings"
    assert nombre[2] == "Rankings, certificaciones, comparadores y directorios de empresas."
    d = O.origenes_de_marca("a", CITAS_A, OFICIALES)
    assert len(d["categorias"]) == 10 and "dir" in _por_id(d)


@pytest.mark.parametrize("url,host,esperada", CASOS_NUEVOS)
def test_el_panel_clasifica_los_casos_nuevos(url, host, esperada):
    por_cat, _ = O.clasificar("a", [_cita("chatgpt", url, host, 3)], OFICIALES)
    assert por_cat == {esperada: 3}






def test_cada_tipo_tiene_su_color_en_modo_claro_y_oscuro():
    css = (RAIZ / "segunlaia/api/panel/static/styles.css").read_text(encoding="utf-8")
    claro, oscuro = css.split(':root[data-tema="oscuro"]', 1)
    for cid in (p[0] for p in O.PRESENTACION):
        assert f"--tipo-{cid}:" in claro, cid
        assert f"--tipo-{cid}:" in oscuro, cid
    colores = re.findall(r"--tipo-([a-z_]+): (#[0-9a-f]{6})", claro)
    assert len({c for _, c in colores}) == len(colores) == 10   # ninguno repetido


# ── Citas de redirector sin resolver: url_final NULL, solo dominio_real ──────
# Caso real (beta, AFP Cuprum): 10 citas de Google AI Mode a `www6.cuprum.cl`
# salían en «Otras fuentes» porque la regla de oficiales miraba solo la URL.


def test_una_cita_sin_url_de_un_subdominio_oficial_es_propia_y_aparece_en_el_detalle():
    citas = [_cita("google_ai_mode", None, "www6.marca-a.cl", 10),
             _cita("chatgpt", "https://www6.marca-a.cl/x", "www6.marca-a.cl", 3),
             _cita("google_ai_mode", None, "fakemarca-a.cl", 2)]
    d = O.origenes_de_marca("a", citas, OFICIALES)
    c = _por_id(d)
    assert c["corp_propia"]["citas"] == 13
    assert c["otro"]["citas"] == 2
    sitio = next(p for p in d["propias"] if p["clave"] == "marca-a.cl")
    assert sitio["citas"] == 13
    assert sitio["subdominios"] == [{"dominio": "www6.marca-a.cl", "citas": 13}]


def test_sin_cliente_la_copia_de_c16_se_lee_del_proyecto_del_entorno(monkeypatch):
    from google.cloud import firestore

    from segunlaia.api.panel import __main__ as arranque

    proyectos = []

    class ClienteQueAnota:
        def __init__(self, project=None):
            proyectos.append(project)

    monkeypatch.setattr(firestore, "Client", ClienteQueAnota)
    copia = arranque._oficiales_del_entorno({"BQ_PROJECT": "proyecto-del-entorno"})
    assert isinstance(copia, O.OficialesEnCache)
    assert proyectos == ["proyecto-del-entorno"]


def test_una_cita_sin_url_del_sitio_de_otra_marca_es_de_terceros():
    d = O.origenes_de_marca("a", [_cita("google_ai_mode", None, "www.marca-b.cl", 4)], OFICIALES)
    assert _por_id(d)["corp_terceros"]["citas"] == 4




