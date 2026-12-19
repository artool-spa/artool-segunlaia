"""El exportador del paquete de datos, con BigQuery y Firestore simulados.

Cada regla del exportador tiene aquí un test que se vio fallar con la regla
rota (ver `mutacion_exportar.py`): lista blanca, marcas ocultas, gremio, sal
fuera del disco y guardia de cobertura.
"""
from __future__ import annotations

import base64
import copy
import json
from pathlib import Path

import pytest

from segunlaia.paquete_de_datos import esquema as E
from segunlaia.paquete_de_datos import exportar as X
from tests.paquete_de_datos import muestra as M

RUBRO = "rubro-x"
ALFA, BETA, OCULTA = M.ALFA, "beta-x", "marca-oculta"
OCULTAS = frozenset({(RUBRO, OCULTA)})
PIN = X.Pin(run_id=M.RUN, matcher_version="alias-x", escenario_pesos="E",
            supresiones_version=None, confianza_umbral="sin_margen",
            extractor_version=M.VER)
NOMBRES = {ALFA: "Alfa Ficticia", BETA: "Beta X", OCULTA: "Oculta"}
CALC = "2026-01-15T12:00:00+00:00"


# ------------------------------------------------------------ simulación

class LectorSimulado:
    """Devuelve filas fijas por consulta. Las columnas que «proyecta» son las
    claves de sus filas (o `columnas[nombre]`), y pasan por la lista blanca
    igual que en BigQuery."""

    def __init__(self, filas: dict[str, list[dict]],
                 columnas: dict[str, list[str]] | None = None) -> None:
        self.filas = filas
        self.columnas = columnas or {}
        self.consultas: list[X.Consulta] = []

    def _cols(self, nombre: str) -> list[str]:
        if nombre in self.columnas:
            return self.columnas[nombre]
        return sorted({k for f in self.filas.get(nombre, []) for k in f})

    def estimar(self, c: X.Consulta) -> int:
        self.consultas.append(c)
        X.exigir_lista_blanca(c.nombre, self._cols(c.nombre))
        return 1_000_000

    def leer(self, c: X.Consulta) -> list[dict]:
        X.exigir_lista_blanca(c.nombre, self._cols(c.nombre))
        return copy.deepcopy(self.filas.get(c.nombre, []))

    @property
    def bytes_facturados(self) -> int:
        return 0


class ModeracionSimulada:
    disponible = lee_decisiones = lee_oficiales = True

    def __init__(self, oficiales=(), decisiones=None, publicados=None):
        self._of = list(oficiales)
        self._dec = decisiones or {}
        self._pub = publicados

    def rubros_publicados(self):
        return self._pub

    def oficiales(self):
        return list(self._of)

    def decisiones(self, run_id, extractor_version, brand_id):
        return dict(self._dec.get(brand_id, {}))


#: Alfa y Beta son del grupo de una madre que no está en ningún rubro
#: publicado; tiene un sitio oficial. La oculta también es del grupo.
MADRE = "madre-x"
GRUPO = {ALFA: (BETA, MADRE), BETA: (ALFA, MADRE)}


class JerarquiaSimulada:
    #: La configuración completa: más marcas y rubros que los publicados.
    preguntables = {ALFA: (RUBRO, "otro-rubro"), BETA: (RUBRO,), OCULTA: (RUBRO,),
                    MADRE: (), "solo-config": ("tercer-rubro",)}

    def nombre(self, brand_id):
        return {**NOMBRES, MADRE: "Madre X"}.get(brand_id)

    def del_grupo(self, brand_id):
        return GRUPO.get(brand_id, ())

    def nombres_del_grupo(self, brand_id):
        return ()

    def mirada_de_conviene(self, brand_id):
        return {"sujeto": "consumidor", "solidez": False}


def _fila(dim: str, bid: str, cat: str, puntaje: float, pos: int, n: int) -> dict:
    return {"brand_id": bid, "nombre": NOMBRES.get(bid, bid), "category_id": cat,
            "categoria_marcas": n, "dimension": dim, "dimensiones_del_indice": 7,
            "puntaje": puntaje, "posicion_categoria": pos, "empatada_con": [],
            "percentil_en_categoria": 50.0, "respuestas": 18, "calculado_at": CALC,
            "presencia": 80.0, "prominencia": 60.0}


def _sup(bid: str, cat: str) -> list[dict]:
    return [{"brand_id": bid, "category_id": cat, "plataforma": p, "peso": 1 / 6,
             "peso_es_juicio": False, "puntaje": 10.0, "respuestas": 3,
             "presencia": 50.0, "prominencia": 20.0} for p in E.PLATAFORMAS]


