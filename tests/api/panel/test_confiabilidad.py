"""La Confiabilidad en el panel (−100 a 100), junto a la Visibilidad.

Qué se exige:

* **El tramo lo da el signo**: positivo si es mayor que 0, negativo si es menor,
  «cero» si es exactamente 0 (`vistas.confiabilidad`). No hay tramo intermedio.
* **La cifra lleva su signo** y no lleva «/100».
* **La barra tiene el cero al medio**: la posición se lee de los estilos del
  nodo, no del texto.
* **La araña sigue siendo solo de Visibilidad**.
* **Sin datos** (la dimensión todavía no tiene filas) el panel no se rompe.
* **Grupo**: promedio de Confiabilidad + cada marca hija con su cifra y su
  frase; una hija negativa dentro de un grupo positivo.

Sin acceso a BigQuery: los dos stores son `PanelStoreEstatico`.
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

from segunlaia.api.panel import jerarquia as J
from segunlaia.api.panel import vistas
from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.panel import datos_grupos as G
from tests.api.panel.datos_panel import _verificador_falso

RAIZ = Path(__file__).resolve().parents[3]
U = 10.18   # el viejo margen: ya no separa nada, se conserva como valor de prueba
MENOS = "−"

# a=−20 (negativa) dentro de `puro` (positivo); b = (80 y 60) → 70; sub=60;
# c=20.  Grupo puro (hijas directas a, b, sub) = (−20 + 70 + 60) / 3 = 36,67.
# Grupo sub = 40.
PUNTAJES_CONF = {("a", "c1"): -20.0, ("b", "c1"): 80.0, ("b", "c2"): 60.0,
                 ("sub", "c2"): 60.0, ("c", "c2"): 20.0}


def _filas_conf(puntajes=None, sin=()):
    out = []
    for f in G.filas():
        clave = (f["brand_id"], f["category_id"])
        p = (puntajes or PUNTAJES_CONF).get(clave)
        if p is None or f["brand_id"] in sin:
            continue
        out.append({**f, "dimension": "confiabilidad", "puntaje": p})
    return out


def _cliente(conf="por-defecto", datos=None, con_store_conf=True):
    filas = _filas_conf() if conf == "por-defecto" else conf
    store_conf = (PanelStoreEstatico({"puntajes": filas})
                  if con_store_conf else None)
    app = create_panel_app(
        PanelStoreEstatico(datos or G.datos()), logos=CatalogoLogos(),
        token_verifier=_verificador_falso, jerarquia=G.jerarquia(),
        store_confiabilidad=store_conf)
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    return c


# ══ 1 · Los tramos y la cifra con signo ═══════════════════════════════════
# Nacidos verdes: no existían antes de este cambio; los mutantes del arnés
# (`mutacion_confiabilidad.py`) son lo que prueba que pueden fallar.


@pytest.mark.parametrize("valor, tramo, frase, texto", [
    (100.0, "positivo", vistas.FRASE_POSITIVA, "+100,0"),
    (U + 0.01, "positivo", vistas.FRASE_POSITIVA, "+10,2"),
    (U, "positivo", vistas.FRASE_POSITIVA, "+10,2"),   # sin borde: manda el signo
    (0.5, "positivo", vistas.FRASE_POSITIVA, "+0,5"),
    (0.0, "cero", vistas.FRASE_CERO, "0,0"),
    (-0.5, "negativo", vistas.FRASE_NEGATIVA, MENOS + "0,5"),
    (-U, "negativo", vistas.FRASE_NEGATIVA, MENOS + "10,2"),
    (-U - 0.01, "negativo", vistas.FRASE_NEGATIVA, MENOS + "10,2"),
    (-100.0, "negativo", vistas.FRASE_NEGATIVA, MENOS + "100,0"),
    (-36.8, "negativo", vistas.FRASE_NEGATIVA, MENOS + "36,8"),
])
def test_el_tramo_y_la_cifra_con_signo_en_los_bordes(valor, tramo, frase, texto):
    c = vistas.confiabilidad(valor)
    assert (c["tramo"], c["frase"], c["texto"]) == (tramo, frase, texto)
    assert c["valor"] == valor and c["sin_dato"] is False


def test_ya_no_hay_umbral_de_tendencia_ni_en_la_ayuda_ni_en_el_codigo():
    ayuda = vistas.confiabilidad_de_marca(None)["ayuda"]
    assert MENOS + "100 a 100" in ayuda
    assert "10,18" not in ayuda and "tendencia" not in ayuda
    codigo = [x for x in (RAIZ / "segunlaia/api/panel/vistas.py").read_text().splitlines()
              if not x.lstrip().startswith("#")]
    assert not [x for x in codigo if re.search(r"10[.,]18", x)]


def test_un_cero_negativo_de_redondeo_no_lleva_signo():
    assert vistas.confiabilidad(-0.04)["texto"] == "0,0"


def test_las_frases_son_las_acordadas_y_sin_jerga():
    assert vistas.FRASE_POSITIVA == "Se la menciona más en tono positivo que negativo"
    assert vistas.FRASE_NEGATIVA == "Se la menciona más en tono negativo que positivo"
    assert vistas.FRASE_CERO == "Ni a favor ni en contra"


# ══ 2 · La ficha de la marca ══════════════════════════════════════════════


def test_la_ficha_trae_la_confiabilidad_de_SU_categoria():
    c = _cliente()
    d1 = c.get("/api/marca/b?categoria=c1").json()["confiabilidad"]
    d2 = c.get("/api/marca/b?categoria=c2").json()["confiabilidad"]
    assert (d1["valor"], d2["valor"]) == (80.0, 60.0)
    assert d1["texto"] == "+80,0" and d1["tramo"] == "positivo"


def test_la_marca_negativa_se_lee_negativa():
    d = _cliente().get("/api/marca/a").json()["confiabilidad"]
    assert d["texto"] == MENOS + "20,0" and d["frase"] == vistas.FRASE_NEGATIVA


def test_sin_store_de_confiabilidad_la_ficha_sale_como_antes():
    d = _cliente(con_store_conf=False).get("/api/marca/a").json()
    assert "confiabilidad" not in d


def test_la_araña_es_solo_de_visibilidad_y_no_se_mueve_con_la_confiabilidad():
    con = _cliente().get("/api/marca/a").json()
    sin = _cliente(con_store_conf=False).get("/api/marca/a").json()
    assert con["arana"] == sin["arana"]
    assert con["superficies"] == sin["superficies"]
    ejes = json.dumps(con["arana"])
    assert "-20" not in ejes and MENOS not in ejes


# ══ 3 · La dimensión sin datos ════════════════════════════════════════════


def test_dimension_sin_filas_la_ficha_no_se_rompe_y_lo_dice_en_neutro():
    r = _cliente(conf=[]).get("/api/marca/a")
    assert r.status_code == 200
    c = r.json()["confiabilidad"]
    assert c["sin_dato"] is True and c["valor"] is None
    assert c["frase"] == vistas.SIN_DATO_CONFIABILIDAD
    assert c["tramo"] is None and c["texto"] == "—"


def test_dimension_sin_filas_el_grupo_no_se_rompe_ni_reclama_marca_por_marca():
    d = _cliente(conf=[]).get("/api/marca/puro").json()
    vis, conf = d["solo_grupo"] and d["grupo"]["dimensiones"]
    assert conf["dimension"] == "confiabilidad"
    assert conf["puntaje"]["sin_dato"] is True and conf["marcas"] == []
    assert conf["aviso"] is None and conf["parcial"] is False
    assert vis["puntaje"]["valor"] == 60.0          # la Visibilidad, intacta


def test_marca_sin_fila_de_confiabilidad_en_una_dimension_con_datos():
    filas = _filas_conf(sin=("a",))
    c = _cliente(conf=filas).get("/api/marca/a").json()["confiabilidad"]
    assert c["sin_dato"] is True


# ══ 4 · El grupo ══════════════════════════════════════════════════════════


def _dims(c, bid):
    d = c.get(f"/api/marca/{bid}").json()["grupo"]["dimensiones"]
    return {x["dimension"]: x for x in d}


def test_el_grupo_trae_visibilidad_y_confiabilidad_en_ese_orden():
    g = _cliente().get("/api/marca/puro").json()["grupo"]["dimensiones"]
    assert [x["dimension"] for x in g] == ["visibilidad", "confiabilidad"]
    assert [x["nombre"] for x in g] == ["Visibilidad", "Confiabilidad"]


def test_la_visibilidad_del_grupo_conserva_su_forma():
    vis = _dims(_cliente(), "puro")["visibilidad"]
    assert vis["puntaje"] == {"valor": 60.0, "sin_dato": False}
    assert "escala" not in vis and "ayuda" not in vis
    assert vis["marcas"][0]["puntaje"] == {
        "valor": 80.0, "cero_medido": False, "sin_dato": False}


def test_grupo_positivo_con_una_hija_negativa():
    conf = _dims(_cliente(), "puro")["confiabilidad"]
    assert conf["escala"] == "con_signo"
    assert conf["puntaje"]["valor"] == pytest.approx(110 / 3)
    assert conf["puntaje"]["texto"] == "+36,7"
    assert conf["puntaje"]["frase"] == vistas.FRASE_POSITIVA
    por = {m["brand_id"]: m["puntaje"] for m in conf["marcas"]}
    assert por["a"]["texto"] == MENOS + "20,0"
    assert por["a"]["frase"] == vistas.FRASE_NEGATIVA
    assert por["b"]["valor"] == 70.0            # promedio de SUS categorías
    assert por["sub"]["frase"] == vistas.FRASE_POSITIVA
    # La negativa va al final: de la más alta a la más baja.
    assert [m["brand_id"] for m in conf["marcas"]][-1] == "a"
    assert conf["ayuda"] == vistas.confiabilidad_de_marca(None)["ayuda"]


def test_el_promedio_del_grupo_es_simple_y_se_calcula_sobre_las_filas_con_signo():
    conf = _dims(_cliente(), "sub")["confiabilidad"]
    assert conf["puntaje"]["valor"] == 40.0     # (60 + 20) / 2
    # Una hija negativa mueve el promedio: con c = −30 es (60 − 30) / 2 = 15.
    filas = _filas_conf({**PUNTAJES_CONF, ("c", "c2"): -30.0})
    assert _dims(_cliente(conf=filas), "sub")["confiabilidad"][
        "puntaje"]["valor"] == 15.0


def test_ficha_de_una_madre_con_fila_trae_su_confiabilidad_y_la_del_grupo():
    d = _cliente().get("/api/marca/sub").json()
    assert d["confiabilidad"]["valor"] == 60.0
    assert [x["dimension"] for x in d["grupo"]["dimensiones"]] == [
        "visibilidad", "confiabilidad"]


def test_el_aviso_de_parcialidad_tambien_corre_para_la_confiabilidad():
    filas = _filas_conf(sin=("a",))
    conf = _dims(_cliente(conf=filas), "puro")["confiabilidad"]
    assert conf["parcial"] is True and "Marca A" in conf["aviso"]
    # `c` es nieta de `puro` y no cuenta: sin ella `puro` sigue completo.
    sin_c = _dims(_cliente(conf=_filas_conf(sin=("c",))), "puro")["confiabilidad"]
    assert sin_c["parcial"] is False


def test_sin_store_de_confiabilidad_el_grupo_solo_trae_visibilidad():
    g = _cliente(con_store_conf=False).get("/api/marca/puro").json()
    assert [x["dimension"] for x in g["grupo"]["dimensiones"]] == ["visibilidad"]


def test_los_textos_de_confiabilidad_no_traen_jerga_de_desarrollo():
    from tests.api.panel.test_fichas_de_grupo import PROHIBIDO, _textos
    prohibido = re.compile(
        PROHIBIDO.pattern + r"|conf-f|\bD[12]\b|corrida|/100", re.I)
    c = _cliente()
    for bid in ("puro", "sub", "a"):
        d = c.get(f"/api/marca/{bid}").json()
        bloques = [d["grupo"]] if "grupo" in d else []
        if "confiabilidad" in d:
            bloques.append(d["confiabilidad"])
        for b in bloques:
            for t in _textos(b):
                assert not prohibido.search(t), t
            for clave in ("ayuda", "frase"):
                for x in _hojas(b, clave):
                    assert not prohibido.search(x), x


def _hojas(x, clave):
    if isinstance(x, dict):
        for k, v in x.items():
            if k == clave and isinstance(v, str):
                yield v
            else:
                yield from _hojas(v, clave)
    elif isinstance(x, list):
        for v in x:
            yield from _hojas(v, clave)


def test_puntaje_de_grupo_acepta_las_dos_dimensiones_a_la_vez():
    filas = [{**f, "dimension": "visibilidad"} for f in G.filas()] + _filas_conf()
    a, b = J.puntaje_de_grupo(
        G.jerarquia(), "puro", filas, ("visibilidad", "confiabilidad"))
    assert (a.puntaje, b.puntaje) == (60.0, pytest.approx(110 / 3))


# ══ 5 · El front, ejecutado ═══════════════════════════════════════════════

EXIGIR = os.environ.get("PANEL_FRONT_EJECUTADO") == "exigir"


@pytest.fixture(scope="module")
def front(tmp_path_factory) -> dict:
    if shutil.which("node") is None:
        motivo = "no hay `node` para ejecutar el front"
        if EXIGIR:
            pytest.fail(motivo)
        pytest.skip(motivo)
    from tests.api.panel.test_front_ejecutado import ARNES, _payload

    c = _cliente()
    sin = _cliente(conf=[])
    rutas = {
        "positiva": ("b", "c1"), "negativa": ("a", None),
        "grupo": ("sub", None), "puro": ("puro", None),
        "sinDatos": ("a", None),
    }
    pantallas = {
        "/api/marca/b?categoria=c1": c.get("/api/marca/b?categoria=c1").json(),
        "/api/marca/a": c.get("/api/marca/a").json(),
        "/api/marca/sub": c.get("/api/marca/sub").json(),
        "/api/marca/puro": c.get("/api/marca/puro").json(),
    }
    carga = _payload()
    carga["confiabilidad"] = {"rutas": rutas, "pantallas": pantallas}
    carga["confiabilidad"]["rutas"].pop("sinDatos")
    tmp = tmp_path_factory.mktemp("front_conf") / "panel_front_conf.json"
    tmp.write_text(json.dumps(carga, ensure_ascii=False), encoding="utf-8")
    r = subprocess.run(["node", str(ARNES), str(tmp)], cwd=RAIZ,
                       capture_output=True, text=True)
    assert r.returncode == 0, (r.stderr or "")[-2000:]
    salida = json.loads(r.stdout)["confiabilidad"]

    # La dimensión sin filas, en una segunda corrida con otro payload.
    carga["confiabilidad"] = {
        "rutas": {"sinDatos": ("a", None), "puroSinDatos": ("puro", None)},
        "pantallas": {"/api/marca/a": sin.get("/api/marca/a").json(),
                      "/api/marca/puro": sin.get("/api/marca/puro").json()},
    }
    tmp.write_text(json.dumps(carga, ensure_ascii=False), encoding="utf-8")
    r = subprocess.run(["node", str(ARNES), str(tmp)], cwd=RAIZ,
                       capture_output=True, text=True)
    assert r.returncode == 0, (r.stderr or "")[-2000:]
    salida.update(json.loads(r.stdout)["confiabilidad"])
    return salida


def test_el_front_pinta_la_cifra_con_signo_la_frase_y_sin_100(front):
    p = front["positiva"]
    assert p["cifra"] == "+80,0" and p["frase"] == vistas.FRASE_POSITIVA
    n = front["negativa"]
    assert n["cifra"] == MENOS + "20,0" and n["frase"] == vistas.FRASE_NEGATIVA
    assert "/100" not in p["tarjeta"] and "/100" not in n["tarjeta"]


def test_el_front_pone_las_barras_con_el_cero_al_medio(front):
    # +80: arranca en el cero (50 %) y mide 40 % hacia la derecha.
    # −20: mide 10 % y TERMINA en el cero: empieza en 40 %. La plataforma sin
    # dato no dibuja barra, y sin promedio de la categoría no hay marca.
    d = front["directas"]
    assert [(b["left"], b["width"]) for b in d["conPromedio"]] == [("50%", "40%"), ("40%", "10%")]
    assert [(b["left"], b["width"], b["marca"]) for b in d["sinPromedio"]] == [
        ("50%", "40%", None), ("40%", "10%", None)]
    assert d["sinDato"] == ["Sin dato en esta plataforma"]


def test_la_marca_del_promedio_cae_en_su_valor_sobre_la_escala(front):
    # Promedio +30 → 65 % de la pista; −40 → 30 %: el cero al medio más la
    # mitad del valor.
    assert [b["marca"] for b in front["directas"]["conPromedio"]] == ["65%", "30%"]


def test_el_conteo_de_menciones_se_rotula_y_las_pendientes_solo_si_las_hay(front):
    c = front["conteo"]
    assert c["sin"] is None
    assert "Menciones juzgadas" in c["con"] and "12 a favor" in c["con"]
    assert "5 neutras" in c["con"] and "2 en contra" in c["con"]
    assert "3 menciones sin acuerdo entre los jueces" in c["con"]
    assert "sin acuerdo" not in c["sinPendientes"] and "1 neutra" in c["sinPendientes"]
    # No se presenta como la base del puntaje.
    assert "puede no coincidir" in c["con"]


def test_la_escala_del_radar_es_el_menor_valor_redondo_con_holgura(front):
    """Máximo de las series → eje: con un 10 % de holgura (20 ya no cabe en un
    eje de 20), y sin nada positivo o con un valor alto, la escala completa."""
    assert front["escalas"] == {"18": 20, "19": 25, "20": 25, "10": 20,
                                "45": 50, "60": 100, "0": 100}


def test_el_logo_usa_la_url_del_servidor_y_si_no_el_archivo_de_siempre(front):
    assert front["logos"]["conUrl"] == "https://recursos.ejemplo/logos/a.png?v=7"
    assert front["logos"]["sinUrl"] == "/static/logos/a%20b.png"


def test_el_front_trae_la_ayuda_de_la_escala(front):
    # «¿Cómo se lee este indicador?» dice los dos extremos de la escala con
    # signo, y ninguna cifra medida.
    (ayuda,) = [a for a in front["positiva"]["ayudaDeLaTarjeta"]]
    assert MENOS + "100: todas las respuestas te ponen en duda" in ayuda and "+100: todas te muestran como confiable" in ayuda
    assert "10,18" not in ayuda


def test_el_front_no_dibuja_araña_con_la_confiabilidad(front):
    # La araña es la de Visibilidad (la fixture de superficies de `b` y `a`
    # tiene una sola superficie: menos de tres ejes, no se dibuja), y
    # la tarjeta de Confiabilidad no la trae.
    assert front["positiva"]["arana"] == 0 and front["positiva"]["aranaEnLaTarjeta"] == 0
    # La ficha ya no lleva el enlace al detalle por plataforma y sus respuestas.
    assert "Ver el detalle por plataforma y sus respuestas" not in front["positiva"]["texto"]


def test_el_front_pinta_el_grupo_con_confiabilidad_y_sus_hijas(front):
    g = front["puro"]
    filas_conf = [f for f in g["filasDeGrupo"] if f["cifra"].startswith((MENOS, "+"))]
    # Visibilidad: la cifra sola, sin «/100»; Confiabilidad: con signo.
    assert len(g["filasDeGrupo"]) == 6 and len(filas_conf) == 3
    neg = [f for f in filas_conf if f["cifra"].startswith(MENOS)]
    assert len(neg) == 1 and vistas.FRASE_NEGATIVA in neg[0]["texto"]
    assert "Marca A" in neg[0]["texto"]
    assert all("/100" not in f["texto"] for f in g["filasDeGrupo"])
    # La barra de la hija negativa está del lado izquierdo del cero.
    (barra,) = neg[0]["barras"]
    assert barra["left"] == "40%"
    assert "+36,7" in g["texto"] and vistas.FRASE_POSITIVA in g["texto"]
    # Una barra con cero al medio por cada hija: tres. Y la ayuda de la
    # escala, una vez.
    assert len(g["barras"]) == 3
    assert len(g["ayuda"]) == 1 and MENOS + "100 a 100" in g["ayuda"][0]


def test_el_front_sin_datos_no_se_rompe_y_dice_que_no_hay(front):
    s = front["sinDatos"]
    assert vistas.SIN_DATO_CONFIABILIDAD in s["tarjeta"]
    assert s["barrasDeLaTarjeta"] == []  # sin dato no se dibuja una barra
    assert len(s["ayudaDeLaTarjeta"]) == 1  # la escala se explica igual
    g = front["puroSinDatos"]
    assert "aún no tiene puntaje" in g["texto"]
    assert "Puntaje parcial" not in g["texto"]


# ══ 6 · El armado del servicio y la hoja de estilos ═══════════════════════


def test_el_arranque_sirve_la_confiabilidad_con_el_MISMO_pin_que_la_visibilidad(
        monkeypatch):
    from google.cloud import bigquery

    from segunlaia.api.panel import __main__ as arranque

    monkeypatch.setattr(bigquery, "Client", lambda project=None: object())
    monkeypatch.setenv("RUN_ID", "run-de-prueba")
    capturado = {}
    monkeypatch.setattr(
        arranque, "create_panel_app",
        lambda store, **kw: capturado.update(store=store, **kw))
    arranque.construir(token_verifier=_verificador_falso)
    vis, conf = capturado["store"], capturado["store_confiabilidad"]
    assert (vis.dimension, conf.dimension) == ("visibilidad", "confiabilidad")
    from segunlaia.api.panel.store import FORMULA_VERSION
    assert (vis.formula_version, conf.formula_version) == (
        FORMULA_VERSION["visibilidad"], FORMULA_VERSION["confiabilidad"])
    pin = ("run_id", "matcher_version", "escenario_pesos", "confianza_umbral",
           "supresiones_version")
    assert {k: conf.huella[k] for k in pin} == {k: vis.huella[k] for k in pin}
    assert conf.huella["run_id"] == "run-de-prueba"


def test_la_barra_dibuja_el_cero_al_medio_en_la_hoja_de_estilos():
    css = (RAIZ / "segunlaia/api/panel/static/styles.css").read_text()
    bloque = re.search(r"\.ficha \.pista\.signo-p::after\s*\{([^}]*)\}", css).group(1)
    assert "left: 50%" in bloque
    assert re.search(r"\.ficha \.pista\s*\{[^}]*position: relative", css)
    assert re.search(r"\.ficha \.pista i\s*\{[^}]*position: absolute", css)
