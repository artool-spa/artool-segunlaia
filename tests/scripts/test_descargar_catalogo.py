"""Tests de `scripts/logos/descargar_catalogo.py`, sin red.

Las descargas van contra un servidor HTTP local levantado en el test. Lo que
convierte imágenes necesita Pillow (y `rsvg-convert` para SVG), que el
entorno del proyecto no instala: esos tests se saltan sin ellos y corren en
el entorno de `scripts/logos/requirements.txt`. El resto —qué se descarga,
qué no, los rechazos, el reporte y la búsqueda en el HTML— corre siempre.
"""
from __future__ import annotations

import functools
import http.server
import importlib.util
import json
import shutil
import struct
import sys
import threading
import zlib
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "descargar_catalogo", RAIZ / "scripts" / "logos" / "descargar_catalogo.py")
D = importlib.util.module_from_spec(_spec)
sys.modules["descargar_catalogo"] = D  # las dataclasses lo buscan ahí
_spec.loader.exec_module(D)

try:
    import PIL  # noqa: F401
    HAY_PIL = True
except ImportError:
    HAY_PIL = False
con_pil = pytest.mark.skipif(not HAY_PIL, reason="requiere Pillow (scripts/logos/requirements.txt)")
con_rsvg = pytest.mark.skipif(not (HAY_PIL and shutil.which("rsvg-convert")),
                              reason="requiere Pillow y rsvg-convert")


def _png(ancho: int, alto: int, color=(10, 20, 200, 255)) -> bytes:
    def trozo(tag: bytes, cuerpo: bytes) -> bytes:
        return (struct.pack(">I", len(cuerpo)) + tag + cuerpo
                + struct.pack(">I", zlib.crc32(tag + cuerpo) & 0xFFFFFFFF))
    fila = b"\x00" + bytes(color) * ancho
    return (b"\x89PNG\r\n\x1a\n"
            + trozo(b"IHDR", struct.pack(">IIBBBBB", ancho, alto, 8, 6, 0, 0, 0))
            + trozo(b"IDAT", zlib.compress(fila * alto)) + trozo(b"IEND", b""))


SVG_UTF16_MENTIROSO = (
    b'<?xml version="1.0" encoding="utf-16"?>\n'
    b'<svg xmlns="http://www.w3.org/2000/svg" width="200" height="100">'
    b'<rect x="10" y="10" width="180" height="80" fill="#c00"/></svg>')


@pytest.fixture
def servidor(tmp_path):
    """Un servidor HTTP local que sirve `tmp_path/web`. Devuelve (carpeta, base)."""
    web = tmp_path / "web"
    web.mkdir()

    class Silencioso(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    httpd = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), functools.partial(Silencioso, directory=str(web)))
    hilo = threading.Thread(target=httpd.serve_forever, daemon=True)
    hilo.start()
    try:
        yield web, f"http://127.0.0.1:{httpd.server_address[1]}"
    finally:
        httpd.shutdown()
        httpd.server_close()


def _sin_red(url, *a, **k):
    raise AssertionError(f"no debía pedir {url}")


def _op(tmp_path, **kw) -> D.Opciones:
    destino = tmp_path / "assets" / "logos"
    destino.mkdir(parents=True, exist_ok=True)
    return D.Opciones(destino=destino, **kw)


def _fila(bid="marca", fuente="sin url", **kw) -> dict:
    return {"brand_id": bid, "archivo": f"assets/logos/{bid}.png", "fuente": fuente,
            "confianza": "alta", **kw}


# ── La fuente: solo HTTP(S), nunca un bucket interno ─────────────────────


def test_url_publica_toma_la_primera_http_y_nunca_un_bucket():
    assert D.url_publica("logo en x.cl: https://x.cl/logo.svg; versión oscura") == "https://x.cl/logo.svg"
    assert D.url_publica("logo ya cargado en el bucket (gs://recursos/logos/x.png)") is None
    assert D.url_publica(None) is None


