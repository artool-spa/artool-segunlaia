"""`scripts/resolver_goto.py`: red a un archivo local, archivo a BigQuery aparte."""
from __future__ import annotations

import json
import os

from scripts import resolver_goto as S

G1 = "https://www.google.com/goto?url=AAA"
G2 = "https://www.google.com/goto?url=BBB"
G3 = "https://www.google.com/goto?url=CCC"
GEMINI = "https://vertexaisearch.cloud.google.com/grounding-api-redirect/ZZZ"
SITIO = "https://www.latercera.com/nota"


class _Transporte:
    def __init__(self, respuestas=None):
        self.respuestas = respuestas or {}
        self.pedidas: list[str] = []

    def __call__(self, url, timeout):
        self.pedidas.append(url)
        r = self.respuestas.get(url, (302, SITIO))
        if isinstance(r, Exception):
            raise r
        return r


def _pedir(urls, d, t, **kw):
    return S.pedir(urls, str(d), abrir=t, dormir=lambda _s: None,
                   salida=lambda *_: None, hilos=1, **kw)


def _filas(d):
    with open(os.path.join(d, S.ARCHIVO)) as f:
        return [json.loads(x) for x in f]


def test_pide_solo_goto_y_anota_cada_respuesta(tmp_path):
    t = _Transporte()
    _pedir([G1, GEMINI, G2], tmp_path, t)
    assert t.pedidas == [G1, G2]
    filas = _filas(tmp_path)
    assert [(f["url_redirectora"], f["url_final"], f["estado"], f["codigo"])
            for f in filas] == [(G1, SITIO, "ok", 302), (G2, SITIO, "ok", 302)]


def test_reanuda_sin_repetir_lo_terminal_y_reintenta_lo_transitorio(tmp_path):
    _pedir([G1, G2], tmp_path, _Transporte({G2: TimeoutError()}))
    t = _Transporte()
    _pedir([G1, G2, G3], tmp_path, t)
    assert t.pedidas == [G2, G3]
    assert S.leer_resultados(str(tmp_path))[G2]["estado"] == "ok"


def test_un_404_es_terminal_y_no_se_vuelve_a_pedir(tmp_path):
    _pedir([G1], tmp_path, _Transporte({G1: (404, None)}))
    t = _Transporte()
    _pedir([G1], tmp_path, t)
    assert t.pedidas == []


def test_captcha_detiene_la_corrida_y_no_cuenta_como_resuelta(tmp_path):
    sorry = "https://www.google.com/sorry/index?continue=x"
    t = _Transporte({G1: (302, sorry)})
    r = _pedir([G1, G2, G3], tmp_path, t)
    assert r["detenido"] and t.pedidas == [G1]
    assert _filas(tmp_path)[0]["bloqueo"] is True
    # y al reanudar se vuelve a pedir
    t2 = _Transporte()
    _pedir([G1, G2], tmp_path, t2)
    assert t2.pedidas == [G1, G2]


def test_429_detiene_la_corrida(tmp_path):
    t = _Transporte({G1: (429, None)})
    r = _pedir([G1, G2], tmp_path, t)
    assert r["detenido"] and t.pedidas == [G1]


def test_es_bloqueo_no_confunde_un_sitio_con_google():
    assert not S.es_bloqueo("ok", "https://www.googleblog.cl/x")
    assert not S.es_bloqueo("ok", SITIO)
    assert S.es_bloqueo("ok", "https://google.com/sorry")
    assert S.es_bloqueo("ok", "https://www.google.com/sorry/index?x")
    assert S.es_bloqueo("ok", "https://consent.google.com/x")
    assert S.es_bloqueo("ok", G2)
    assert S.es_bloqueo("http_503", None)


def test_translate_y_otros_hosts_de_google_son_destinos_legitimos():
    """Caso real del lote de prueba (2026-11-27): un goto lleva a
    translate.google.com/translate?u=<sitio>, el proxy de PROXIES."""
    assert not S.es_bloqueo("ok", "https://translate.google.com/translate?u=https://news.mongabay.com/x")
    assert not S.es_bloqueo("ok", "https://support.google.com/x")
    assert not S.es_bloqueo("ok", "https://www.google.com/maps/place/x")


def test_limite_acota_el_lote(tmp_path):
    t = _Transporte()
    _pedir([G1, G2, G3], tmp_path, t, limite=2)
    assert t.pedidas == [G1, G2]


def test_tolera_una_linea_cortada(tmp_path):
    (tmp_path / S.ARCHIVO).write_text(json.dumps(
        {"url_redirectora": G1, "url_final": SITIO, "estado": "ok",
         "resuelto_en": "2026-11-27 00:00:00", "bloqueo": False}) + "\n{\"url_red")
    assert list(S.leer_resultados(str(tmp_path))) == [G1]


# --- cargar ------------------------------------------------------------------

class _Cliente:
    def __init__(self, ya=()):
        self.ya = list(ya)
        self.sql: list[str] = []
        self.orden: list[str] = []
        self.insertadas: list[dict] = []

    def query(self, sql):
        self.sql.append(sql)
        filas = [{"url_redirectora": u} for u in self.ya] if "SELECT DISTINCT" in sql else []
        if " COPY " in sql:
            self.orden.append("respaldo")

        class _J:
            def result(self_inner):
                return filas
        return _J()

    def insert_rows_json(self, tabla, filas):
        self.orden.append("insert")
        self.insertadas.extend(filas)
        return []


