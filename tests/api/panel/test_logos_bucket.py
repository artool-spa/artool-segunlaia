"""Los logos del bucket del back-office en el panel.

Orden de resolución por marca: **objeto del bucket → archivo del repositorio →
monograma**. Qué se exige:

* **Índice con caché**: un listado de `logos/`, refresco por TTL (120 s), copia
  vieja si Storage falla, y vacío (sin lanzar) si falla sin copia.
* **El bucket manda sobre el YAML** (`archivo: null` + objeto = hay logo), y el
  repo sigue de respaldo cuando no hay objeto.
* **`url`** del logo = `/static/logos/{id}.png?v=<generación>` (nunca una URL
  del bucket); un logo del bucket es «confirmado» (nunca provisorio).
* **El papel (`fondo`)**: un objeto idéntico al del repo reutiliza la medida
  guardada; uno distinto se mide de sus bytes, una vez por generación.
* **La ruta `/static/logos/{nombre}`** sirve los bytes del bucket con caché de
  navegador (`immutable` si `?v=` es la generación vigente), cae al repo, y un
  fallo de Storage nunca da 500 ni sale por la imagen.
* El panel arranca y se ve igual sin bucket.
"""
from __future__ import annotations

import base64
import hashlib
import struct
import zlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel import logos_bucket as LB
from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from segunlaia.api.panel.tinta_de_logo import CLARO, OSCURO
from tests.api.panel import datos_grupos as G
from tests.api.panel.datos_panel import _verificador_falso

BUCKET = "mi-proyecto-recursos"


def png(rgba: tuple[int, int, int, int], lado: int = 8) -> bytes:
    """Un PNG RGBA de un solo color (lo justo para medirlo)."""
    fila = b"\x00" + bytes(rgba) * lado
    crudo = zlib.compress(fila * lado)

    def trozo(tipo: bytes, cuerpo: bytes) -> bytes:
        return (struct.pack(">I", len(cuerpo)) + tipo + cuerpo
                + struct.pack(">I", zlib.crc32(tipo + cuerpo) & 0xFFFFFFFF))

    return (b"\x89PNG\r\n\x1a\n"
            + trozo(b"IHDR", struct.pack(">IIBBBBB", lado, lado, 8, 6, 0, 0, 0))
            + trozo(b"IDAT", crudo) + trozo(b"IEND", b""))


BLANCO = png((255, 255, 255, 255))      # tinta blanca: pide papel oscuro
NEGRO = png((10, 10, 10, 255))          # tinta oscura: papel claro


class Reloj:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class Blob:
    def __init__(self, nombre, datos, generacion):
        self.name = f"logos/{nombre}"
        self._datos = datos
        self.generation = generacion
        self.md5_hash = base64.b64encode(hashlib.md5(datos).digest()).decode()
        self.size = len(datos)


class ClienteDeStorage:
    """Doble mínimo del cliente de Cloud Storage."""

    def __init__(self, objetos: dict[str, tuple[bytes, int]]):
        self.objetos = dict(objetos)
        self.listados = 0
        self.descargas: list[str] = []
        self.falla_el_listado = False
        self.falla_la_descarga = False

    def list_blobs(self, bucket, prefix=""):
        assert bucket == BUCKET and prefix == "logos/"
        self.listados += 1
        if self.falla_el_listado:
            raise RuntimeError("403 sin permiso")
        return [Blob(n, d, g) for n, (d, g) in self.objetos.items()]

    def bucket(self, nombre):
        assert nombre == BUCKET
        cliente = self

        class _B:
            def blob(self, objeto):
                class _O:
                    def download_as_bytes(_s):
                        cliente.descargas.append(objeto)
                        if cliente.falla_la_descarga:
                            raise RuntimeError("503")
                        return cliente.objetos[objeto.removeprefix("logos/")][0]
                return _O()
        return _B()


def _bucket(objetos, reloj=None, **k):
    cli = ClienteDeStorage(objetos)
    return cli, LB.LogosDelBucket(cli, BUCKET, reloj=reloj or Reloj(), **k)


# ── 1 · El índice ─────────────────────────────────────────────────────────