def test_una_fuente_gs_no_se_intenta_y_queda_pendiente(tmp_path):
    op = _op(tmp_path, bajar=_sin_red)
    e = D.procesar_marca("marca", _fila(fuente="copiado del bucket (gs://b/logos/marca.png)"), op)
    assert e["estado"] == "pendiente"
    assert "URL pública" in e["motivo"]
    assert not (op.destino / "marca.png").exists()


def test_descargar_rechaza_un_esquema_que_no_es_http():
    with pytest.raises(ValueError, match="gs"):
        D.descargar("gs://recursos/logos/x.png")


def test_la_fila_pendiente_lo_dice_sin_descargar(tmp_path):
    op = _op(tmp_path, bajar=_sin_red)
    e = D.procesar_marca("marca", _fila(fuente="https://x.cl/l.png",
                                        pendiente="sin fuente pública verificada"), op)
    assert (e["estado"], e["motivo"]) == ("pendiente", "sin fuente pública verificada")


def test_sin_logo_en_el_catalogo_es_un_monograma_no_un_pendiente(tmp_path):
    op = _op(tmp_path, bajar=_sin_red)
    fila = {"brand_id": "m", "archivo": None, "fuente": "nada", "confianza": "ninguna",
            "nota": "marca madre sin logo"}
    assert D.procesar_marca("m", fila, op)["estado"] == "sin_logo"
    assert D.procesar_marca("otra", None, op)["estado"] == "pendiente"


def test_el_archivo_existente_se_conserva(tmp_path):
    op = _op(tmp_path, bajar=_sin_red)
    datos = _png(40, 20)
    (op.destino / "marca.png").write_bytes(datos)
    e = D.procesar_marca("marca", _fila(fuente="https://x.cl/otro.png"), op)
    assert e["estado"] == "existente"
    assert (op.destino / "marca.png").read_bytes() == datos


# ── Rechazos persistentes ────────────────────────────────────────────────


def test_una_url_rechazada_no_se_vuelve_a_descargar(tmp_path):
    op = _op(tmp_path, bajar=_sin_red,
             rechazos={"marca": {"https://x.cl/sello.png": "sello de acreditación"}})
    e = D.procesar_marca("marca", _fila(fuente="logo: https://x.cl/sello.png"), op)
    assert e["estado"] == "pendiente"
    assert "sello de acreditación" in e["motivo"]


def test_el_archivo_de_rechazos_se_lee_por_marca(tmp_path):
    ruta = tmp_path / "r.json"
    ruta.write_text(json.dumps({"marcas": {"m": [{"url": "https://a/b.png", "motivo": "foto"}]}}))
    assert D.cargar_rechazos(ruta) == {"m": {"https://a/b.png": "foto"}}
    assert D.cargar_rechazos(tmp_path / "no-existe.json") == {}


def test_el_archivo_versionado_de_rechazos_es_valido():
    crudo = json.loads(D.RECHAZOS.read_text(encoding="utf-8"))
    for bid, lista in crudo["marcas"].items():
        for r in lista:
            assert r["url"].startswith("http") and r["motivo"].strip(), bid


# ── El SVG que declara UTF-16 y viene en UTF-8 ───────────────────────────


def test_se_corrige_solo_la_declaracion_del_svg():
    corregido = D.corregir_declaracion_svg(SVG_UTF16_MENTIROSO)
    assert corregido.startswith(b'<?xml version="1.0" encoding="utf-8"?>')
    assert corregido.replace(b"utf-8", b"utf-16", 1) == SVG_UTF16_MENTIROSO


def test_un_svg_utf16_de_verdad_no_se_toca():
    verdadero = '<?xml version="1.0" encoding="utf-16"?><svg/>'.encode("utf-16")
    assert verdadero[:2] in (b"\xff\xfe", b"\xfe\xff")
    assert D.corregir_declaracion_svg(verdadero) == verdadero
    latin = b'<?xml version="1.0" encoding="utf-16"?><svg>\xe9\xff</svg>'
    assert D.corregir_declaracion_svg(latin) == latin


def test_un_svg_bien_declarado_no_cambia():
    bien = SVG_UTF16_MENTIROSO.replace(b"utf-16", b"utf-8")
    assert D.corregir_declaracion_svg(bien) == bien