def _fuente(rid, nivel, sujeto, plat, url, dominio, reactivo="2.1", pos=1,
            estado="no_requeria"):
    return {"response_id": rid, "plataforma": plat,
            "nivel_bq": "brand" if nivel == "marca" else "category",
            "brand_id": sujeto if nivel == "marca" else None,
            "category_id": sujeto if nivel == "categoria" else None,
            "reactivo_id": reactivo, "registro": "base", "run_index": 1,
            "position": pos, "url_final": url, "dominio_real": dominio,
            "estado_resolucion": estado}


def filas_simuladas(categorias=(RUBRO,), largo: int = 100_000) -> dict[str, list[dict]]:
    """Una medición chica: `ALFA` y `BETA` en cada categoría, y `OCULTA` en
    `RUBRO`, con filas en todas las consultas (también las de la oculta, que
    el exportador tiene que descartar)."""
    marcas = [(ALFA, 60.0), (BETA, 30.0), (OCULTA, 45.0)]
    out: dict[str, list[dict]] = {}
    for archivo, dim in E.DIMENSIONES.items():
        out[f"puntajes:{archivo}"] = [
            _fila(dim, b, c, p, i + 1, 3) for c in categorias
            for i, (b, p) in enumerate(sorted(marcas, key=lambda x: -x[1]))
            if b != OCULTA or c == RUBRO]
        out[f"superficies:{archivo}"] = [s for c in categorias for b, _ in marcas
                                         for s in _sup(b, c)]
        out[f"nombradas:{archivo}"] = [{"category_id": c, "brand_id": b}
                                       for c in categorias for b, _ in marcas
                                       if b != BETA or archivo != "recomendacion"]
    out["apertura"] = [{"brand_id": b, "category_id": c, "plataforma": p,
                        "reactivo_id": "1.1", "respuestas": 3, "apariciones": 2}
                       for c in categorias for b, _ in marcas for p in E.PLATAFORMAS]
    for k in ("confiabilidad", "recomendacion"):
        out[f"conteo:{k}"] = [{"brand_id": b, "category_id": c, "a_favor": 2,
                               "neutras": 1, "mixtas": 0, "en_contra": 1,
                               "pendientes": 0, "total": 4}
                              for c in categorias for b, _ in marcas]
    out["fuentes"] = [
        _fuente("r-alfa-1", "marca", ALFA, "chatgpt", "https://alfa-ficticia.example/a",
                "alfa-ficticia.example"),
        _fuente("r-alfa-1", "marca", ALFA, "chatgpt", "https://www.sofofa.cl/nota",
                "sofofa.cl", pos=2),
        _fuente("r-alfa-2", "marca", ALFA, "gemini", None, "diario.example",
                estado="pendiente"),
        _fuente("r-oculta", "marca", OCULTA, "claude", "https://oculta.example/x",
                "oculta.example"),
        _fuente("r-cat-1", "categoria", RUBRO, "perplexity", "https://diario.example/b",
                "diario.example", reactivo="1.1"),
    ]
    out["preguntas"] = [
        {"nivel_bq": "brand", "brand_id": b, "category_id": None, "reactivo_id": r,
         "registro": "base", "texto": f"¿{r} {b}?", "textos": 1}
        for b in (ALFA, BETA, OCULTA) for r in ("2.1", "1.1")] + [
        {"nivel_bq": "category", "brand_id": None, "category_id": RUBRO,
         "reactivo_id": "1.1", "registro": "base", "texto": "¿Qué marcas?", "textos": 1}]
    out["preguntas_conviene"] = [{"brand_id": ALFA, "registro": "base",
                                  "prompt_text": "¿Me conviene Alfa?"},
                                 {"brand_id": OCULTA, "registro": "base",
                                  "prompt_text": "¿Me conviene la oculta?"}]
    x = M._alfa()
    out["extraccion_respuestas"] = [
        {k: r[k] for k in X.LISTA_BLANCA["extraccion_respuestas"]} for r in x.resp.values()]
    out["extraccion_items"] = [
        {k: i[k] for k in X.LISTA_BLANCA["extraccion_items"]} for i in x.items
        if i["seccion"] in X.SECCIONES_PUBLICAS]
    out["largos"] = [{"response_id": rid, "largo_respuesta": largo} for rid in x.resp]
    out["resumen_rubros"] = [{"category_id": c, "puntaje_medio": 45.0, "puntaje_max": 60.0,
                               "marcas_en_cero": 0} for c in categorias]
    out["ocultas"] = [{"brand_id": OCULTA, "category_id": RUBRO, "puntaje": 45.0}]
    out["medicion"] = [{"plataforma": p, "platform_detail": d, "respuestas": 10,
                        "desde": "2026-01-02T00:00:00+00:00",
                        "hasta": "2026-01-09T00:00:00+00:00"}
                       for p, d in (("chatgpt", "gpt-x"), ("perplexity", "perplexity/sonar"),
                                    ("google_ai_mode", "serpapi/google_ai_mode"))]
    return out