def test_un_solo_listado_y_se_renueva_cada_120_segundos():
    reloj = Reloj()
    cli, b = _bucket({"bci.png": (NEGRO, 11)}, reloj)
    assert LB.SEGUNDOS_DE_CACHE == 120
    assert b.objeto("bci.png").generacion == "11"
    assert b.objeto("bci.png") and cli.listados == 1
    reloj.t = 119
    b.objeto("bci.png")
    assert cli.listados == 1
    cli.objetos["bci.png"] = (NEGRO, 12)
    reloj.t = 121
    assert b.objeto("bci.png").generacion == "12" and cli.listados == 2


def test_lo_que_sube_el_back_office_aparece_sin_reiniciar():
    reloj = Reloj()
    cli, b = _bucket({}, reloj)
    assert b.objeto("nuevo.png") is None
    cli.objetos["nuevo.png"] = (NEGRO, 5)
    reloj.t = 200
    assert b.objeto("nuevo.png") is not None


def test_si_storage_falla_se_sirve_la_copia_vieja_y_se_reintenta_en_la_siguiente():
    reloj = Reloj()
    cli, b = _bucket({"bci.png": (NEGRO, 1)}, reloj)
    assert b.objeto("bci.png")
    cli.falla_el_listado = True
    reloj.t = 500
    assert b.objeto("bci.png") is not None          # la copia vieja
    cli.falla_el_listado = False
    cli.objetos["otro.png"] = (NEGRO, 2)
    reloj.t = 505
    assert b.objeto("otro.png") is None              # aún en la espera
    assert cli.listados == 2
    reloj.t = 511
    assert b.objeto("otro.png") is not None         # volvió a preguntar


def test_un_storage_caido_no_se_golpea_una_vez_por_marca():
    reloj = Reloj()
    cli, b = _bucket({"bci.png": (NEGRO, 1)}, reloj)
    cli.falla_el_listado = True
    for _ in range(50):
        b.objeto("bci.png")
    assert cli.listados == 1                          # un intento y espera


def test_si_storage_falla_sin_copia_el_indice_queda_vacio_y_no_lanza():
    cli, b = _bucket({"bci.png": (NEGRO, 1)})
    cli.falla_el_listado = True
    assert b.objeto("bci.png") is None
    assert b.bytes("bci.png") is None


def test_solo_cuentan_los_png_de_la_carpeta_de_logos():
    cli, b = _bucket({"bci.png": (NEGRO, 1), "nota.txt": (b"x", 2)})
    assert b.objeto("nota.txt") is None and b.objeto("bci.png")


def test_los_bytes_se_guardan_por_generacion():
    reloj = Reloj()
    cli, b = _bucket({"bci.png": (NEGRO, 1)}, reloj)
    assert b.bytes("bci.png") == NEGRO and b.bytes("bci.png") == NEGRO
    assert cli.descargas == ["logos/bci.png"]
    cli.objetos["bci.png"] = (BLANCO, 2)
    reloj.t = 300
    assert b.bytes("bci.png") == BLANCO and len(cli.descargas) == 2


def test_una_descarga_que_falla_da_none_y_no_lanza():
    cli, b = _bucket({"bci.png": (NEGRO, 1)})
    cli.falla_la_descarga = True
    assert b.bytes("bci.png") is None


# ── 2 · El orden de resolución en `para()` ────────────────────────────────

YAML = """
logos:
  - {brand_id: bci, archivo: bci.png, confianza: media, motivo: dudoso}
  - {brand_id: banco-de-chile, archivo: null, confianza: ninguna}
  - {brand_id: solo-repo, archivo: solo-repo.png, confianza: alta}
  - {brand_id: nadie, archivo: null, confianza: ninguna}
"""


def _catalogo(tmp_path, objetos, **k):
    (tmp_path / "bci.png").write_bytes(NEGRO)
    (tmp_path / "solo-repo.png").write_bytes(NEGRO)
    y = tmp_path / "logos.yaml"
    y.write_text(YAML, encoding="utf-8")
    cli, b = _bucket(objetos, **k)
    return cli, CatalogoLogos.desde_yaml(y, raiz_archivos=tmp_path, bucket=b)