def _archivo(d, filas):
    with open(os.path.join(d, S.ARCHIVO), "w") as f:
        for x in filas:
            f.write(json.dumps({"resuelto_en": "2026-11-27 00:00:00", "bloqueo": False,
                                "url_final": None, **x}) + "\n")


def test_cargar_seco_no_escribe(tmp_path):
    _archivo(tmp_path, [{"url_redirectora": G1, "url_final": SITIO, "estado": "ok"}])
    c = _Cliente()
    plan = S.cargar(c, "p", "d", str(tmp_path), salida=lambda *_: None)
    assert plan["insertar"] == 1
    assert c.orden == [] and c.insertadas == []


def test_cargar_una_fila_por_envoltorio_solo_terminal_y_nueva(tmp_path):
    _archivo(tmp_path, [
        {"url_redirectora": G1, "estado": "timeout"},
        {"url_redirectora": G1, "url_final": SITIO, "estado": "ok"},   # el último gana
        {"url_redirectora": G2, "estado": "timeout"},                  # transitorio
        {"url_redirectora": G3, "url_final": SITIO, "estado": "ok"},   # ya en la tabla
        {"url_redirectora": GEMINI + "1", "url_final": "https://google.com/sorry",
         "estado": "ok", "bloqueo": True},
    ])
    c = _Cliente(ya=[G3])
    plan = S.cargar(c, "p", "d", str(tmp_path), ejecutar=True, sello="X",
                    salida=lambda *_: None)
    assert c.orden == ["respaldo", "insert"]
    assert plan["respaldo"] == "respaldo_urls_resueltas_X"
    assert [(f["url_redirectora"], f["url_final"], f["estado"]) for f in c.insertadas] \
        == [(G1, SITIO, "ok")]
    assert set(c.insertadas[0]) == {"url_redirectora", "url_final", "estado", "resuelto_en"}


def test_cargar_sin_nada_nuevo_no_respalda(tmp_path):
    _archivo(tmp_path, [{"url_redirectora": G1, "url_final": SITIO, "estado": "ok"}])
    c = _Cliente(ya=[G1])
    S.cargar(c, "p", "d", str(tmp_path), ejecutar=True, salida=lambda *_: None)
    assert c.orden == []


def test_pendientes_acotan_a_la_corrida_y_a_ai_mode():
    class _C:
        sql = None

        def query(self, sql):
            _C.sql = sql

            class _J:
                def result(self_inner):
                    return [{"url": G2}, {"url": GEMINI}, {"url": G1}]
            return _J()
    assert S.pendientes_de_bq(_C(), "p", "d", "beta-v1-20261119") == [G1, G2]
    assert "run_id = 'beta-v1-20261119'" in _C.sql
    assert "platform IN ('google_ai_mode')" in _C.sql
    assert "https://www.google.com/goto?" in _C.sql


# --- gemini -------------------------------------------------------------------

def test_gemini_pide_solo_vertex_con_head(tmp_path, monkeypatch):
    usados = []
    monkeypatch.setattr(S.R, "_head_sin_seguir",
                        lambda u, t: (usados.append(("HEAD", u)), (302, SITIO))[1])
    monkeypatch.setattr(S.R, "_get_sin_seguir",
                        lambda u, t: (usados.append(("GET", u)), (302, SITIO))[1])
    S.pedir([G1, GEMINI], str(tmp_path), dormir=lambda _s: None, salida=lambda *_: None,
            hilos=1, plataforma="gemini")
    assert usados == [("HEAD", GEMINI)]


def test_goto_por_omision_usa_get(tmp_path, monkeypatch):
    usados = []
    monkeypatch.setattr(S.R, "_head_sin_seguir",
                        lambda u, t: (usados.append(("HEAD", u)), (302, SITIO))[1])
    monkeypatch.setattr(S.R, "_get_sin_seguir",
                        lambda u, t: (usados.append(("GET", u)), (302, SITIO))[1])
    S.pedir([G1, GEMINI], str(tmp_path), dormir=lambda _s: None, salida=lambda *_: None, hilos=1)
    assert usados == [("GET", G1)]


def test_gemini_que_vuelve_a_vertex_es_bloqueo(tmp_path):
    t = _Transporte({GEMINI: (302, GEMINI + "x")})
    r = S.pedir([GEMINI, GEMINI + "2"], str(tmp_path), abrir=t, dormir=lambda _s: None,
                salida=lambda *_: None, hilos=1, plataforma="gemini")
    assert r["detenido"] and t.pedidas == [GEMINI]


def test_pendientes_gemini_acotan_a_gemini():
    class _C:
        sql = None

        def query(self, sql):
            _C.sql = sql

            class _J:
                def result(self_inner):
                    return [{"url": G1}, {"url": GEMINI}]
            return _J()
    assert S.pendientes_de_bq(_C(), "p", "d", "r", "gemini") == [GEMINI]
    assert "platform IN ('gemini')" in _C.sql


def test_cargar_gemini_no_mezcla_goto(tmp_path):
    _archivo(tmp_path, [{"url_redirectora": G1, "url_final": SITIO, "estado": "ok"},
                        {"url_redirectora": GEMINI, "url_final": SITIO, "estado": "ok"}])
    c = _Cliente()
    S.cargar(c, "p", "d", str(tmp_path), ejecutar=True, plataforma="gemini",
             salida=lambda *_: None)
    assert [f["url_redirectora"] for f in c.insertadas] == [GEMINI]
    assert "grounding-api-redirect" in c.sql[0]