OFICIALES = [{"brand_id": ALFA, "tipo": "sitio", "clave": "alfa-ficticia.example"},
             {"brand_id": OCULTA, "tipo": "sitio", "clave": "oculta.example"},
             {"brand_id": MADRE, "tipo": "sitio", "clave": "madre.example"},
             {"brand_id": "ajena", "tipo": "sitio", "clave": "ajena.example"}]


def correr(tmp_path: Path, filas=None, *, listados=(RUBRO,), umbral=0.75,
           carpeta="paq", **kw) -> tuple[X.Resultado, Path, LectorSimulado]:
    lector = LectorSimulado(filas if filas is not None else filas_simuladas())
    destino = tmp_path / carpeta
    res = X.exportar(lector, pin=PIN, proyecto="p", dataset="d", listados=list(listados),
                     moderacion=kw.pop("moderacion", ModeracionSimulada(OFICIALES)),
                     jerarquia=JerarquiaSimulada(), carpeta=destino, umbral=umbral,
                     ocultas=kw.pop("ocultas", OCULTAS),
                     nombre_de_rubro=lambda c: c.replace("-", " ").capitalize(),
                     generado_at="2026-01-20T09:00:00+00:00", avisar=lambda s: None, **kw)
    return res, destino, lector


def _todo_el_texto(carpeta: Path) -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted(carpeta.rglob("*"))
                     if p.is_file())


# ------------------------------------------------------------------ tests

def test_el_paquete_exportado_valida_y_trae_lo_publicado(tmp_path):
    res, destino, _ = correr(tmp_path)
    man = E.validar_paquete(destino)
    assert man == res.manifiesto
    assert [r["category_id"] for r in man["rubros"]] == [RUBRO]
    vis = json.loads((destino / "visibilidad.json").read_text())
    assert {f["brand_id"] for f in vis["puntajes"]} == {ALFA, BETA}
    assert set(json.loads((destino / "comunes/fuentes.json").read_text())) == {ALFA}
    assert (destino / f"cualitativa/{ALFA}.json").exists()
    # Recomendación: Beta no fue nombrada → sin menciones.
    rec = json.loads((destino / "recomendacion.json").read_text())
    assert rec["sin_menciones"] == [[RUBRO, BETA]]
    # Su puntaje va vacío (BigQuery trae 0,0) y su desglose por plataforma
    # también; las demás filas lo conservan.
    pts = {f["brand_id"]: f["puntaje"] for f in rec["puntajes"]}
    assert pts[BETA] is None and pts[ALFA] is not None
    assert all(s["puntaje"] is None for s in rec["superficies"][f"{BETA}|{RUBRO}"])
    assert all(s["puntaje"] is not None for s in rec["superficies"][f"{ALFA}|{RUBRO}"])
    filas_csv = (destino / "csv/puntajes.csv").read_text().splitlines()
    beta_rec = next(x for x in filas_csv if x.startswith(f"recomendacion_espontanea,{BETA},"))
    assert beta_rec.split(",")[6] == ""
    med = json.loads((destino / "medicion.json").read_text())
    assert {p["plataforma"]: p["modelo"] for p in med["plataformas"]} == {
        "chatgpt": "gpt-x", "perplexity": "sonar", "google_ai_mode": None}


def test_dos_exportaciones_dan_los_mismos_bytes_salvo_el_identificador_opaco(tmp_path):
    _, a, _ = correr(tmp_path, carpeta="a")
    _, b, _ = correr(tmp_path, carpeta="b")
    for p in sorted(a.rglob("*")):
        if p.is_file() and p.name not in ("manifiesto.json", "fuentes_detalle.csv"):
            assert p.read_bytes() == (b / p.relative_to(a)).read_bytes(), p
    refs = lambda d: {f["respuesta_ref"] for f in E.leer_csv_canonico(  # noqa: E731
        E.DETALLE_CSV, (d / E.DETALLE_CSV).read_bytes())[0]}
    assert refs(a) and not refs(a) & refs(b)   # sal nueva en cada paquete


# ── lista blanca ────────────────────────────────────────────────────────

def test_una_columna_fuera_de_la_lista_blanca_detiene_la_exportacion(tmp_path):
    filas = filas_simuladas()
    for f in filas["largos"]:
        f["answer_text"] = "la respuesta entera"
    with pytest.raises(X.ColumnaFueraDeLista, match="answer_text"):
        correr(tmp_path, filas)
    assert not (tmp_path / "paq").exists()