# ── Descarga y normalización (servidor local) ────────────────────────────


@con_pil
def test_descarga_y_normaliza_la_fuente_del_catalogo(tmp_path, servidor):
    web, base = servidor
    (web / "logo.png").write_bytes(_png(300, 100))
    op = _op(tmp_path)
    e = D.procesar_marca("marca", _fila(fuente=f"logo en marca.cl: {base}/logo.png"), op)
    assert e["estado"] == "descargado", e
    datos = (op.destino / "marca.png").read_bytes()
    assert datos[:8] == D.FIRMA_PNG
    assert struct.unpack(">II", datos[16:24]) == (512, 256)
    assert e["url"] == f"{base}/logo.png"


@con_pil
def test_una_descarga_que_falla_queda_pendiente_con_el_error(tmp_path, servidor):
    _, base = servidor
    op = _op(tmp_path)
    e = D.procesar_marca("marca", _fila(fuente=f"{base}/no-existe.png"), op)
    assert e["estado"] == "pendiente"
    assert "HTTP 404" in e["motivo"]
    assert not (op.destino / "marca.png").exists()


@con_pil
def test_una_pagina_html_no_se_guarda_como_logo(tmp_path, servidor):
    web, base = servidor
    (web / "logo.png").write_bytes(b"<html><body>bloqueado</body></html>")
    op = _op(tmp_path)
    e = D.procesar_marca("marca", _fila(fuente=f"{base}/logo.png"), op)
    assert e["estado"] == "pendiente"
    assert not (op.destino / "marca.png").exists()


@con_rsvg
def test_el_svg_utf16_mentiroso_se_convierte(tmp_path, servidor):
    web, base = servidor
    (web / "logo.svg").write_bytes(SVG_UTF16_MENTIROSO)
    op = _op(tmp_path)
    e = D.procesar_marca("marca", _fila(fuente=f"{base}/logo.svg"), op)
    assert e["estado"] == "descargado", e


@con_pil
def test_el_existente_demasiado_grande_se_normaliza(tmp_path):
    op = _op(tmp_path, bajar=_sin_red)
    (op.destino / "marca.png").write_bytes(_png(1300, 1200))
    e = D.procesar_marca("marca", _fila(), op)
    assert e["estado"] == "normalizado"
    datos = (op.destino / "marca.png").read_bytes()
    assert D.pixeles_png(datos) == 512 * 256


def test_el_existente_dentro_del_tope_no_se_toca(tmp_path):
    op = _op(tmp_path, bajar=_sin_red)
    datos = _png(1000, 1000)
    (op.destino / "marca.png").write_bytes(datos)
    assert D.procesar_marca("marca", _fila(), op)["estado"] == "existente"
    assert (op.destino / "marca.png").read_bytes() == datos


# ── Candidatos en el sitio de la marca ───────────────────────────────────


HTML = b"""<html><head>
<link rel="icon" href="/favicon-32.png" sizes="32x32">
<link rel="apple-touch-icon" href="/apple.png" sizes="180x180">
<script type="application/ld+json">{"@graph":[{"@type":"Organization","logo":{"url":"/jsonld.png"}}]}</script>
</head><body>
<header><a href="/"><img class="site-logo" src="/encabezado.svg"></a></header>
<img alt="foto del local" src="/foto.jpg">
<footer><img src="/img/logo-blanco.png"></footer>
</body></html>"""


def test_los_candidatos_salen_del_mas_declarativo_al_icono():
    c = D.candidatos_de_html(HTML, "https://marca.cl/")
    urls = [x.url for x in c]
    assert urls == ["https://marca.cl/jsonld.png", "https://marca.cl/encabezado.svg",
                    "https://marca.cl/img/logo-blanco.png", "https://marca.cl/apple.png",
                    "https://marca.cl/favicon-32.png"]
    assert "https://marca.cl/foto.jpg" not in urls


