"""El papel fijado a mano por marca gana sobre la medida.

El equipo, mirando la lámina del 2026-10-20: «aplícalos todos sobre claro». Diez
marcas van en papel claro aunque la medida diga otra cosa; la que lo
necesita de verdad es `falabella`, cuyo verde lima (#ADD500) contrasta ≈1,55
con el papel claro, bajo `CONTRASTE_MINIMO`.

La regla: `fondo: claro|oscuro` en la fila de `data/brand_logos.yaml`; al
regenerar `fondo_de_logo.json` se copia a la sección `fijados` (aparte de
`activos`, que sigue guardando solo medidas) y `FondosDeLogo.fondo()` la
consulta antes que la medida.

Los que importan que no se apaguen solos:
* `test_falabella_va_al_claro_aunque_la_medida_lo_mande_al_oscuro` — el
  caso del encargo, con la medida real comprobada en el mismo test;
* `test_la_tabla_trae_exactamente_los_fijados_del_yaml` — si alguien fija
  una marca en el YAML y no regenera, la tabla miente y esto se pone rojo.
"""
from __future__ import annotations

import json
import struct
import zlib
from pathlib import Path

import pytest

from segunlaia.api.panel import tinta_de_logo as T
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.tinta_de_logo import CLARO, OSCURO, FondosDeLogo, fondo_de

RAIZ = Path(__file__).resolve().parents[3]
MANIFIESTO = RAIZ / "data" / "brand_logos.yaml"
LOGOS = RAIZ / "assets" / "logos"

#: Las diez de la lámina del 2026-10-20 fijadas en papel claro.
LAS_DIEZ = ("agrosuper", "nestle-chile", "colun", "falabella", "banco-falabella",
            "afp-capital", "afp-cuprum", "uc-christus", "acuenta", "paris")


def _png_blanco(ruta: Path) -> None:
    """Un PNG de 4x4 de tinta blanca opaca: la medida lo manda al oscuro."""
    def trozo(tag: bytes, cuerpo: bytes) -> bytes:
        return (struct.pack(">I", len(cuerpo)) + tag + cuerpo
                + struct.pack(">I", zlib.crc32(tag + cuerpo) & 0xFFFFFFFF))
    fila = b"\x00" + b"\xff\xff\xff\xff" * 4
    ruta.write_bytes(b"\x89PNG\r\n\x1a\n"
                     + trozo(b"IHDR", struct.pack(">IIBBBBB", 4, 4, 8, 6, 0, 0, 0))
                     + trozo(b"IDAT", zlib.compress(fila * 4))
                     + trozo(b"IEND", b""))


# ── El dato real ──────────────────────────────────────────────────────────


def test_falabella_va_al_claro_aunque_la_medida_lo_mande_al_oscuro():
    medida = T.medir(LOGOS / "falabella.png")
    assert fondo_de(medida) == OSCURO, "la medida ya no lo manda al oscuro: el caso cambió"
    assert FondosDeLogo.desde_json().fondo("falabella.png") == CLARO


@pytest.mark.parametrize("marca", LAS_DIEZ)
def test_las_diez_de_la_lamina_van_al_claro(marca):
    assert FondosDeLogo.desde_json().fondo(f"{marca}.png") == CLARO


def test_el_catalogo_del_panel_entrega_falabella_en_claro():
    """De punta a punta por donde el panel lo pide: `CatalogoLogos.para()`."""
    cat = CatalogoLogos.desde_yaml(MANIFIESTO, raiz_archivos=LOGOS)
    assert cat.para("falabella", "Falabella")["fondo"] == CLARO


def test_la_tabla_trae_exactamente_los_fijados_del_yaml():
    crudo = json.loads(T.TABLA.read_text(encoding="utf-8"))
    assert crudo.get("fijados") == T.fijados_del_manifiesto(MANIFIESTO), (
        "la tabla no refleja los `fondo` del YAML: regenera con "
        "`python -m segunlaia.api.panel.tinta_de_logo assets/logos`")