def test_el_bucket_gana_aunque_el_yaml_diga_que_no_hay_logo(tmp_path):
    _, c = _catalogo(tmp_path, {"banco-de-chile.png": (BLANCO, 1792152902389272)})
    d = c.para("banco-de-chile", "Banco de Chile")
    assert d["archivo"] == "banco-de-chile.png"
    assert d["url"] == "/static/logos/banco-de-chile.png?v=1792152902389272"
    assert d["nivel"] == "alta" and d["provisorio"] is False and d["motivo"] is None
    assert "storage.googleapis" not in d["url"] and BUCKET not in d["url"]


def test_el_bucket_gana_sobre_un_logo_provisorio_del_repo(tmp_path):
    _, c = _catalogo(tmp_path, {"bci.png": (NEGRO, 7)})
    d = c.para("bci", "BCI")
    assert d["url"].endswith("?v=7")
    assert d["provisorio"] is False and d["nivel"] == "alta"


def test_sin_objeto_sigue_el_archivo_del_repo(tmp_path):
    _, c = _catalogo(tmp_path, {})
    d = c.para("solo-repo", "Solo repo")
    assert d["archivo"] == "solo-repo.png" and d["url"] is None
    assert d["nivel"] == "alta"
    prov = c.para("bci", "BCI")
    assert prov["archivo"] == "bci.png" and prov["provisorio"] is True


def test_sin_objeto_ni_archivo_va_el_monograma(tmp_path):
    _, c = _catalogo(tmp_path, {})
    d = c.para("nadie", "Nadie Sa")
    assert d["archivo"] is None and d["url"] is None
    assert d["iniciales"] == "NS" and d["nivel"] == "ninguna"


def test_una_marca_fuera_del_yaml_con_objeto_en_el_bucket_tambien_tiene_logo(tmp_path):
    _, c = _catalogo(tmp_path, {"desconocida.png": (NEGRO, 3)})
    d = c.para("desconocida", "Desconocida")
    assert d["url"] == "/static/logos/desconocida.png?v=3"


def test_si_storage_no_responde_el_panel_cae_al_repo_y_al_monograma(tmp_path):
    cli, c = _catalogo(tmp_path, {"banco-de-chile.png": (BLANCO, 1)})
    cli.falla_el_listado = True
    assert c.para("banco-de-chile", "Banco de Chile")["archivo"] is None
    assert c.para("solo-repo", "Solo repo")["archivo"] == "solo-repo.png"


def test_sin_bucket_el_catalogo_es_el_de_siempre(tmp_path):
    (tmp_path / "solo-repo.png").write_bytes(NEGRO)
    y = tmp_path / "logos.yaml"
    y.write_text(YAML, encoding="utf-8")
    c = CatalogoLogos.desde_yaml(y, raiz_archivos=tmp_path)
    d = c.para("solo-repo", "Solo repo")
    assert d["archivo"] == "solo-repo.png" and d["url"] is None


# ── 3 · El papel ──────────────────────────────────────────────────────────


def test_un_objeto_idéntico_al_del_repo_reutiliza_la_medida_guardada(tmp_path):
    from segunlaia.api.panel.tinta_de_logo import FondosDeLogo, Medida

    tabla = FondosDeLogo({"bci.png": Medida(100, 0.0, 1.0, 1.0)})   # oscuro
    (tmp_path / "bci.png").write_bytes(NEGRO)        # pero el archivo es NEGRO
    y = tmp_path / "l.yaml"
    y.write_text("logos:\n  - {brand_id: bci, archivo: bci.png, confianza: alta}\n")
    cli, b = _bucket({"bci.png": (NEGRO, 1)})
    c = CatalogoLogos(CatalogoLogos.desde_yaml(y, raiz_archivos=tmp_path)._m,
                      fondos=tabla, bucket=b, raiz=tmp_path)
    assert c.para("bci", "BCI")["fondo"] == OSCURO       # la de la tabla, no medida
    assert cli.descargas == []                            # sin bajar ni medir