def test_la_lista_blanca_se_exige_tambien_en_el_resultado(tmp_path):
    """El dry-run puede declarar un esquema y el resultado traer otro."""
    filas = filas_simuladas()
    lector = LectorSimulado(filas, columnas={"largos": ["response_id", "largo_respuesta"]})
    for f in filas["largos"]:
        f["answer_text"] = "x"
    lector.columnas = {"largos": ["response_id", "largo_respuesta"]}
    orig = lector.leer
    lector.leer = lambda c: (lector.columnas.pop(c.nombre, None), orig(c))[1]
    with pytest.raises(X.ColumnaFueraDeLista):
        X.exportar(lector, pin=PIN, proyecto="p", dataset="d", listados=[RUBRO],
                   moderacion=ModeracionSimulada(), jerarquia=JerarquiaSimulada(),
                   carpeta=tmp_path / "paq", ocultas=OCULTAS, avisar=lambda s: None)


def test_una_consulta_sin_lista_blanca_no_corre():
    with pytest.raises(X.ColumnaFueraDeLista, match="no tiene lista blanca"):
        X.exigir_lista_blanca("otra", ["brand_id"])


def test_un_registro_anidado_no_pasa_la_lista_blanca():
    class Campo:
        def __init__(self, name, field_type):
            self.name, self.field_type = name, field_type
    with pytest.raises(X.ColumnaFueraDeLista, match="registro"):
        X._columnas_planas([Campo("brand_id", "STRING"), Campo("superficies", "RECORD")],
                           "puntajes:visibilidad")


def test_ninguna_lista_blanca_tiene_texto_de_respuestas_ni_datos_privados():
    prohibidas = {"answer_text", "raw_item", "title", "url_original", "sujeto_nombre",
                  "organismo", "monto", "salida_cruda", "sources", "query_fan_out"}
    for nombre, cols in X.LISTA_BLANCA.items():
        assert not cols & prohibidas, nombre


def test_cada_consulta_tiene_lista_blanca_y_el_pin_completo():
    alcance = X.rubros_del_paquete([RUBRO], OCULTAS)
    cs = X.consultas(PIN, "p", "d", alcance, X.formulas(PIN))
    assert {c.nombre.split(":")[0] for c in cs} == set(X.LISTA_BLANCA)
    for c in cs:
        if c.nombre.startswith(("puntajes", "superficies")):
            for p in ("@run_id", "@matcher_version", "@escenario_pesos", "@dimension",
                      "@formula_version", "@confianza_umbral", "@supresiones_version"):
                assert p in c.sql, (c.nombre, p)


# ── marcas ocultas ─────────────────────────────────────────────────────

def test_las_ocultas_son_las_del_codigo_mas_las_pedidas():
    from segunlaia.api.panel import sin_menciones as SM

    oc = X.ocultas_del_sitio_publico([X.par_oculto("farmacias:farmacias-belen")])
    assert oc == {*SM.OCULTAS_POR_DECISION, ("farmacias", "farmacias-belen")}
    args = X._argumentos(["--proyecto", "p", "--dataset", "d", "--run-id", "r",
                          "--matcher", "m", "--escenario", "E", "--supresiones", "NULL",
                          "--ocultar", "a:b", "--ocultar", "c:d"])
    assert args.ocultar == [("a", "b"), ("c", "d")]
    with pytest.raises(SystemExit):
        X._argumentos(["--proyecto", "p", "--dataset", "d", "--run-id", "r", "--matcher",
                       "m", "--escenario", "E", "--supresiones", "NULL", "--ocultar", "sin-marca"])


def test_el_cli_pasa_las_ocultas_pedidas_al_exportador(monkeypatch):
    from google.cloud import bigquery

    recibido = {}
    monkeypatch.setenv("BQ_PROJECT", "p")
    monkeypatch.setenv("BQ_DATASET", "d")
    monkeypatch.setattr(bigquery, "Client", lambda **k: object())
    monkeypatch.setattr(X, "exportar", lambda *a, **k: recibido.update(k) or X.Resultado({}))
    assert X.main(["--proyecto", "p", "--dataset", "d", "--run-id", "r", "--matcher", "m",
                   "--escenario", "E", "--supresiones", "NULL", "--sin-firestore",
                   "--rubros", RUBRO, "--ocultar", "farmacias:farmacias-belen",
                   "--seco"]) == 0
    assert ("farmacias", "farmacias-belen") in recibido["ocultas"]
    assert recibido["listados"] == [RUBRO] and recibido["seco"]
    assert recibido["pin"].supresiones_version is None


