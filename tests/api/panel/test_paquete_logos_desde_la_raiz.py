"""El panel de un paquete encuentra los logos aunque se levante desde otra carpeta.

`python -m segunlaia.api.panel.paquete <carpeta>` resolvía el catálogo y
`assets/logos/` respecto del directorio de trabajo: arrancado desde la
carpeta de arriba, todas las marcas salían con monograma sin ningún aviso
(el monograma es un resultado válido, así que nada se queja). Ahora se
resuelven respecto de la raíz del repositorio.
"""
from __future__ import annotations

import os
import struct
import zlib
from pathlib import Path

import pytest

from segunlaia.api.panel import __main__ as entrada
from segunlaia.api.panel.paquete import __main__ as arranque

RAIZ = Path(__file__).resolve().parents[3]
MUESTRA = RAIZ / "tests" / "fixtures" / "paquete_muestra"


def _png() -> bytes:
    def trozo(tag: bytes, cuerpo: bytes) -> bytes:
        return (struct.pack(">I", len(cuerpo)) + tag + cuerpo
                + struct.pack(">I", zlib.crc32(tag + cuerpo) & 0xFFFFFFFF))
    fila = b"\x00" + b"\x00\x00\x00\xff" * 32
    return (b"\x89PNG\r\n\x1a\n"
            + trozo(b"IHDR", struct.pack(">IIBBBBB", 32, 32, 8, 6, 0, 0, 0))
            + trozo(b"IDAT", zlib.compress(fila * 32)) + trozo(b"IEND", b""))


@pytest.fixture
def arranque_capturado(monkeypatch, tmp_path):
    """`main` sin servidor: guarda lo que recibe `create_panel_app` y corre
    con un entorno propio y desde una carpeta vacía que no es la raíz."""
    recibido: dict = {}

    def falsa(store, **kw):
        recibido.update(kw)
        return object()

    monkeypatch.setattr(entrada, "create_panel_app", falsa)
    import uvicorn
    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: None)
    env = {k: v for k, v in os.environ.items()
           if k not in ("BRAND_LOGOS", "LOGOS_DIR", "K_SERVICE", "K_REVISION",
                        "CLOUD_RUN_JOB", "GAE_ENV", "FUNCTION_TARGET")}
    monkeypatch.setattr(os, "environ", env)
    otra = tmp_path / "otra-carpeta"
    otra.mkdir()
    monkeypatch.chdir(otra)
    return recibido


def test_la_raiz_es_la_del_repositorio():
    assert arranque.RAIZ == RAIZ
    assert (arranque.RAIZ / "data" / "brand_logos.yaml").is_file()


def test_desde_otra_carpeta_el_panel_ve_los_logos_del_repositorio(
        arranque_capturado, monkeypatch, tmp_path):
    repo = tmp_path / "repo"
    (repo / "data").mkdir(parents=True)
    (repo / "assets" / "logos").mkdir(parents=True)
    (repo / "data" / "brand_logos.yaml").write_text(
        "logos:\n- brand_id: alfa-ficticia\n  archivo: assets/logos/alfa-ficticia.png\n"
        "  fuente: 'prueba'\n  confianza: alta\n", encoding="utf-8")
    (repo / "assets" / "logos" / "alfa-ficticia.png").write_bytes(_png())
    monkeypatch.setattr(arranque, "RAIZ", repo)

    assert arranque.main([str(MUESTRA)]) == 0
    assert arranque_capturado["logos_dir"] == str(repo / "assets" / "logos")
    assert arranque_capturado["logos"].cobertura()["con_imagen"] == 1


def test_las_variables_del_entorno_siguen_mandando(arranque_capturado, tmp_path):
    propia = tmp_path / "mis-logos"
    os.environ["LOGOS_DIR"] = str(propia)
    assert arranque.main([str(MUESTRA)]) == 0
    assert arranque_capturado["logos_dir"] == str(propia)


def test_rutas_del_repositorio_no_pisa_lo_definido():
    env = {"BRAND_LOGOS": "otro.yaml"}
    arranque.rutas_del_repositorio(env)
    assert env["BRAND_LOGOS"] == "otro.yaml"
    assert env["LOGOS_DIR"] == str(RAIZ / "assets" / "logos")