def test_un_objeto_distinto_se_mide_de_sus_bytes_una_sola_vez(tmp_path, monkeypatch):
    from segunlaia.api.panel import tinta_de_logo as T

    llamadas = []
    real = T.medir_bytes
    monkeypatch.setattr(T, "medir_bytes", lambda d: (llamadas.append(1), real(d))[1])
    (tmp_path / "bci.png").write_bytes(NEGRO)
    y = tmp_path / "l.yaml"
    y.write_text("logos:\n  - {brand_id: bci, archivo: bci.png, confianza: alta}\n")
    cli, b = _bucket({"bci.png": (BLANCO, 9)})        # distinto del repo: tinta blanca
    c = CatalogoLogos.desde_yaml(y, raiz_archivos=tmp_path, bucket=b)
    assert c.para("bci", "BCI")["fondo"] == OSCURO
    assert c.para("bci", "BCI")["fondo"] == OSCURO
    assert len(llamadas) == 1


def test_un_objeto_nuevo_con_tinta_oscura_va_en_papel_claro(tmp_path):
    _, c = _catalogo(tmp_path, {"banco-de-chile.png": (NEGRO, 1)})
    assert c.para("banco-de-chile", "Banco de Chile")["fondo"] == CLARO


def test_si_el_objeto_no_se_puede_leer_el_papel_es_claro(tmp_path):
    cli, c = _catalogo(tmp_path, {"banco-de-chile.png": (BLANCO, 1)})
    cli.falla_la_descarga = True
    d = c.para("banco-de-chile", "Banco de Chile")
    assert d["fondo"] == CLARO and d["url"] is not None


# ── 4 · La ruta ───────────────────────────────────────────────────────────


def _app(tmp_path, objetos, reloj=None):
    (tmp_path / "solo-repo.png").write_bytes(NEGRO)
    y = tmp_path / "l.yaml"
    y.write_text(YAML, encoding="utf-8")
    cli, b = _bucket(objetos, reloj)
    cat = CatalogoLogos.desde_yaml(y, raiz_archivos=tmp_path, bucket=b)
    app = create_panel_app(PanelStoreEstatico(G.datos()), logos=cat,
                           logos_dir=tmp_path, token_verifier=_verificador_falso,
                           jerarquia=G.jerarquia())
    return cli, TestClient(app)


def test_la_ruta_sirve_los_bytes_del_bucket_con_cache_de_un_ano_si_la_version_coincide(tmp_path):
    cli, c = _app(tmp_path, {"banco-de-chile.png": (BLANCO, 55)})
    r = c.get("/static/logos/banco-de-chile.png?v=55")
    assert r.status_code == 200 and r.content == BLANCO
    assert r.headers["content-type"] == "image/png"
    assert r.headers["cache-control"] == "public, max-age=31536000, immutable"


def test_sin_version_o_con_otra_la_cache_es_corta(tmp_path):
    _, c = _app(tmp_path, {"banco-de-chile.png": (BLANCO, 55)})
    for url in ("/static/logos/banco-de-chile.png",
                "/static/logos/banco-de-chile.png?v=1"):
        r = c.get(url)
        assert r.status_code == 200 and r.content == BLANCO
        assert r.headers["cache-control"] == "public, max-age=300"


def test_sin_objeto_la_ruta_sirve_el_archivo_del_repo(tmp_path):
    _, c = _app(tmp_path, {})
    r = c.get("/static/logos/solo-repo.png")
    assert r.status_code == 200 and r.content == NEGRO


def test_el_bucket_manda_sobre_el_repo_con_el_mismo_nombre(tmp_path):
    _, c = _app(tmp_path, {"solo-repo.png": (BLANCO, 3)})
    assert c.get("/static/logos/solo-repo.png").content == BLANCO


def test_si_no_hay_ni_objeto_ni_archivo_es_404(tmp_path):
    _, c = _app(tmp_path, {})
    assert c.get("/static/logos/fantasma.png").status_code == 404


def test_si_storage_falla_al_bajar_el_objeto_cae_al_repo_o_404_sin_500(tmp_path):
    cli, c = _app(tmp_path, {"solo-repo.png": (BLANCO, 3), "otro.png": (BLANCO, 4)})
    cli.falla_la_descarga = True
    r = c.get("/static/logos/solo-repo.png")
    assert r.status_code == 200 and r.content == NEGRO      # el del repo
    assert c.get("/static/logos/otro.png").status_code == 404