BASE_CLI = ["--proyecto", "p", "--dataset", "d", "--run-id", "r", "--matcher", "m",
            "--escenario", "E", "--supresiones", "NULL"]


def test_las_ocultas_adicionales_se_declaran_siempre(capsys):
    """Olvidar `--ocultar` metería al paquete marcas que el sitio oculta: sin
    `--ocultar` ni `--sin-ocultas-adicionales`, el CLI no corre."""
    with pytest.raises(SystemExit):
        X._argumentos(BASE_CLI)
    assert "--sin-ocultas-adicionales" in capsys.readouterr().err
    with pytest.raises(SystemExit):   # las dos juntas se contradicen
        X._argumentos([*BASE_CLI, "--ocultar", "a:b", "--sin-ocultas-adicionales"])
    assert X._argumentos([*BASE_CLI, "--sin-ocultas-adicionales"]).ocultar == []
    assert X._argumentos([*BASE_CLI, "--ocultar", "a:b"]).ocultar == [("a", "b")]


def test_una_marca_oculta_no_aparece_en_ningun_archivo(tmp_path):
    _, destino, lector = correr(tmp_path)
    redir = json.loads((destino / "comunes/redirecciones.json").read_text())
    assert redir == {OCULTA: RUBRO}   # lo único que va de ella
    (destino / "comunes/redirecciones.json").unlink()
    texto = _todo_el_texto(destino)
    assert OCULTA not in texto and "oculta.example" not in texto
    # Y no sale de BigQuery: toda consulta por marca la excluye.
    for c in lector.consultas:
        if "@ocultas" in c.sql:
            assert f"{RUBRO}|{OCULTA}" in c.params["ocultas"], c.nombre


def con_rubros(monkeypatch, *cats):
    """La configuración de Alfa y Beta con los rubros que tienen filas: así
    «en varias» por configuración y por filas coinciden."""
    for b in (ALFA, BETA):
        monkeypatch.setitem(JerarquiaSimulada.preguntables, b, cats)


def test_la_redireccion_va_al_rubro_de_mayor_puntaje(tmp_path, monkeypatch):
    otro = "rubro-y"
    con_rubros(monkeypatch, RUBRO, otro)
    filas = filas_simuladas(categorias=(RUBRO, otro))
    filas["ocultas"] = [{"brand_id": OCULTA, "category_id": RUBRO, "puntaje": 45.0},
                        {"brand_id": OCULTA, "category_id": otro, "puntaje": 70.0}]
    _, destino, _ = correr(tmp_path, filas, listados=(RUBRO, otro),
                           ocultas=OCULTAS | {(otro, OCULTA)})
    assert json.loads((destino / "comunes/redirecciones.json").read_text()) == {OCULTA: otro}


def test_el_total_del_rubro_descuenta_las_ocultas(tmp_path):
    _, destino, _ = correr(tmp_path)
    for archivo in E.DIMENSIONES:
        d = json.loads((destino / f"{archivo}.json").read_text())
        assert {f["categoria_marcas"] for f in d["puntajes"]} == {2}, archivo


# ── gremio ─────────────────────────────────────────────────────────────

def test_las_fuentes_se_clasifican_sin_gremio(tmp_path):
    from segunlaia import clasificacion_fuentes as cf

    if getattr(cf, "GREMIOS", None):
        assert cf.clasificar_dominio("sofofa.cl") == cf.GREMIOS   # el interno sí lo tiene
    _, destino, _ = correr(tmp_path)
    detalle, _ = E.leer_csv_canonico(E.DETALLE_CSV, (destino / E.DETALLE_CSV).read_bytes())
    sofofa = [f for f in detalle if f["dominio"] == "sofofa.cl"]
    assert sofofa and all(f["categoria"] != "gremio" for f in sofofa)
    with X.clasificacion_publica():
        esperado = cf.clasificar_dominio("sofofa.cl")
    assert {f["categoria"] for f in sofofa} == {esperado}
    # El bloque deja la tabla como estaba.
    if getattr(cf, "GREMIOS", None):
        assert cf.clasificar_dominio("sofofa.cl") == cf.GREMIOS


def test_la_fuente_oficial_de_la_marca_es_corporativa_propia(tmp_path):
    _, destino, _ = correr(tmp_path)
    f = json.loads((destino / "comunes/fuentes.json").read_text())[ALFA]
    propia = [x for x in f if x["dominio"] == "alfa-ficticia.example"]
    assert propia == [{"plataforma": "chatgpt", "dominio": "alfa-ficticia.example",
                       "categoria": "corp_propia", "oficial_marca": ALFA,
                       "oficial_tipo": "sitio", "oficial_clave": "alfa-ficticia.example",
                       "citas": 1}]


# ── sal fuera del disco ────────────────────────────────────────────────