def test_el_svg_en_linea_con_logo_es_candidato():
    html = b'<header><a class="logo"><svg viewBox="0 0 10 10"><rect/></svg></a></header>'
    c = D.candidatos_de_html(html, "https://marca.cl/")
    assert len(c) == 1 and c[0].svg_en_linea.startswith(b"<svg")


def test_los_sitios_de_la_fila_no_incluyen_cdn_ni_wikimedia():
    fila = {"fuente": "elemento <img> identificado como logo en www.marca.cl: "
                      "https://d1.cloudfront.net/x/logo.svg y commons.wikimedia.org"}
    assert D.sitios_de_la_fila(fila) == ["marca.cl"]


@con_pil
def test_buscar_faltantes_deja_candidatos_fuera_de_assets(tmp_path, servidor):
    web, base = servidor
    (web / "index.html").write_bytes(HTML)
    (web / "jsonld.png").write_bytes(_png(300, 120))
    (web / "img").mkdir()
    (web / "img" / "logo-blanco.png").write_bytes(_png(300, 120, (255, 255, 255, 255)))

    def local(url, *a, **k):
        return D.descargar(url.replace("https://marca.cl", base), *a, **k)

    op = _op(tmp_path, bajar=local, buscar_faltantes=True, candidatos=tmp_path / "candidatos",
             semillas={"marca": ["marca.cl"]},
             rechazos={"marca": {f"{base}/img/logo-blanco.png": "versión para fondo oscuro"}})
    e = D.procesar_marca("marca", _fila(fuente="copiado del bucket (gs://b/x.png)"), op)
    assert e["estado"] == "pendiente"
    assert e["revision_visual"] == "requerida"
    urls = [c["url"] for c in e["candidatos"]]
    assert urls[0] == f"{base}/jsonld.png"
    assert not any("logo-blanco" in u for u in urls)
    assert all(c["revision_visual"] == "requerida" for c in e["candidatos"])
    assert all(Path(c["archivo"]).parent == tmp_path / "candidatos" for c in e["candidatos"])
    assert not (op.destino / "marca.png").exists()


def test_sin_buscar_faltantes_no_hay_busqueda(tmp_path):
    op = _op(tmp_path, bajar=_sin_red, semillas={"marca": ["marca.cl"]})
    e = D.procesar_marca("marca", _fila(fuente="gs://b/x.png"), op)
    assert "candidatos" not in e


# ── El paquete, el reporte y la línea de comandos ────────────────────────


def _paquete(carpeta: Path, ids=("alfa", "beta")) -> Path:
    carpeta.mkdir(parents=True)
    (carpeta / "visibilidad.json").write_text(json.dumps(
        {"puntajes": [{"brand_id": b} for b in ids] + [{"brand_id": ids[0]}]}))
    return carpeta


def test_las_marcas_del_paquete_son_unicas(tmp_path):
    assert D.marcas_del_paquete(_paquete(tmp_path / "p")) == ["alfa", "beta"]
    with pytest.raises(FileNotFoundError):
        D.marcas_del_paquete(tmp_path)


def test_una_repeticion_conserva_la_procedencia_de_la_descarga_anterior():
    anterior = {"generado": "2026-12-15T10:00:00+00:00", "marcas": [
        {"brand_id": "alfa", "estado": "descargado", "procedencia": "logo en alfa.cl: https://alfa.cl/l.png",
         "descargado_el": "2026-12-15T10:00:00+00:00", "revision_visual": "hecha"}]}
    nuevas = [{"brand_id": "alfa", "estado": "existente"}, {"brand_id": "beta", "estado": "existente"}]
    D.combinar_con_anterior(nuevas, anterior)
    assert nuevas[0]["procedencia"] == "logo en alfa.cl: https://alfa.cl/l.png"
    assert nuevas[0]["descargado_el"] == "2026-12-15T10:00:00+00:00"
    assert "procedencia" not in nuevas[1]