def test_fijar_no_cambia_las_medidas_de_la_tabla():
    """Los fijados van aparte: `activos` sigue siendo solo números."""
    crudo = json.loads(T.TABLA.read_text(encoding="utf-8"))
    assert set(crudo["activos"]["falabella.png"]) == {"tinta", "claro", "oscuro", "blanco", "noche"}


def test_las_marcas_sin_fondo_siguen_mandadas_por_la_medida():
    """Fijar diez no arrastra al resto: arauco (tinta blanca) sigue en oscuro."""
    tabla = FondosDeLogo.desde_json()
    assert "arauco.oscuro.png" not in T.fijados_del_manifiesto(MANIFIESTO)
    assert tabla.fondo("arauco.oscuro.png") == OSCURO


# ── La regla, con datos armados ──────────────────────────────────────────


def test_el_fijado_gana_en_las_dos_direcciones(tmp_path):
    ruta = tmp_path / "t.json"
    ruta.write_text(json.dumps({
        "activos": {
            "blanco.png": {"tinta": 100, "claro": 0.0, "oscuro": 0.9},
            "negro.png": {"tinta": 100, "claro": 0.9, "oscuro": 0.0},
        },
        "fijados": {"blanco.png": "claro", "negro.png": "oscuro"},
    }), encoding="utf-8")
    t = FondosDeLogo.desde_json(ruta)
    assert t.fondo("blanco.png") == CLARO
    assert t.fondo("negro.png") == OSCURO
    assert t.oscuros() == {"negro.png"}


@pytest.mark.parametrize("fijados", ['"no es un dict"', '{"blanco.png": "rosado"}',
                                     '{"blanco.png": 3}'])
def test_un_fijado_roto_no_tumba_nada_y_manda_la_medida(tmp_path, fijados):
    ruta = tmp_path / "t.json"
    ruta.write_text('{"activos": {"blanco.png": {"tinta": 100, "claro": 0.0, '
                    f'"oscuro": 0.9}}}}, "fijados": {fijados}}}', encoding="utf-8")
    assert FondosDeLogo.desde_json(ruta).fondo("blanco.png") == OSCURO


def test_el_manifiesto_da_el_nombre_del_archivo_y_su_papel(tmp_path):
    y = tmp_path / "m.yaml"
    y.write_text(
        "logos:\n"
        "- {brand_id: a, archivo: assets/logos/a.png, confianza: alta, fondo: claro}\n"
        "- {brand_id: b, archivo: assets/logos/b.png, confianza: alta}\n"
        "- {brand_id: c, archivo: null, confianza: ninguna}\n", encoding="utf-8")
    assert T.fijados_del_manifiesto(y) == {"a.png": CLARO}


@pytest.mark.parametrize("fila", [
    "{brand_id: a, archivo: assets/logos/a.png, fondo: rosado}",
    "{brand_id: a, archivo: null, fondo: claro}",
])
def test_el_manifiesto_rechaza_un_fijado_que_no_se_puede_aplicar(tmp_path, fila):
    """Al generar se falla fuerte: un `fondo` mal escrito o sin archivo que
    pintar no puede quedar como si nada."""
    y = tmp_path / "m.yaml"
    y.write_text(f"logos:\n- {fila}\n", encoding="utf-8")
    with pytest.raises(ValueError):
        T.fijados_del_manifiesto(y)


def test_escribir_tabla_guarda_los_fijados_y_la_lectura_los_aplica(tmp_path):
    _png_blanco(tmp_path / "x.png")
    destino = tmp_path / "t.json"
    T.escribir_tabla(tmp_path, destino, fijados={"x.png": CLARO})
    crudo = json.loads(destino.read_text(encoding="utf-8"))
    assert crudo["fijados"] == {"x.png": CLARO}
    t = FondosDeLogo.desde_json(destino)
    assert fondo_de(t.medida("x.png")) == OSCURO
    assert t.fondo("x.png") == CLARO
    # sin fijados, la sección va vacía y manda la medida
    T.escribir_tabla(tmp_path, destino)
    assert json.loads(destino.read_text(encoding="utf-8"))["fijados"] == {}
    assert FondosDeLogo.desde_json(destino).fondo("x.png") == OSCURO
