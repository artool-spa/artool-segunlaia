"""El tema del panel VISTO en Chrome: claro u oscuro, y sin elección el del dispositivo.

Lo que decide la cascada y el orden de carga no se lee en un archivo: se mide
con la pantalla servida de verdad (`tema_arnes_panel.mjs`). Los tres estados,
el cambio del sistema en vivo, la persistencia al recargar, que la página nace
con el tema bueno, el foco con teclado, el ancho de teléfono, el almacenamiento
bloqueado y los logos con papel fijado.

`PANEL_TEMA=exigir` convierte «no pude mirar» en fallo;
`PANEL_CAPTURAS=<carpeta>` guarda las capturas de cada estado.
"""
from __future__ import annotations

import base64
import json
import os
import shutil
from pathlib import Path

import pytest

from segunlaia.api.panel.tinta_de_logo import decodificar_rgba
from tests.api.navegador import chrome as _chrome
from tests.api.navegador import correr
from tests.api.panel.test_pintura_del_panel import _medir_tile, _servidor

RAIZ = Path(__file__).resolve().parents[3]
ARNES = Path(__file__).parent / "tema_arnes_panel.mjs"
EXIGIR = os.environ.get("PANEL_TEMA") == "exigir"
CAPTURAS = os.environ.get("PANEL_CAPTURAS", "")

# Los tokens del documento, tal como los pinta el navegador.
PAPEL_CLARO, PAPEL_OSCURO = "rgb(246, 247, 249)", "rgb(13, 18, 24)"
TILE_DE_PAPEL_OSCURO = "rgb(34, 38, 44)"   # el papel del tile con `fondo: oscuro`, igual en los dos temas


def _falta(que: str):
    msg = f"No se pudo MIRAR el tema: falta {que}. PANEL_TEMA=exigir lo convierte en fallo."
    if EXIGIR:
        pytest.fail(msg)
    pytest.skip(msg)


@pytest.fixture(scope="module")
def visto() -> dict:
    if not shutil.which("node"):
        _falta("`node` en el PATH")
    if not _chrome():
        _falta("un Chrome/Chromium instalado")
    with _servidor() as (url, _registro):
        p = correr(["node", str(ARNES), url, _chrome(), CAPTURAS],
                           cwd=RAIZ, capture_output=True, text=True, timeout=240)
        if p.returncode != 0:
            raise AssertionError(f"el arnés no pudo mirar la pantalla:\n{p.stderr[-3000:]}")
        return json.loads(p.stdout)


# La cabecera a 390 px, con «Salir» visible, medía 189 px en main sin el selector.
TOPE_ALTO_CABECERA_TELEFONO = 195


def _se_cruzan(a: dict, b: dict) -> bool:
    return not (a["x"] + a["w"] <= b["x"] or b["x"] + b["w"] <= a["x"]
                or a["y"] + a["h"] <= b["y"] or b["y"] + b["h"] <= a["y"])


def _tema(v: dict) -> tuple[str, str]:
    return v["tema"], v["elegido"]


def _presionados(lectura: dict) -> list[str]:
    return [o["op"] for o in lectura["ops"] if o["presionado"] == "true"]


class TestClaroUOscuro:
    def test_sin_eleccion_con_el_dispositivo_en_claro_es_claro_y_nada_queda_guardado(self, visto):
        l = visto["sistema_claro"]["lectura"]
        assert _tema(l) == ("claro", None) and l["guardado"] is None
        assert l["fondoCuerpo"] == PAPEL_CLARO and l["colorScheme"] == "normal"
        assert _presionados(l) == ["claro"]     # se marca el tema que se ve

    def test_sin_eleccion_con_el_dispositivo_en_oscuro_es_oscuro(self, visto):
        l = visto["sistema_oscuro"]["lectura"]
        assert _tema(l) == ("oscuro", None)
        assert l["fondoCuerpo"] == PAPEL_OSCURO and l["colorScheme"] == "dark"
        assert _presionados(l) == ["oscuro"]

    def test_la_pildora_va_bajo_el_tema_que_se_ve_como_en_la_portada(self, visto):
        claro, oscuro = visto["sistema_claro"]["lectura"]["pildora"], visto["sistema_oscuro"]["lectura"]["pildora"]
        assert claro["contenido"] != "none" and claro["fondo"] == "rgb(74, 74, 74)" and claro["mueve"] == "none", claro
        assert oscuro["fondo"] == "rgb(236, 236, 236)" and oscuro["mueve"].startswith("matrix(1, 0, 0, 1, 38"), oscuro

    def test_forzado_oscuro_con_el_sistema_en_claro(self, visto):
        l = visto["forzado_oscuro"]["lectura"]
        assert _tema(l) == ("oscuro", "oscuro") and l["guardado"] == "oscuro"
        assert l["fondoCuerpo"] == PAPEL_OSCURO and l["colorScheme"] == "dark"
        assert _presionados(l) == ["oscuro"]

    def test_forzado_claro_con_el_sistema_en_oscuro(self, visto):
        l = visto["forzado_claro"]["lectura"]
        assert _tema(l) == ("claro", "claro") and l["guardado"] == "claro"
        assert l["fondoCuerpo"] == PAPEL_CLARO and l["colorScheme"] == "normal"
        assert _presionados(l) == ["claro"]

    def test_el_forzado_pinta_igual_que_el_sistema_del_mismo_modo(self, visto):
        """Una sola paleta: tinta, papel y cabecera idénticos."""
        for forzado, sistema in (("forzado_oscuro", "sistema_oscuro"), ("forzado_claro", "sistema_claro")):
            a, b = visto[forzado]["lectura"], visto[sistema]["lectura"]
            for campo in ("fondoCuerpo", "tintaCuerpo", "fondoCabecera", "papel", "colorScheme"):
                assert a[campo] == b[campo], (forzado, campo)