def test_correr_resume_por_estado(tmp_path):
    op = _op(tmp_path, bajar=_sin_red)
    (op.destino / "alfa.png").write_bytes(_png(20, 20))
    catalogo = {"alfa": _fila("alfa"), "beta": _fila("beta", fuente="gs://b/beta.png")}
    r = D.correr(_paquete(tmp_path / "p"), op, hilos=2, catalogo=catalogo)
    assert r["marcas_del_paquete"] == 2
    assert r["resumen"] == {"existente": 1, "pendiente": 1}


@pytest.mark.parametrize("hilos", ["0", "13"])
def test_los_hilos_tienen_tope(hilos, tmp_path):
    with pytest.raises(SystemExit) as e:
        D.main(["--paquete", str(tmp_path), "--hilos", hilos])
    assert e.value.code == 2


def test_sin_paquete_valido_sale_con_error(tmp_path, capsys):
    assert D.main(["--paquete", str(tmp_path), "--reporte", str(tmp_path / "r.json")]) == 2
    assert "visibilidad.json" in capsys.readouterr().err


def test_la_portada_se_prueba_con_y_sin_www():
    pedidas: list[str] = []

    def bajar(url, *a, **k):
        pedidas.append(url)
        if "www." not in url:
            raise D.urllib.error.URLError("nodename nor servname provided")
        return b"<html></html>", url

    errores: list[str] = []
    assert D._portada("marca.cl", D.Opciones(bajar=bajar), errores) == (
        b"<html></html>", "https://www.marca.cl/")
    assert pedidas == ["https://marca.cl/", "https://www.marca.cl/"]
    assert errores == ["marca.cl: sin conexión: nodename nor servname provided"]


def test_la_imagen_del_encabezado_va_antes_que_otra_anterior_en_la_pagina():
    """Un logo suelto que aparece antes en el HTML (un precargador, un menú
    móvil) no le gana al del encabezado."""
    html = (b'<div class="preloader"><img src="/logo-precarga.gif"></div>'
            b'<header><img class="logo" src="/logo.svg"></header>')
    assert [c.url for c in D.candidatos_de_html(html, "https://m.cl/")] == [
        "https://m.cl/logo.svg", "https://m.cl/logo-precarga.gif"]


def test_un_svg_en_linea_sin_pista_de_logo_no_es_candidato():
    html = b'<nav><button class="menu"><svg viewBox="0 0 4 4"><path d="M0 0"/></svg></button></nav>'
    assert D.candidatos_de_html(html, "https://marca.cl/") == []


def test_en_el_catalogo_todo_pendiente_dice_por_que_y_tiene_archivo():
    """`pendiente` es lo que el reporte muestra como motivo: no puede venir
    vacío, y solo tiene sentido en una fila que declara un archivo."""
    malas = [bid for bid, f in D.cargar_catalogo().items()
             if "pendiente" in f and not (isinstance(f["pendiente"], str)
                                          and f["pendiente"].strip() and f.get("archivo"))]
    assert not malas, malas


@pytest.fixture
def servidor_que_limita(tmp_path):
    """Responde 429 a las dos primeras solicitudes y después sirve un PNG."""
    pedidas = []

    class Limita(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            pedidas.append(self.path)
            if len(pedidas) <= 2:
                self.send_response(429)
                self.end_headers()
                return
            cuerpo = _png(10, 10)
            self.send_response(200)
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Limita)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}", pedidas
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_un_429_se_reintenta_despues_de_esperar(servidor_que_limita, monkeypatch):
    base, pedidas = servidor_que_limita
    esperas: list[float] = []
    monkeypatch.setattr(D, "_dormir", esperas.append)
    datos, _ = D.descargar(f"{base}/logo.png")
    assert datos[:8] == D.FIRMA_PNG
    assert len(pedidas) == 3 and esperas == list(D.ESPERAS_429[:2])


def test_un_429_persistente_termina_en_error(servidor_que_limita, monkeypatch):
    base, pedidas = servidor_que_limita
    monkeypatch.setattr(D, "ESPERAS_429", (1,))
    monkeypatch.setattr(D, "_dormir", lambda s: None)
    with pytest.raises(D.urllib.error.HTTPError) as e:
        D.descargar(f"{base}/logo.png")
    assert e.value.code == 429 and len(pedidas) == 2
