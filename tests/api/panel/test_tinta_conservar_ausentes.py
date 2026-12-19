"""`tinta_de_logo.py --conservar-ausentes`: una instalación parcial de logos
no borra las medidas del resto.

Quien abre un paquete baja solo los logos de sus marcas. Regenerar la tabla
con esos archivos, sin la opción, la deja solo con ellos: las medidas de las
variantes y de las marcas que no se bajaron desaparecen. Con la opción se
recalculan los presentes y se conservan los ausentes.

Y el comando se ejecuta como archivo, desde un entorno que no tiene FastAPI
ni el paquete del panel instalados: eso también se prueba.
"""
from __future__ import annotations

import json
import os
import shutil
import struct
import subprocess
import sys
import zlib
from pathlib import Path

from segunlaia.api.panel.tinta_de_logo import escribir_tabla, main, medir

RAIZ = Path(__file__).resolve().parents[3]
ARCHIVO = RAIZ / "segunlaia" / "api" / "panel" / "tinta_de_logo.py"


def _png(color: tuple[int, int, int, int], lado: int = 4) -> bytes:
    def trozo(tag: bytes, cuerpo: bytes) -> bytes:
        return (struct.pack(">I", len(cuerpo)) + tag + cuerpo
                + struct.pack(">I", zlib.crc32(tag + cuerpo) & 0xFFFFFFFF))
    fila = b"\x00" + bytes(color) * lado
    return (b"\x89PNG\r\n\x1a\x0a"
            + trozo(b"IHDR", struct.pack(">IIBBBBB", lado, lado, 8, 6, 0, 0, 0))
            + trozo(b"IDAT", zlib.compress(fila * lado))
            + trozo(b"IEND", b""))


NEGRO = (0, 0, 0, 255)
BLANCO = (255, 255, 255, 255)


def _activos(tabla: Path) -> dict:
    return json.loads(tabla.read_text(encoding="utf-8"))["activos"]


def test_renombrar_un_logo_conserva_la_medida_del_nombre_anterior(tmp_path):
    """La regresión pedida: medir un primer logo, renombrarlo y regenerar con
    la opción; quedan las medidas del nombre anterior y del nuevo."""
    logos, tabla = tmp_path / "logos", tmp_path / "tabla.json"
    logos.mkdir()
    (logos / "primero.png").write_bytes(_png(NEGRO))
    escribir_tabla(logos, tabla)
    antes = _activos(tabla)["primero.png"]
    (logos / "primero.png").rename(logos / "segundo.png")
    escribir_tabla(logos, tabla, conservar_ausentes=True)
    activos = _activos(tabla)
    assert set(activos) == {"primero.png", "segundo.png"}
    assert activos["primero.png"] == antes


def test_sin_la_opcion_la_tabla_queda_solo_con_los_presentes(tmp_path):
    """El comportamiento de siempre no cambia: regeneración completa."""
    logos, tabla = tmp_path / "logos", tmp_path / "tabla.json"
    logos.mkdir()
    (logos / "primero.png").write_bytes(_png(NEGRO))
    escribir_tabla(logos, tabla)
    (logos / "primero.png").rename(logos / "segundo.png")
    escribir_tabla(logos, tabla)
    assert set(_activos(tabla)) == {"segundo.png"}


def test_el_presente_se_vuelve_a_medir_y_gana_sobre_la_medida_guardada(tmp_path):
    logos, tabla = tmp_path / "logos", tmp_path / "tabla.json"
    logos.mkdir()
    ruta = logos / "marca.png"
    ruta.write_bytes(_png(NEGRO))
    escribir_tabla(logos, tabla)
    ruta.write_bytes(_png(BLANCO))
    escribir_tabla(logos, tabla, conservar_ausentes=True)
    m = medir(ruta)
    assert _activos(tabla)["marca.png"]["claro"] == round(m.claro, 4)
    assert _activos(tabla)["marca.png"]["claro"] < 0.3  # blanco: no se lee en claro


def test_sin_tabla_previa_la_opcion_no_falla(tmp_path):
    logos = tmp_path / "logos"
    logos.mkdir()
    (logos / "a.png").write_bytes(_png(NEGRO))
    assert escribir_tabla(logos, tmp_path / "no-existe.json", conservar_ausentes=True) == 1
    assert set(_activos(tmp_path / "no-existe.json")) == {"a.png"}


def test_la_linea_de_comandos_pasa_la_opcion(tmp_path, capsys):
    logos, tabla = tmp_path / "logos", tmp_path / "tabla.json"
    logos.mkdir()
    (logos / "viejo.png").write_bytes(_png(NEGRO))
    assert main([str(logos), "--tabla", str(tabla)]) == 0
    (logos / "viejo.png").rename(logos / "nuevo.png")
    assert main([str(logos), "--tabla", str(tabla), "--conservar-ausentes"]) == 0
    assert set(_activos(tabla)) == {"viejo.png", "nuevo.png"}
    assert "(2 en la tabla)" in capsys.readouterr().out


def test_se_ejecuta_como_archivo_sin_fastapi_ni_el_paquete(tmp_path):
    """El comando del README: `python segunlaia/api/panel/tinta_de_logo.py
    assets/logos --conservar-ausentes`, en el entorno de los logos, que no
    tiene FastAPI. Se bloquea el import de `fastapi` y del paquete del
    proyecto; si el archivo los importara, el proceso fallaría."""
    logos, tabla = tmp_path / "logos", tmp_path / "tabla.json"
    logos.mkdir()
    (logos / "a.png").write_bytes(_png(NEGRO))
    shutil.copy(RAIZ / "data" / "brand_logos.yaml", tmp_path / "brand_logos.yaml")
    codigo = (
        "import runpy, sys\n"
        "for m in ('fastapi', 'starlette', 'segunlaia', 'segunlaia'):\n"
        "    sys.modules[m] = None\n"
        f"sys.argv = [{str(ARCHIVO)!r}, {str(logos)!r}, '--tabla', {str(tabla)!r},"
        " '--conservar-ausentes']\n"
        f"runpy.run_path({str(ARCHIVO)!r}, run_name='__main__')\n")
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    r = subprocess.run([sys.executable, "-I", "-c", codigo], cwd=tmp_path, env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert set(_activos(tabla)) == {"a.png"}