def test_la_sal_no_se_escribe_ni_se_avisa(tmp_path, monkeypatch, capsys, caplog):
    sal = b"S" * 7 + bytes(range(25))
    monkeypatch.setattr(X.secrets, "token_bytes", lambda n: sal)
    avisos: list[str] = []
    lector = LectorSimulado(filas_simuladas())
    destino = tmp_path / "paq"
    X.exportar(lector, pin=PIN, proyecto="p", dataset="d", listados=[RUBRO],
               moderacion=ModeracionSimulada(OFICIALES), jerarquia=JerarquiaSimulada(),
               carpeta=destino, ocultas=OCULTAS, avisar=avisos.append)
    salidas = capsys.readouterr()
    formas = [sal.hex(), base64.b64encode(sal).decode(), repr(sal), sal.decode("latin-1")]
    bytes_del_paquete = b"".join(p.read_bytes() for p in destino.rglob("*") if p.is_file())
    assert sal not in bytes_del_paquete
    for forma in formas:
        assert forma not in bytes_del_paquete.decode("utf-8")
        for canal in (salidas.out, salidas.err, caplog.text, "\n".join(avisos)):
            assert forma not in canal
    # Pero sí se usó: los identificadores son los de esa sal.
    detalle, _ = E.leer_csv_canonico(E.DETALLE_CSV, (destino / E.DETALLE_CSV).read_bytes())
    assert E.respuesta_ref(sal, "r-alfa-1") in {f["respuesta_ref"] for f in detalle}


# ── guardia de cobertura ───────────────────────────────────────────────

def test_la_guardia_bloquea_sobre_el_umbral_y_no_escribe(tmp_path):
    filas = filas_simuladas(largo=60)   # respuestas cortas: las citas las cubren
    with pytest.raises(X.CoberturaExcedida) as e:
        correr(tmp_path, filas)
    assert e.value.sobre and all(s["cobertura"] > 0.75 for s in e.value.sobre)
    assert not (tmp_path / "paq").exists()


def test_bajo_el_umbral_la_guardia_solo_informa(tmp_path):
    res, _, _ = correr(tmp_path, filas_simuladas(largo=60), umbral=1.0)
    g = res.manifiesto["guardia_cobertura"]
    assert g["umbral_bloqueo"] == 1.0 and g["respuestas_sobre_umbral"] == 0
    assert 0 < g["promedio"] <= g["p95"] <= g["maximo"] <= 1.0
    assert g["respuestas_medidas"] > 0


def test_cobertura_une_los_tramos_y_cuenta_sin_posicion_como_peor_caso():
    assert X.cobertura([(0, 10), (5, 10)], 100) == 0.15
    assert X.cobertura([(0, 10), (None, 10)], 100) == 0.2
    assert X.cobertura([(90, 50)], 100) == 0.1
    assert X.cobertura([(0, 200)], 100) == 1.0


def test_los_tramos_son_las_citas_literales_y_no_la_ficha():
    salida = {"publica": {
        "x": [{"response_id": "a", "texto": "abc", "pos_char": 1, "largo": 3}],
        "y": {"response_id": "b", "primera_oracion": "hola", "pos_char": 0},
        "z": [{"response_id": "c", "cita": "uno dos", "pos_char": 4}],
        "ficha_segun_ias": {"matriz": {"fundacion": {"chatgpt": {
            "valor": "1990", "response_id": "d", "pos_char": 0}}}}}}
    assert sorted(X.tramos_de_citas(salida)) == [("a", 1, 3), ("b", 0, 4), ("c", 4, 7)]


# ── rubros ─────────────────────────────────────────────────────────────

def test_un_rubro_listado_sin_filas_no_va(tmp_path):
    res, _, _ = correr(tmp_path, listados=(RUBRO, "sin-filas"))
    assert [r["category_id"] for r in res.manifiesto["rubros"]] == [RUBRO]


# ── tope y modo seco ───────────────────────────────────────────────────

def test_el_modo_seco_estima_y_no_lee_ni_escribe(tmp_path):
    lector = LectorSimulado(filas_simuladas())
    lector.leer = lambda c: pytest.fail("el modo seco no lee")
    res = X.exportar(lector, pin=PIN, proyecto="p", dataset="d", listados=[RUBRO],
                     moderacion=ModeracionSimulada(), jerarquia=JerarquiaSimulada(),
                     carpeta=tmp_path / "paq", seco=True, ocultas=OCULTAS,
                     avisar=lambda s: None)
    assert set(res.estimado) == {c.nombre for c in lector.consultas}
    assert not (tmp_path / "paq").exists()


