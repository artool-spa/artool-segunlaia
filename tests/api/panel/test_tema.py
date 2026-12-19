"""El tema del panel (claro u oscuro; sin elección, el del dispositivo): la lógica y la forma del código.

Dos cosas se miran aquí sin navegador:

* el script de `index.html` EJECUTADO (`tema_script_arnes.mjs`): qué tema
  resuelve, qué recuerda, qué hace cuando el almacenamiento falla o cuando el
  sistema cambia mientras se está en «sistema»;
* la forma del código: una sola paleta oscura, el script antes de la hoja de
  estilos y sin `defer`, el selector con nombre accesible y sin texto.

Lo que depende de la cascada (colores que ganan, sin parpadeo, foco visible,
teléfono, logos) se mira en Chrome en `test_tema_pintado.py`.

**Distinguir «no pasó nada» de «no pude mirar»:** sin `node` el salto lo dice,
y `PANEL_TEMA=exigir` lo convierte en fallo.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[3]
ESTATICOS = RAIZ / "segunlaia/api/panel/static"
INDEX = ESTATICOS / "index.html"
CSS = ESTATICOS / "styles.css"
APP = ESTATICOS / "app.js"
ARNES = Path(__file__).parent / "tema_script_arnes.mjs"
EXIGIR = os.environ.get("PANEL_TEMA") == "exigir"


@pytest.fixture(scope="module")
def corrida() -> dict:
    if not shutil.which("node"):
        msg = "No se pudo MIRAR el script del tema: falta `node` en el PATH."
        if EXIGIR:
            pytest.fail(msg)
        pytest.skip(msg)
    p = subprocess.run(["node", str(ARNES), str(INDEX)], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr[-2000:]
    return json.loads(p.stdout)


# ── La lógica del script ──────────────────────────────────────────────────


class TestResolucionDelTema:
    def test_sin_nada_guardado_sigue_al_sistema(self, corrida):
        assert corrida["nada_claro"] == ["claro", None]
        assert corrida["nada_oscuro"] == ["oscuro", None]

    def test_lo_guardado_manda_sobre_el_sistema(self, corrida):
        assert corrida["guardado_oscuro_sistema_claro"] == ["oscuro", "oscuro"]
        assert corrida["guardado_claro_sistema_oscuro"] == ["claro", "claro"]

    def test_un_valor_guardado_que_no_es_un_estado_se_ignora(self, corrida):
        assert corrida["guardado_basura"] == ["oscuro", None]   # el dispositivo en oscuro

    def test_el_sistema_de_antes_guardado_cuenta_como_sin_eleccion(self, corrida):
        """Quien eligió el tercer modo que tenía el panel sigue al dispositivo, también en vivo."""
        assert corrida["heredado_sistema"] == [["oscuro", None], ["claro", None]]

    def test_sin_matchmedia_se_ve_claro(self, corrida):
        assert corrida["sin_matchmedia"] == ["claro", None]

    def test_dos_estados_como_en_la_portada(self, corrida):
        assert corrida["estados"] == ["claro", "oscuro"]


class TestAlmacenamientoQueFalla:
    def test_si_leer_falla_sigue_al_dispositivo(self, corrida):
        assert corrida["sin_almacenamiento"] == ["oscuro", None]

    def test_si_escribir_falla_igual_se_aplica_la_eleccion(self, corrida):
        assert corrida["sin_almacenamiento_elige"] == ["claro", "claro", "claro"]
        assert corrida["escritura_falla_aplica"] == ["oscuro", "oscuro"]


class TestSeguirAlSistemaEnVivo:
    def test_sin_eleccion_el_cambio_del_dispositivo_se_sigue(self, corrida):
        assert corrida["en_vivo_en_sistema"] == ["oscuro", "claro"]

    def test_con_el_tema_forzado_el_sistema_no_manda(self, corrida):
        assert corrida["en_vivo_forzado_no_cambia"] == ["claro"]

    def test_sistema_ya_no_es_una_eleccion(self, corrida):
        assert corrida["en_vivo_sistema_no_es_eleccion"] == ["claro", "claro"]


class TestEleccion:
    def test_se_recuerda_con_la_clave_y_los_valores_de_la_portada(self, corrida):
        a, b = corrida["persistencia"]
        assert a == ["oscuro", "oscuro"]
        assert b == ["claro", "claro"]


    def test_un_estado_inventado_no_cambia_nada_ni_escribe(self, corrida):
        assert corrida["invalido_ignorado"] == ["claro", None, 0]

    def test_avisa_a_la_pantalla_cada_vez_que_aplica(self, corrida):
        antes, despues, ultimo = corrida["evento"]
        assert (antes, despues, ultimo) == (1, 2, "tema-panel")

    def test_otra_pestana_que_cambia_la_eleccion_se_sigue(self, corrida):
        assert corrida["otra_pestana"] == ["oscuro", "oscuro"]
        assert corrida["otra_pestana_borra"] == ["claro", None]
        assert corrida["otra_clave_ignorada"] == ["claro"]

    def test_otra_clave_no_pisa_una_eleccion_que_no_se_pudo_guardar(self, corrida):
        assert corrida["otra_clave_no_pisa_lo_no_guardado"] == ["oscuro", "oscuro"]


# ── La forma del código ───────────────────────────────────────────────────


def _bloques_de_tokens(css: str, selector: str) -> list[str]:
    """Los cuerpos de los bloques `selector { ... }` (sin llaves anidadas)."""
    return re.findall(re.escape(selector) + r"\s*\{([^{}]*)\}", css)


def _tokens(cuerpo: str) -> set[str]:
    return set(re.findall(r"(--[a-z0-9_-]+)\s*:", cuerpo))


class TestUnaSolaPaletaOscura:
    def test_ya_no_hay_media_query_de_esquema_de_color(self):
        css = CSS.read_text(encoding="utf-8")
        assert "prefers-color-scheme" not in css, (
            "la paleta oscura vive en UN bloque `:root[data-tema=\"oscuro\"]`; "
            "una media query aparte sería una segunda copia que puede divergir")

    def test_hay_exactamente_un_bloque_oscuro(self):
        css = CSS.read_text(encoding="utf-8")
        assert len(_bloques_de_tokens(css, ':root[data-tema="oscuro"]')) == 1
        assert css.count('[data-tema="oscuro"]') == 1

    def test_el_bloque_oscuro_declara_el_modo_oscuro_del_navegador(self):
        css = CSS.read_text(encoding="utf-8")
        (cuerpo,) = _bloques_de_tokens(css, ':root[data-tema="oscuro"]')
        assert re.search(r"color-scheme:\s*dark", cuerpo)

    def test_todo_token_oscuro_existe_en_la_paleta_clara(self):
        css = CSS.read_text(encoding="utf-8")
        claros = set()
        for b in _bloques_de_tokens(css, ":root"):
            claros |= _tokens(b)
        (oscuro,) = _bloques_de_tokens(css, ':root[data-tema="oscuro"]')
        huerfanos = _tokens(oscuro) - claros
        assert not huerfanos, f"tokens oscuros sin su par claro: {sorted(huerfanos)}"

    def test_nada_fuera_del_bloque_oscuro_depende_del_tema(self):
        """El tema no se pregunta en ningún otro sitio de la hoja."""
        css = CSS.read_text(encoding="utf-8")
        assert len(re.findall(r"\[data-tema=", css)) == 1


class TestElScriptNaceAntesDeLaPintura:
    def _head(self) -> str:
        h = INDEX.read_text(encoding="utf-8")
        head = h[h.index("<head>"):h.index("</head>")]
        return re.sub(r"<!--.*?-->", "", head, flags=re.S)   # los comentarios no cuentan

    def test_el_script_va_antes_de_la_hoja_de_estilos(self):
        head = self._head()
        assert head.index("window.temaPanel") < head.index('href="/static/styles.css"')

    def test_es_un_script_clasico_en_linea_sin_defer_ni_async_ni_modulo(self):
        head = self._head()
        aperturas = re.findall(r"<script\b[^>]*>", head)
        assert "<script>" in aperturas, "el script del tema debe ser en línea y sin atributos"
        # El único `<script>` sin `src` es el del tema.
        assert sum(1 for a in aperturas if "src=" not in a) == 1

    def test_es_el_primer_script_del_head(self):
        head = self._head()
        assert head.index("<script>") < head.index("<script src=")

    def test_el_html_solo_nombra_data_tema_para_declarar_el_estado(self):
        assert INDEX.read_text(encoding="utf-8").count('setAttribute("data-tema"') == 1


class TestElSelector:
    def _botones(self) -> list[str]:
        h = INDEX.read_text(encoding="utf-8")
        caja = re.search(r'<div class="tema"[^>]*>(.*?)</div>', h, re.S)
        assert caja, "no está el selector de tema en la cabecera"
        return re.findall(r"<button\b[^>]*>.*?</button>", caja.group(1), re.S)

    def test_hay_dos_botones_claro_y_oscuro_como_en_la_portada(self):
        ops = [re.search(r'data-tema-op="(\w+)"', b).group(1) for b in self._botones()]
        assert ops == ["claro", "oscuro"]

    def test_cada_boton_tiene_nombre_accesible_y_ningun_texto_visible(self):
        for b in self._botones():
            assert re.search(r'aria-label="[^"]{4,}"', b), b
            assert re.search(r'title="[^"]{4,}"', b), b
            cuerpo = re.sub(r"<[^>]+>", "", re.search(r">(.*)</button>", b, re.S).group(1)).strip()
            assert cuerpo == "", f"el botón no lleva texto visible: {cuerpo!r}"
            assert 'type="button"' in b

    def test_los_nombres_estan_en_espanol_neutro_sin_voseo(self):
        for b in self._botones():
            nombre = re.search(r'aria-label="([^"]+)"', b).group(1)
            assert not re.search(r"\b(elegí|elegís|usá|cambiá|vos)\b", nombre, re.I)
            assert nombre.startswith("Tema")

    def test_el_grupo_tiene_nombre(self):
        h = INDEX.read_text(encoding="utf-8")
        assert re.search(r'<div class="tema"[^>]*role="group"[^>]*aria-label="[^"]+"', h)

    def test_el_foco_con_teclado_no_se_quita(self):
        css = CSS.read_text(encoding="utf-8")
        assert re.search(r"\.tema-op:focus-visible\s*\{[^}]*outline:\s*2px solid", css)
        assert not re.search(r"\.tema-op[^{]*\{[^}]*outline:\s*(none|0)\b", css)

    def test_app_conecta_el_selector_al_arrancar(self):
        js = APP.read_text(encoding="utf-8")
        assert "function montarTema()" in js
        assert re.search(r"montarSalir\(\);\s*montarTema\(\);", js)
        assert 'document.addEventListener("tema-panel"' in js
        assert "tema.elegir(" in js

    def test_app_no_decide_el_tema_por_su_cuenta(self):
        """La lógica es una sola, la del script de `index.html`."""
        js = APP.read_text(encoding="utf-8")
        assert "localStorage" not in js.split("function montarTema()")[1].split("/* ── Utilidades")[0]
        assert "prefers-color-scheme" not in js