@pytest.mark.parametrize("nombre", ["..%2Fsecreto.png", "%2e%2e%2fx.png",
                                    "a%2Fb.png", "x.png%00", "..%5Cx.png"])
def test_un_nombre_raro_no_llega_al_bucket(tmp_path, nombre):
    cli, c = _app(tmp_path, {"a.png": (BLANCO, 3)})
    r = c.get(f"/static/logos/{nombre}")
    assert r.status_code == 404
    assert cli.descargas == []


def test_el_objeto_se_baja_una_vez_aunque_se_pida_muchas(tmp_path):
    cli, c = _app(tmp_path, {"banco-de-chile.png": (BLANCO, 55)})
    for _ in range(5):
        c.get("/static/logos/banco-de-chile.png?v=55")
    assert cli.descargas == ["logos/banco-de-chile.png"]


# ── 5 · El arranque y el despliegue ───────────────────────────────────────


def test_el_arranque_sin_la_variable_del_bucket_no_usa_bucket():
    from segunlaia.api.panel import __main__ as arranque

    assert arranque.logos_del_bucket_del_entorno({}) is None
    assert arranque.logos_del_bucket_del_entorno({"BUCKET_DE_LOGOS": "  "}) is None


def test_el_arranque_con_la_variable_arma_el_indice_con_ese_bucket():
    from segunlaia.api.panel import __main__ as arranque

    cli = ClienteDeStorage({"bci.png": (NEGRO, 1)})
    b = arranque.logos_del_bucket_del_entorno(
        {"BUCKET_DE_LOGOS": BUCKET}, cliente=lambda: cli)
    assert cli.listados == 1                              # lo calienta al arrancar
    assert b.objeto("bci.png") and cli.listados == 1


def test_el_arranque_arma_el_catalogo_con_el_bucket_primero(tmp_path):
    from segunlaia.api.panel import __main__ as arranque

    (tmp_path / "solo-repo.png").write_bytes(NEGRO)
    y = tmp_path / "l.yaml"
    y.write_text(YAML, encoding="utf-8")
    cli = ClienteDeStorage({"banco-de-chile.png": (BLANCO, 77)})
    c = arranque.catalogo_de_logos(
        {"BUCKET_DE_LOGOS": BUCKET, "BRAND_LOGOS": str(y),
         "LOGOS_DIR": str(tmp_path)}, cliente=lambda: cli)
    assert c.para("banco-de-chile", "Banco de Chile")["url"].endswith("?v=77")
    assert c.para("solo-repo", "Solo repo")["archivo"] == "solo-repo.png"
    sin = arranque.catalogo_de_logos(
        {"BRAND_LOGOS": str(y), "LOGOS_DIR": str(tmp_path)})
    assert sin.para("banco-de-chile", "Banco de Chile")["archivo"] is None


def test_una_descarga_que_falla_no_se_reintenta_en_cada_pedido():
    cli, b = _bucket({"bci.png": (NEGRO, 1)})
    cli.falla_la_descarga = True
    for _ in range(20):
        assert b.bytes("bci.png") is None
    assert len(cli.descargas) == 1


def test_si_no_se_puede_crear_el_cliente_el_arranque_sigue_sin_bucket(capsys):
    from segunlaia.api.panel import __main__ as arranque

    def roto():
        raise RuntimeError("sin credenciales")

    assert arranque.logos_del_bucket_del_entorno(
        {"BUCKET_DE_LOGOS": BUCKET}, cliente=roto) is None
    assert "AVISO" in capsys.readouterr().err


def test_el_servicio_declara_el_bucket_de_logos():
    import yaml

    raiz = Path(__file__).resolve().parents[3]
    doc = yaml.safe_load((raiz / "despliegue/service.panel.yaml").read_text(encoding="utf-8"))
    env = {e["name"]: e.get("value") for e in
           doc["spec"]["template"]["spec"]["containers"][0]["env"]}
    assert env["BUCKET_DE_LOGOS"] == BUCKET