def test_sobre_el_tope_no_se_lee_nada(tmp_path):
    lector = LectorSimulado(filas_simuladas())
    lector.leer = lambda c: pytest.fail("sobre el tope no se lee")
    with pytest.raises(X.TopeExcedido):
        X.exportar(lector, pin=PIN, proyecto="p", dataset="d", listados=[RUBRO],
                   moderacion=ModeracionSimulada(), jerarquia=JerarquiaSimulada(),
                   carpeta=tmp_path / "paq", tope_bytes=1000, ocultas=OCULTAS,
                   avisar=lambda s: None)


# ── Firestore opcional y decisiones ────────────────────────────────────

def test_sin_firestore_sale_sin_oficiales_y_el_manifiesto_lo_dice(tmp_path):
    res, destino, _ = correr(tmp_path, moderacion=X.SinFirestore())
    assert json.loads((destino / "comunes/oficiales.json").read_text()) == []
    assert any("sin Firestore" in a for a in res.avisos)
    assert E.validar_paquete(destino)["moderacion"] == {"decisiones": False, "oficiales": False}
    res, _, _ = correr(tmp_path, carpeta="con")
    assert res.manifiesto["moderacion"] == {"decisiones": True, "oficiales": True}


def test_la_guardia_por_omision_solo_informa(tmp_path):
    """Sin umbral, respuestas cubiertas casi enteras no bloquean: se cuentan."""
    lector = LectorSimulado(filas_simuladas(largo=60))
    res = X.exportar(lector, pin=PIN, proyecto="p", dataset="d", listados=[RUBRO],
                     moderacion=ModeracionSimulada(OFICIALES), jerarquia=JerarquiaSimulada(),
                     carpeta=tmp_path / "paq", ocultas=OCULTAS, avisar=lambda s: None)
    g = res.manifiesto["guardia_cobertura"]
    assert g["umbral_bloqueo"] == 1.0 and g["respuestas_sobre_75"] > 0
    assert X._argumentos(["--proyecto", "p", "--dataset", "d", "--run-id", "r", "--matcher",
                          "m", "--escenario", "E", "--supresiones", "NULL",
                          "--sin-ocultas-adicionales"]).umbral_cobertura == 1.0


def test_los_puestos_del_archivo_son_los_publicados(tmp_path):
    """Puesto, empate y percentil entre las marcas con menciones (la oculta no
    cuenta); Beta, sin menciones en Recomendación, va sin puesto."""
    _, destino, _ = correr(tmp_path)
    vis = {f["brand_id"]: f for f in json.loads((destino / "visibilidad.json").read_text())["puntajes"]}
    assert (vis[ALFA]["posicion_categoria"], vis[BETA]["posicion_categoria"]) == (1, 2)
    assert (vis[ALFA]["percentil_en_categoria"], vis[BETA]["percentil_en_categoria"]) == (75.0, 25.0)
    rec = {f["brand_id"]: f for f in json.loads((destino / "recomendacion.json").read_text())["puntajes"]}
    assert rec[BETA]["posicion_categoria"] is None and rec[BETA]["percentil_en_categoria"] is None
    assert rec[ALFA]["posicion_categoria"] == 1 and rec[ALFA]["percentil_en_categoria"] == 50.0


def test_los_grupos_traen_los_oficiales_de_sus_miembros_fuera_del_paquete(tmp_path):
    _, destino, _ = correr(tmp_path)
    g = json.loads((destino / "comunes/grupos.json").read_text())
    assert g["del_grupo"] == {ALFA: [BETA, MADRE], BETA: [ALFA, MADRE]}
    assert g["nombres"][MADRE] == "Madre X" and g["sin_oficiales"] == [BETA]
    of = {o["brand_id"] for o in json.loads((destino / "comunes/oficiales.json").read_text())}
    assert of == {ALFA, MADRE}   # ni la oculta ni una marca ajena
    assert MADRE not in json.loads((destino / "visibilidad.json").read_text())["superficies"]


def test_el_resumen_de_cada_rubro_va_en_el_manifiesto(tmp_path):
    res, _, _ = correr(tmp_path)
    r = res.manifiesto["rubros"][0]
    assert (r["puntaje_medio"], r["puntaje_max"], r["marcas_en_cero"]) == (45.0, 60.0, 0)


def test_una_decision_vigente_oculta_la_fila(tmp_path):
    _, a, _ = correr(tmp_path, carpeta="a")
    cuali = json.loads((a / f"cualitativa/{ALFA}.json").read_text())
    fila = cuali["publica"]["atributos_y_defectos"][0]["fila_id"]
    mod = ModeracionSimulada(OFICIALES, decisiones={
        ALFA: {fila: {"oculto": True, "atribucion_marcada": None}}})
    _, b, _ = correr(tmp_path, carpeta="b", moderacion=mod)
    cuali_b = json.loads((b / f"cualitativa/{ALFA}.json").read_text())
    assert fila not in {x["fila_id"] for x in cuali_b["publica"]["atributos_y_defectos"]}


