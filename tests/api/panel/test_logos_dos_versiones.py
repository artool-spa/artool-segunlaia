"""Cada marca con logo tiene dos versiones —para fondo claro y para fondo oscuro— y el panel
pinta la del tema activo.

Qué se exige, por capas:

* **La medida** (`tinta_de_logo`): cuánta tinta se lee sobre el papel del tema oscuro (`noche`) y
  la regla de qué papel le toca al archivo en ese tema (`FondosDeLogo.en_oscuro`).
* **El catálogo** (`CatalogoLogos.para()['oscuro']`): orden objeto del bucket `{id}.oscuro.png` →
  archivo del repositorio `{id}.oscuro.png` → el mismo archivo del tema claro; `fondo` = `tema` o
  `claro`; `None` si no hay imagen.
* **Los datos reales**: cada marca con imagen resuelve una versión oscura, y ninguna se pinta sobre
  el papel del tema oscuro con menos de 30 % de tinta legible.
* **El front EJECUTADO** (Node): elige la versión por tema y la cambia al cambiar el tema sin
  recargar. Sin `node` se salta; `PANEL_LOGOS_TEMA=exigir` lo vuelve fallo.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from segunlaia.api.panel import tinta_de_logo as T
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.tinta_de_logo import CLARO, TEMA, FondosDeLogo, Medida
from tests.api.panel.test_logos_bucket import BLANCO, BUCKET, NEGRO, _bucket, png

RAIZ = Path(__file__).resolve().parents[3]
LOGOS = RAIZ / "assets" / "logos"
YAML_REAL = RAIZ / "data" / "brand_logos.yaml"
ARNES = Path(__file__).parent / "logos_tema_arnes.mjs"
EXIGIR = os.environ.get("PANEL_LOGOS_TEMA") == "exigir"

# Un PNG que se lee sobre el papel claro y NO sobre el del tema oscuro, y su contrario.
YAML = ("logos:\n"
        "  - {brand_id: con-dos, archivo: con-dos.png, confianza: alta}\n"
        "  - {brand_id: solo-claro, archivo: solo-claro.png, confianza: alta}\n"
        "  - {brand_id: solo-blanco, archivo: solo-blanco.png, confianza: alta}\n"
        "  - {brand_id: sin-imagen, archivo: null, confianza: ninguna}\n")


def _repo(tmp_path: Path, archivos: dict[str, bytes]) -> CatalogoLogos:
    for n, d in archivos.items():
        (tmp_path / n).write_bytes(d)
    y = tmp_path / "logos.yaml"
    y.write_text(YAML, encoding="utf-8")
    c = CatalogoLogos.desde_yaml(y, raiz_archivos=tmp_path)
    c._fondos = FondosDeLogo(T.medir_directorio(tmp_path))   # medidas de ESTOS archivos, no la tabla real
    return c


# ── 1 · La medida ──────────────────────────────────────────────────────────


def test_el_blanco_se_lee_sobre_el_papel_del_tema_oscuro_y_el_negro_no():
    from segunlaia.api.panel.tinta_de_logo import medir_bytes

    blanco, negro = medir_bytes(BLANCO), medir_bytes(NEGRO)
    assert blanco.noche == 1.0 and blanco.claro == 0.0
    assert negro.noche == 0.0 and negro.claro == 1.0


def test_el_papel_del_tema_oscuro_es_el_del_css():
    css = (RAIZ / "segunlaia/api/panel/static/styles.css").read_text(encoding="utf-8")
    bloque = css[css.index(':root[data-tema="oscuro"]'):]
    papel2 = bloque[bloque.index("--papel-2:") + len("--papel-2:"):].split(";")[0].strip()
    assert papel2 == "#%02x%02x%02x" % T.FONDO_NOCHE


def test_la_tabla_trae_la_columna_noche_de_cada_activo():
    crudo = json.loads(T.TABLA.read_text(encoding="utf-8"))
    assert crudo["fondo_noche"] == "#0d1218" and crudo["tinta_minima_noche"] == T.TINTA_MINIMA_NOCHE
    assert all("noche" in m for m in crudo["activos"].values())


def test_la_tabla_coincide_con_volver_a_medir_los_archivos_con_version_oscura():
    # Se vuelve a medir de verdad: una tabla vieja daría verde contra una mentira.
    crudo = json.loads(T.TABLA.read_text(encoding="utf-8"))["activos"]
    muestra = sorted(LOGOS.glob("*.oscuro.png"))[::40] + [LOGOS / "falabella.png"]
    assert len(muestra) >= 4
    for p in muestra:
        m = T.medir(p)
        assert crudo[p.name]["noche"] == pytest.approx(m.noche, abs=1e-4), p.name
        assert crudo[p.name]["claro"] == pytest.approx(m.claro, abs=1e-4), p.name


@pytest.mark.parametrize("noche, esperado", [
    (T.TINTA_MINIMA_NOCHE, TEMA),            # justo en el umbral: se pinta sobre el papel del tema
    (T.TINTA_MINIMA_NOCHE - 0.0001, CLARO),  # justo por debajo: conserva el papel claro
    (1.0, TEMA), (0.0, CLARO),
])
def test_la_regla_del_papel_en_el_tema_oscuro(noche, esperado):
    f = FondosDeLogo({"a.png": Medida(100, 1.0, 1.0, 0.0, noche)})
    assert f.en_oscuro("a.png") == esperado


def test_lo_que_no_se_puede_medir_conserva_el_papel_claro():
    f = FondosDeLogo({"vacio.png": Medida(0, 0.0, 0.0, 0.0, 1.0)})
    assert f.en_oscuro("vacio.png") == CLARO     # sin tinta no hay nada que leer
    assert f.en_oscuro("no-esta.png") == CLARO   # sin medida: el papel que siempre se ve
    assert f.en_oscuro(None) == CLARO


# ── 2 · El catálogo ────────────────────────────────────────────────────────


def test_con_archivo_oscuro_en_el_repo_se_pinta_ese(tmp_path):
    c = _repo(tmp_path, {"con-dos.png": NEGRO, "con-dos.oscuro.png": BLANCO})
    d = c.para("con-dos", "Con dos")
    assert d["archivo"] == "con-dos.png"                      # el del tema claro no cambia
    assert d["oscuro"] == {"archivo": "con-dos.oscuro.png", "url": None, "fondo": TEMA}


def test_sin_archivo_oscuro_el_logo_que_no_se_lee_conserva_su_papel_claro(tmp_path):
    c = _repo(tmp_path, {"solo-claro.png": NEGRO})
    assert c.para("solo-claro", "Solo claro")["oscuro"] == {
        "archivo": "solo-claro.png", "url": None, "fondo": CLARO}


def test_sin_archivo_oscuro_el_logo_que_ya_se_lee_se_pinta_sobre_el_papel_del_tema(tmp_path):
    c = _repo(tmp_path, {"solo-blanco.png": BLANCO})
    assert c.para("solo-blanco", "Solo blanco")["oscuro"] == {
        "archivo": "solo-blanco.png", "url": None, "fondo": TEMA}


def test_una_marca_sin_imagen_no_tiene_version_oscura(tmp_path):
    c = _repo(tmp_path, {})
    assert c.para("sin-imagen", "Sin imagen")["oscuro"] is None


def _con_bucket(tmp_path, repo: dict[str, bytes], objetos):
    for n, d in repo.items():
        (tmp_path / n).write_bytes(d)
    y = tmp_path / "logos.yaml"
    y.write_text(YAML, encoding="utf-8")
    cli, b = _bucket(objetos)
    return CatalogoLogos.desde_yaml(y, raiz_archivos=tmp_path, bucket=b)


def test_el_objeto_oscuro_del_bucket_gana_sobre_el_archivo_del_repo(tmp_path):
    c = _con_bucket(tmp_path, {"con-dos.png": NEGRO, "con-dos.oscuro.png": NEGRO},
                    {"con-dos.png": (NEGRO, 5), "con-dos.oscuro.png": (BLANCO, 8)})
    d = c.para("con-dos", "Con dos")
    assert d["url"] == "/static/logos/con-dos.png?v=5"
    assert d["oscuro"] == {"archivo": "con-dos.oscuro.png",
                           "url": "/static/logos/con-dos.oscuro.png?v=8", "fondo": TEMA}
    assert BUCKET not in d["oscuro"]["url"] and "storage.googleapis" not in d["oscuro"]["url"]


def test_el_objeto_oscuro_se_mide_de_sus_bytes(tmp_path):
    # Un objeto «oscuro» que en realidad no se lee sobre el papel del tema: conserva el papel claro.
    c = _con_bucket(tmp_path, {}, {"con-dos.png": (NEGRO, 5), "con-dos.oscuro.png": (NEGRO, 8)})
    assert c.para("con-dos", "Con dos")["oscuro"]["fondo"] == CLARO


def test_con_solo_el_objeto_claro_del_bucket_la_version_oscura_es_ese_mismo_objeto(tmp_path):
    c = _con_bucket(tmp_path, {}, {"con-dos.png": (BLANCO, 5)})
    assert c.para("con-dos", "Con dos")["oscuro"] == {
        "archivo": "con-dos.png", "url": "/static/logos/con-dos.png?v=5", "fondo": TEMA}


def test_el_objeto_oscuro_se_sirve_por_la_ruta_de_logos(tmp_path):
    cli, b = _bucket({"con-dos.png": (NEGRO, 5), "con-dos.oscuro.png": (BLANCO, 8)})
    c = CatalogoLogos({}, bucket=b)
    # La ruta `/static/logos/{nombre}` usa `del_bucket`: el nombre con `.oscuro.` pasa la validación.
    assert c.del_bucket("con-dos.oscuro.png") == (BLANCO, "8")
    from segunlaia.api.panel.logos_bucket import NOMBRE_VALIDO
    assert NOMBRE_VALIDO.match("con-dos.oscuro.png") and not NOMBRE_VALIDO.match("../x.oscuro.png")


# ── 3 · Los datos reales ───────────────────────────────────────────────────


@pytest.fixture(scope="module")
def real():
    cat = CatalogoLogos.desde_yaml(YAML_REAL, raiz_archivos=LOGOS)
    tabla = json.loads(T.TABLA.read_text(encoding="utf-8"))["activos"]
    import yaml
    filas = yaml.safe_load(YAML_REAL.read_text(encoding="utf-8"))["logos"]
    marcas = [f["brand_id"] for f in filas if f.get("archivo") and f.get("confianza") != "ninguna"
              and (LOGOS / Path(f["archivo"]).name).is_file()]
    return cat, tabla, marcas


def test_toda_marca_con_imagen_resuelve_una_version_oscura_declarada(real):
    cat, tabla, marcas = real
    assert len(marcas) > 300
    for b in marcas:
        o = cat.para(b, b)["oscuro"]
        assert o is not None and o["fondo"] in (TEMA, CLARO), b
        assert (LOGOS / o["archivo"]).is_file() and o["archivo"] in tabla, b


def test_ninguna_marca_se_pinta_en_el_tema_oscuro_con_menos_de_30_por_ciento_de_tinta_legible(real):
    # El predicado del encargo: sobre el papel en que SE PINTA (el del tema o el claro fijo).
    cat, tabla, marcas = real
    mal = []
    for b in marcas:
        o = cat.para(b, b)["oscuro"]
        m = tabla[o["archivo"]]
        legible = m["noche"] if o["fondo"] == TEMA else m["claro"]
        if legible < 0.30:
            mal.append((b, o["fondo"], legible))
    assert mal == []


def test_cada_archivo_oscuro_tiene_su_archivo_claro_y_una_fila_en_la_tabla(real):
    cat, tabla, _ = real
    for p in LOGOS.glob("*.oscuro.png"):
        assert (LOGOS / p.name.replace(".oscuro.png", ".png")).is_file(), f"{p.name} sin su versión clara"
        assert p.name in tabla


def test_una_version_oscura_que_no_se_lee_sobre_el_papel_del_tema_conserva_el_papel_claro(real):
    # No rompe nada, pero tiene que quedar declarado: la regla se aplica a los archivos `.oscuro.png` igual que a los demás.
    cat, tabla, marcas = real
    flojos = [n for n, m in tabla.items() if n.endswith(".oscuro.png") and m["noche"] < T.TINTA_MINIMA_NOCHE]
    for n in flojos:
        b = n.removesuffix(".oscuro.png")
        if b in marcas:
            assert cat.para(b, b)["oscuro"]["fondo"] == CLARO, n


# ── 4 · El front ejecutado ─────────────────────────────────────────────────


@pytest.fixture(scope="module")
def pantalla():
    if shutil.which("node") is None:
        msg = "no hay `node`: no se pudo mirar el front"
        if EXIGIR:
            pytest.fail(msg)
        pytest.skip(msg)
    r = subprocess.run(["node", str(ARNES)], cwd=RAIZ, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_en_el_tema_claro_se_pinta_la_version_clara(pantalla):
    c = pantalla["claro"]
    assert c["claroConOscura"] == {"clase": "logo", "src": "/static/logos/x.png"}
    assert c["delBucket"]["src"] == "/static/logos/k.png?v=7"
    assert c["blancaSinClara"]["clase"] == "logo en-oscuro"          # variante blanca sin versión clara


def test_en_el_tema_oscuro_se_pinta_la_version_oscura(pantalla):
    o = pantalla["oscuro"]
    assert o["claroConOscura"] == {"clase": "logo", "src": "/static/logos/x.oscuro.png"}
    assert o["delBucket"]["src"] == "/static/logos/k.oscuro.png?v=9"   # con la generación del objeto
    assert o["blancaSinClara"] == {"clase": "logo", "src": "/static/logos/b.png"}


def test_sin_version_oscura_el_logo_conserva_su_papel_claro_en_el_tema_oscuro(pantalla):
    assert pantalla["oscuro"]["sinVersionOscura"]["clase"] == "logo en-claro"
    # Un servidor que aún no manda `oscuro` no deja el logo sobre el casi negro del tema.
    assert pantalla["oscuro"]["servidorViejo"]["clase"] == "logo en-claro"
    assert pantalla["claro"]["servidorViejo"]["clase"] == "logo"


def test_cambiar_el_tema_repinta_sin_recargar_y_vuelve(pantalla):
    r = pantalla["repintado"]
    assert [x["src"] for x in r["antes"]] == ["/static/logos/x.png", "/static/logos/s.png", "/static/logos/k.png?v=7"]
    assert [x["src"] for x in r["oscuro"]] == [
        "/static/logos/x.oscuro.png", "/static/logos/s.png", "/static/logos/k.oscuro.png?v=9"]
    assert [x["clase"] for x in r["oscuro"]] == ["logo", "logo en-claro", "logo"]
    assert r["vuelta"] == r["antes"]


def test_un_logo_del_dorso_sin_pedir_solo_cambia_su_direccion_anotada(pantalla):
    d = pantalla["diferido"]
    assert d["antes"].get("src") is None and d["antes"]["dataSrc"] == "/static/logos/x.png"
    assert d["despues"].get("src") is None and d["despues"]["dataSrc"] == "/static/logos/x.oscuro.png"


def test_el_evento_de_cambio_de_tema_repinta_los_logos(pantalla):
    ev = pantalla["evento"]
    assert ev["oyentes"] >= 2                      # el selector de tema y el repintado de logos
    assert ev["previo"] == ["/static/logos/x.png", "logo"]
    assert ev["despues"] == ["/static/logos/x.oscuro.png", "logo en-claro"]


# ── 5 · La hoja de estilos ─────────────────────────────────────────────────


def _bloque(css: str, selector: str) -> str:
    i = css.index(selector + " {")
    return css[i:css.index("}", i)]


def test_el_papel_claro_fijo_es_el_del_tema_claro_y_gana_en_el_tema_oscuro():
    css = (RAIZ / "segunlaia/api/panel/static/styles.css").read_text(encoding="utf-8")
    assert f"--papel-logo-claro: #{''.join('%02x' % c for c in T.FONDO_CLARO)};" in css
    assert "background: var(--papel-logo-claro)" in _bloque(css, ".logo.en-claro")
    # Un logo sin confirmar sobre papel claro fijo: gana a `.caja-logo.provisorio .logo`, que pinta el casi negro.
    assert "background: var(--papel-logo-claro)" in _bloque(css, ".caja-logo.provisorio .logo.en-claro")
    assert "opacity: 1" in _bloque(css, ".caja-logo.provisorio .logo.en-claro")


def test_una_version_oscura_se_mide_sobre_el_papel_del_tema_y_no_sobre_el_tile_oscuro():
    from segunlaia.api.panel.tinta_de_logo import medir_bytes

    gris = medir_bytes(png((68, 68, 68, 255)))      # se lee sobre #0d1218 y no sobre #22262c
    assert gris.noche == 1.0 and gris.oscuro == 0.0


def test_un_objeto_que_no_se_puede_medir_conserva_el_papel_claro_en_el_tema_oscuro():
    _, b = _bucket({"roto.png": (b"esto no es un PNG", 3)})
    obj = b.objeto("roto.png")
    assert b.en_oscuro(obj) == CLARO and b.fondo(obj) == CLARO


def test_regenerar_la_tabla_escribe_la_columna_noche(tmp_path):
    (tmp_path / "b.png").write_bytes(BLANCO)
    (tmp_path / "n.png").write_bytes(NEGRO)
    destino = tmp_path / "tabla.json"
    assert T.escribir_tabla(tmp_path, destino) == 2
    filas = json.loads(destino.read_text(encoding="utf-8"))["activos"]
    assert filas["b.png"]["noche"] == 1.0 and filas["n.png"]["noche"] == 0.0
    f = FondosDeLogo.desde_json(destino)
    assert f.en_oscuro("b.png") == TEMA and f.en_oscuro("n.png") == CLARO