class TestSeguirAlSistema:
    def test_sin_eleccion_el_cambio_se_sigue_en_vivo_en_los_dos_sentidos(self, visto):
        assert _tema(visto["sistema_claro_pasa_a_oscuro"]) == ("oscuro", None)
        assert visto["sistema_claro_pasa_a_oscuro"]["fondoCuerpo"] == PAPEL_OSCURO
        assert _tema(visto["sistema_oscuro_vuelve_a_claro"]) == ("claro", None)
        assert visto["sistema_oscuro_vuelve_a_claro"]["fondoCuerpo"] == PAPEL_CLARO

    def test_forzado_no_sigue_al_sistema(self, visto):
        l = visto["forzado_oscuro_ante_cambio_del_sistema"]
        assert _tema(l) == ("oscuro", "oscuro") and l["fondoCuerpo"] == PAPEL_OSCURO

    def test_el_sistema_guardado_de_antes_sigue_al_dispositivo(self, visto):
        a, b = visto["heredado"], visto["heredado_sigue"]
        assert _tema(a) == ("oscuro", None) and a["guardado"] == "sistema"   # el dispositivo estaba en oscuro
        assert _presionados(a) == ["oscuro"]
        assert _tema(b) == ("claro", None)


class TestPersistenciaYParpadeo:
    def test_la_eleccion_sobrevive_a_recargar(self, visto):
        assert _tema(visto["forzado_oscuro_recargado"]) == ("oscuro", "oscuro")
        assert visto["forzado_oscuro_recargado"]["fondoCuerpo"] == PAPEL_OSCURO
        assert _tema(visto["forzado_claro_recargado"]) == ("claro", "claro")
        assert visto["forzado_claro_recargado"]["fondoCuerpo"] == PAPEL_CLARO

    @pytest.mark.parametrize("rastro", ["rastro_oscuro_recargado", "rastro_claro_recargado"])
    def test_la_pagina_nace_con_el_tema_bueno_antes_de_la_hoja_de_estilos(self, visto, rastro):
        """Un parpadeo es un tema equivocado antes del definitivo, o el tema
        puesto cuando la hoja ya puede pintar. El rastro anota cada valor de
        `data-tema` y si la hoja ya estaba en el documento en ese instante."""
        r = visto[rastro]
        final = "oscuro" if "oscuro" in rastro else "claro"
        assert r, "el rastro está vacío: no se vio ni una escritura de data-tema"
        assert [x["tema"] for x in r] == [final], f"el tema cambió durante la carga: {r}"
        assert not r[0]["hoja"], "el tema se puso cuando la hoja de estilos ya estaba en el documento"


class TestAlmacenamientoBloqueado:
    def test_sin_almacenamiento_sigue_al_dispositivo(self, visto):
        l = visto["sin_almacenamiento_sistema"]
        assert _tema(l) == ("oscuro", None)    # el dispositivo estaba en oscuro
        assert l["guardado"] == "ERROR"

    def test_sin_almacenamiento_la_eleccion_igual_se_aplica(self, visto):
        l = visto["sin_almacenamiento_elegido"]
        assert _tema(l) == ("claro", "claro") and l["fondoCuerpo"] == PAPEL_CLARO