def test_el_modelo_sale_de_la_superficie_y_no_del_proveedor():
    assert X.modelo_de("chatgpt", "gpt-x") == "gpt-x"
    assert X.modelo_de("perplexity", "perplexity/sonar") == "sonar"
    assert X.modelo_de("google_ai_mode", "serpapi/google_ai_mode") is None
    assert X.modelo_de("copilot", "proveedor/scraper@1") is None
    assert X.modelo_de("gemini", "") is None


def test_el_ejemplo_del_documento_es_un_comando_valido():
    """El ejemplo de `docs/PAQUETE_DE_DATOS.md` declara las ocultas
    adicionales y el CLI lo acepta tal cual."""
    import re
    import shlex

    doc = (Path(__file__).resolve().parents[2] / "docs/PAQUETE_DE_DATOS.md").read_text()
    bloque = re.search(r"```sh\n(python -m segunlaia\.paquete_de_datos\.exportar.*?)```",
                       doc, re.S).group(1)
    partes = shlex.split(bloque.replace("\\\n", " "))[3:]
    args = X._argumentos([re.sub(r"<[^>]+>", "x", p) for p in partes])
    assert args.sin_ocultas_adicionales and "--ocultar <rubro>:<marca>" in doc


def test_toda_marca_del_paquete_tiene_nombre_aunque_no_tenga_grupo(tmp_path, monkeypatch):
    monkeypatch.setitem(GRUPO, ALFA, (MADRE,))
    monkeypatch.delitem(GRUPO, BETA)
    _, destino, _ = correr(tmp_path)
    g = json.loads((destino / "comunes/grupos.json").read_text())
    assert BETA not in g["del_grupo"]
    assert g["nombres"] == {ALFA: NOMBRES[ALFA], BETA: NOMBRES[BETA], MADRE: "Madre X"}


def test_el_universo_cuenta_la_configuracion_completa(tmp_path):
    """Como la portada del sitio: marcas con algún rubro preguntable y rubros
    distintos entre ellas, publicados o no."""
    from segunlaia.api.panel import vistas

    res, _, _ = correr(tmp_path)
    assert res.manifiesto["universo"] == {"marcas": 4, "rubros": 3}
    assert res.manifiesto["universo"] == vistas.universo_de_marcas(
        JerarquiaSimulada.preguntables)


def test_falla_si_en_varias_no_se_deduce_de_las_filas(tmp_path, monkeypatch):
    """Beta tiene dos rubros publicados en la configuración, pero filas en uno
    solo: el sitio la marcaría «en varias» y el paquete no podría."""
    monkeypatch.setitem(JerarquiaSimulada.preguntables, BETA, (RUBRO, "rubro-y"))
    with pytest.raises(X.EnVariasDistinto, match=r"solo por configuración: \['beta-x'\].*`en_varias`"):
        correr(tmp_path, listados=(RUBRO, "rubro-y"))
    assert not (tmp_path / "paq").exists()


def test_en_varias_coincide_cuando_las_filas_lo_explican(tmp_path, monkeypatch):
    otro = "rubro-y"
    monkeypatch.setitem(JerarquiaSimulada.preguntables, BETA, (RUBRO, otro))
    monkeypatch.setitem(JerarquiaSimulada.preguntables, ALFA, (RUBRO, otro))
    correr(tmp_path, filas_simuladas(categorias=(RUBRO, otro)), listados=(RUBRO, otro))


def test_el_resumen_del_rubro_no_cuenta_las_marcas_sin_menciones():
    """El promedio, el máximo y las marcas en cero del manifiesto se calculan
    solo con las marcas nombradas: las que no, llevan el puntaje vacío."""
    from segunlaia.api.panel import sin_menciones as SM
    from segunlaia.api.panel import store as st

    alcance = X.rubros_del_paquete([RUBRO], OCULTAS)
    cs = {c.nombre: c for c in X.consultas(PIN, "p", "d", alcance, X.formulas(PIN))}
    r = cs["resumen_rubros"]
    assert SM.sql_de_marcas_nombradas("p.d.menciones", "p.d.raw_responses") in r.sql
    assert ("WHERE " + st._C11 + " AND category_id IN UNNEST(@visibles)\n"
            "  AND CONCAT(category_id, '|', brand_id) IN (\n"
            "    SELECT CONCAT(category_id, '|', brand_id) FROM (") in r.sql
    assert r.params["reactivos"] == cs["nombradas:visibilidad"].params["reactivos"]