class TestElControl:
    def test_tiene_nombre_accesible_en_cada_boton(self, visto):
        ops = visto["sistema_claro"]["lectura"]["ops"]
        assert [o["nombre"] for o in ops] == ["Tema claro", "Tema oscuro"]
        assert [o["titulo"] for o in ops] == [o["nombre"] for o in ops]

    def test_es_pequeno(self, visto):
        # Como en la cabecera de la portada: botones de 38 × 34 en pantallas anchas.
        for o in visto["sistema_claro"]["lectura"]["ops"]:
            assert o["visible"] and o["w"] <= 38 and o["h"] <= 34

    def test_el_foco_con_teclado_se_ve_y_enter_lo_activa(self, visto):
        f = visto["foco"]
        assert f, "con Tab no se llegó al selector de tema"
        assert f["enfocadoVisible"] and f["outlineStyle"] == "solid" and f["outlineWidth"] == "2px"
        assert _tema(visto["tras_enter"]) == ("claro", "claro")    # el primer botón es «claro»

    @pytest.mark.parametrize("clave", ["telefono", "telefono_claro"])
    def test_en_un_telefono_cabe_y_no_hay_scroll_horizontal(self, visto, clave):
        l = visto[clave]["lectura"]
        assert l["anchoVentana"] == 390
        assert not l["desborde"], f"scroll horizontal: {l['anchoDoc']} > {l['anchoVentana']}"
        assert all(o["visible"] and o["dentro"] for o in l["ops"])

    @pytest.mark.parametrize("clave", ["telefono", "telefono_claro"])
    def test_en_un_telefono_el_selector_no_aprieta_la_cabecera(self, visto, clave):
        """Sin el selector la cabecera mide ~189 px a 390 px de ancho con «Salir»
        (3 líneas de corrida); si le quita ancho a la columna del título, crece y el texto se parte."""
        l = visto[clave]["lectura"]
        assert l["cabecera"]["alto"] <= TOPE_ALTO_CABECERA_TELEFONO, l["cabecera"]
        c = l["cajas"]
        for otro in ("titulo", "corrida", "migas", "salir"):
            if c[otro] and c[otro]["w"] > 0:
                assert not _se_cruzan(c["tema"], c[otro]), (otro, c["tema"], c[otro])

    def test_en_el_telefono_los_dos_temas_se_aplican(self, visto):
        assert _tema(visto["telefono"]["lectura"]) == ("oscuro", "oscuro")
        assert _tema(visto["telefono_claro"]["lectura"]) == ("claro", "claro")


def _por_etiqueta(cfg: dict) -> dict[str, dict]:
    ancho, _alto, px = decodificar_rgba(
        base64.b64decode(cfg["captura"]), pixeles_maximos=50_000_000)
    return {t["etiqueta"]: _medir_tile(px, ancho, t, cfg["escala"] or 1) for t in cfg["pintadas"]}


class TestLosLogosConPapelFijado:
    """El papel del tile lo decide el servidor (`fondo`); el tema no lo toca.

    Con el tema forzado cada tile queda con el mismo papel, y se lee igual de
    bien, que con el mismo modo elegido por el sistema operativo.
    """

    @pytest.mark.parametrize("forzado,sistema", [("forzado_oscuro", "sistema_oscuro"),
                                                 ("forzado_claro", "sistema_claro")])
    def test_cada_tile_queda_con_el_mismo_papel_que_con_el_sistema(self, visto, forzado, sistema):
        a, b = _por_etiqueta(visto[forzado]), _por_etiqueta(visto[sistema])
        assert a.keys() == b.keys() and len(a) >= 5
        for nombre in a:
            assert a[nombre]["fondo"] == b[nombre]["fondo"], nombre
            assert a[nombre]["clases"] == b[nombre]["clases"], nombre
            assert abs(a[nombre]["visible"] - b[nombre]["visible"]) < 0.01, nombre

    @pytest.mark.parametrize("cfg,papel_claro", [("forzado_claro", PAPEL_CLARO), ("forzado_oscuro", PAPEL_OSCURO),
                                                 ("sistema_claro", PAPEL_CLARO), ("sistema_oscuro", PAPEL_OSCURO)])
    def test_el_papel_de_cada_clase_de_tile(self, visto, cfg, papel_claro):
        t = _por_etiqueta(visto[cfg])
        rgb = lambda c: "rgb(%d, %d, %d)" % c   # noqa: E731
        # Cada logo trae sus dos versiones y la pantalla pinta la del tema. Las de tinta oscura se leen sobre el
        # papel del tema en los dos temas. La variante blanca de estos tiles no declara versión clara: en el tema
        # claro va sobre el tile oscuro fijo y en el oscuro sobre el papel del tema.
        oscuro = papel_claro == PAPEL_OSCURO
        assert rgb(t["ACHS"]["fondo"]) == papel_claro and "en-oscuro" not in t["ACHS"]["clases"]
        assert rgb(t["Marca Uno"]["fondo"]) == papel_claro
        esperado = papel_claro if oscuro else TILE_DE_PAPEL_OSCURO
        assert rgb(t["Mutual de Seguridad"]["fondo"]) == esperado
        assert ("en-oscuro" in t["Mutual de Seguridad"]["clases"]) is (not oscuro)
        assert rgb(t["Marca Dos"]["fondo"]) == esperado

    @pytest.mark.parametrize("cfg", ["forzado_claro", "forzado_oscuro"])
    def test_ningun_logo_con_imagen_queda_en_blanco(self, visto, cfg):
        for nombre, t in _por_etiqueta(visto[cfg]).items():
            if t["esImagen"]:
                assert t["visible"] >= 0.04, (cfg, nombre, t["visible"])

    def test_el_provisorio_conserva_sus_dos_senales_en_los_dos_temas(self, visto):
        for cfg in ("forzado_claro", "forzado_oscuro"):
            ist = _por_etiqueta(visto[cfg])["IST"]
            assert ist["provisorio"] and ist["bordeEstilo"] == "dashed", cfg
