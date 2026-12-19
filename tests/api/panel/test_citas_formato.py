"""Las citas de las IA, legibles: `static/citas.js` ejecutado con node.

Una cita es un tramo de la respuesta de una IA y trae su markdown, sus escapes
y, en Google AI Mode, las marcas `[Highlight start]`. `tramosDeCita` la deja
como la debe ver el lector: tramos de texto plano con negrita y cursiva como
banderas. Los ejemplos de arriba salen de capturas de pantalla del panel.

El back-office usa el mismo archivo, byte a byte (`41-citas.js`).

Sin `node` se salta diciendo por qué; `PANEL_FRONT_EJECUTADO=exigir` lo vuelve
fallo (el mismo interruptor que `test_front_ejecutado.py`).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[3]
CITAS = RAIZ / "segunlaia/api/panel/static/citas.js"
ARNES = Path(__file__).parent / "citas_formato_arnes.mjs"
EXIGIR = os.environ.get("PANEL_FRONT_EJECUTADO") == "exigir"

N, B, I, BI = "", "b", "i", "bi"

#: (nombre, texto crudo, tramos esperados como (texto, formato)).
CASOS = [
    # ── Los ejemplos reales ──
    ("ai_mode_destacado_escapado",
     "Aerovías DAP \\(Desarrollo Aéreo Patagónico\\) \\[Highlight start\\] es una emblemática "
     "aerolínea privada chilena \\[Highlight end\\] , fundada en 1980…",
     [("Aerovías DAP (Desarrollo Aéreo Patagónico) es una emblemática aerolínea privada chilena, "
       "fundada en 1980…", N)]),
    ("chatgpt_cita_entera_en_negrita",
     "**Lipigas es una empresa chilena de energía…**",
     [("Lipigas es una empresa chilena de energía…", N)]),
    ("gemini_negrita_y_cursiva",
     "**Lipigas** (formalmente parte de *Empresas Lipiandes S.A.*) es…",
     [("Lipigas", B), (" (formalmente parte de ", N), ("Empresas Lipiandes S.A.", I), (") es…", N)]),
    ("atributo_negrita_interna",
     "La principal fortaleza de Lipigas en Chile es **su red de distribución nacional**.",
     [("La principal fortaleza de Lipigas en Chile es ", N), ("su red de distribución nacional", B), (".", N)]),
    # ── Marcas de destacado ──
    ("destacado_sin_escapes",
     "Lo dice [Highlight start] la prensa [Highlight end] , según Escondida.",
     [("Lo dice la prensa, según Escondida.", N)]),
    ("destacado_doble_escape",
     "BHP \\\\[Highlight start\\\\] opera Escondida \\\\[Highlight end\\\\] en Chile.",
     [("BHP opera Escondida en Chile.", N)]),
    ("destacado_al_inicio_y_al_final",
     "[Highlight start] Entel es líder [Highlight end]",
     [("Entel es líder", N)]),
    # AI Mode también las entrega en español (603 respuestas de beta-v1-20261119).
    ("destacado_es_ejemplo_real",
     "En este ejemplo inventado, el comercio en línea de Chile lo encabezan \\[Inicio del texto destacado\\] "
     "tiendas grandes, cadenas conocidas y supermercados con "
     "venta en línea \\[Fin del texto destacado\\] . [0] [1]",
     [("En este ejemplo inventado, el comercio en línea de Chile lo encabezan tiendas grandes, "
       "cadenas conocidas y supermercados con venta en línea.", N)]),
    ("destacado_es_sin_escapes_y_en_mayusculas",
     "Lo dice [inicio del texto destacado] la prensa [FIN DEL TEXTO DESTACADO] , según Escondida.",
     [("Lo dice la prensa, según Escondida.", N)]),
    ("destacado_es_al_inicio_y_al_final",
     "\\[Inicio del texto destacado\\] Entel es líder \\[Fin del texto destacado\\]",
     [("Entel es líder", N)]),
    ("destacado_es_en_medio_deja_un_espacio",
     "BHP \\[Inicio del texto destacado\\] opera Escondida \\[Fin del texto destacado\\] en Chile.",
     [("BHP opera Escondida en Chile.", N)]),
    # ── Índices de cita sueltos de AI Mode ──
    ("indices_sueltos_se_quitan",
     "Es el líder del país. [2] [3] [4]", [("Es el líder del país.", N)]),
    ("indice_escapado_se_quita", "Es el líder \\[2\\] del país.", [("Es el líder del país.", N)]),
    ("enlace_con_numero_no_es_indice",
     "el [208](https://www.peugeot.cl/208) de Peugeot", [("el 208 de Peugeot", N)]),
    # ── Escapes ──
    ("escapes_varios",
     "Ley N\\° 19.496 \\- art\\. 3\\* y \\_privado\\_ \\#1 \\[nota\\]",
     [("Ley N\\° 19.496 - art. 3* y _privado_ #1 [nota]", N)]),
    ("escape_doble_de_parentesis", "Banco \\\\(BCI\\\\)", [("Banco (BCI)", N)]),
    ("barra_que_no_escapa_queda", "C:\\Usuarios", [("C:\\Usuarios", N)]),
    # ── Énfasis ──
    ("guion_bajo_doble_es_negrita", "Es __la mayor__ del país", [("Es ", N), ("la mayor", B), (" del país", N)]),
    ("guion_bajo_simple_es_cursiva", "Es _la mayor_ del país", [("Es ", N), ("la mayor", I), (" del país", N)]),
    ("guion_bajo_dentro_de_palabra_no", "el campo brand_id_v2 dice", [("el campo brand_id_v2 dice", N)]),
    # Un `_` pegado a letras por la izquierda no abre, aunque más allá haya uno que podría cerrar.
    ("guion_bajo_que_no_abre_dentro_de_palabra", "escribe a mi_correo_ hoy", [("escribe a mi_correo_ hoy", N)]),
    ("triple_es_negrita_y_cursiva", "Es ***clave*** hoy", [("Es ", N), ("clave", BI), (" hoy", N)]),
    ("cursiva_dentro_de_negrita", "**Lipigas *Chile* SA** opera",
     [("Lipigas ", B), ("Chile", BI), (" SA", B), (" opera", N)]),
    ("cita_entera_en_cursiva", "*Una empresa chilena.*", [("Una empresa chilena.", N)]),
    ("asterisco_de_multiplicacion", "Cuesta 5 * 3 = 15 lucas", [("Cuesta 5 * 3 = 15 lucas", N)]),
    ("guion_bajo_suelto", "antes _ después", [("antes _ después", N)]),
    ("guion_bajo_doble_sin_pareja_queda", "llama a window.__xss y a mi__correo", [("llama a window.__xss y a mi__correo", N)]),
    ("guion_bajo_sin_cierre_queda", "según _Empresas Lipiandes", [("según _Empresas Lipiandes", N)]),
    # ── Cortes a la mitad ──
    ("negrita_sin_cierre", "**Lipigas es la distribuidora…", [("Lipigas es la distribuidora…", N)]),
    ("negrita_sin_apertura", "distribuidora de gas** y más", [("distribuidora de gas y más", N)]),
    ("cursiva_sin_cierre", "según *Empresas Lipiandes", [("según Empresas Lipiandes", N)]),
    ("negrita_cerrada_y_otra_cortada", "**Lipigas** es **la mayor",
     [("Lipigas", B), (" es la mayor", N)]),
    ("asteriscos_al_final_tras_espacio", "red nacional **", [("red nacional", N)]),
    # ── Enlaces, encabezados y viñetas ──
    ("enlace_deja_el_texto", "Ver [su sitio](https://bancochile.cl/personas?a=1) hoy",
     [("Ver su sitio hoy", N)]),
    ("enlace_con_parentesis_en_la_url", "En [Wikipedia](https://es.wikipedia.org/wiki/Lipigas_(empresa)).",
     [("En Wikipedia.", N)]),
    ("enlace_en_negrita", "**[Lipigas](https://lipigas.cl)** lidera",
     [("Lipigas", B), (" lidera", N)]),
    ("encabezado", "## Lipigas en Chile", [("Lipigas en Chile", N)]),
    ("vineta", "- **Cobertura:** todo el país", [("Cobertura:", B), (" todo el país", N)]),
    ("vineta_con_asterisco", "* Cobertura nacional", [("Cobertura nacional", N)]),
    ("lista_numerada", "1. Cobertura nacional", [("Cobertura nacional", N)]),
    ("encabezado_y_negrita_cortada", "## **Lipigas es…", [("Lipigas es…", N)]),
    # ── Bordes ──
    ("vacio", "", []),
    ("nulo", None, []),
    ("texto_sin_markdown", "Banco de Chile es un banco.", [("Banco de Chile es un banco.", N)]),
    # ── Inyección: el texto de una IA es dato no confiable ──
    ("inyeccion_en_negrita", '**<img src=x onerror="alert(1)">** dice',
     [('<img src=x onerror="alert(1)">', B), (" dice", N)]),
    ("inyeccion_script", "<script>alert(1)</script> *hola* mundo",
     [("<script>alert(1)</script> ", N), ("hola", I), (" mundo", N)]),
    ("inyeccion_en_enlace", '[<b onmouseover="x()">aquí</b>](javascript:alert(1))',
     [('<b onmouseover="x()">aquí</b>', N)]),
    ("entidad_html_queda_literal", "AT&amp;T **&lt;b&gt;**", [("AT&amp;T ", N), ("&lt;b&gt;", B)]),
]


def _formato(t: dict) -> str:
    return ("b" if t["b"] else "") + ("i" if t["i"] else "")


@pytest.fixture(scope="module")
def ejecutado() -> dict:
    if not shutil.which("node"):
        msg = "no hay `node` para ejecutar static/citas.js; PANEL_FRONT_EJECUTADO=exigir lo vuelve fallo"
        if EXIGIR:
            pytest.fail(msg)
        pytest.skip(msg)
    entrada = json.dumps([c[1] for c in CASOS])
    proc = subprocess.run(["node", str(ARNES), str(CITAS)], input=entrada, cwd=RAIZ,
                          capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr[-3000:]
    return dict(zip([c[0] for c in CASOS], json.loads(proc.stdout)))


@pytest.mark.parametrize("nombre,crudo,esperado", CASOS, ids=[c[0] for c in CASOS])
def test_tramos_de_la_cita(ejecutado, nombre, crudo, esperado) -> None:
    visto = [(t["t"], _formato(t)) for t in ejecutado[nombre]["tramos"]]
    assert visto == esperado, f"la cita {crudo!r} se ve como {visto!r}"


@pytest.mark.parametrize("nombre,crudo,esperado", CASOS, ids=[c[0] for c in CASOS])
def test_texto_plano_es_la_suma_de_los_tramos(ejecutado, nombre, crudo, esperado) -> None:
    assert ejecutado[nombre]["texto"] == "".join(t for t, _ in esperado)


def test_ninguna_cita_deja_markdown_a_la_vista(ejecutado) -> None:
    """Sobre todos los casos salvo los que tienen el carácter como texto legítimo."""
    legitimos = {"asterisco_de_multiplicacion", "guion_bajo_suelto", "escapes_varios",
                 "guion_bajo_doble_sin_pareja_queda",
                 "barra_que_no_escapa_queda", "guion_bajo_dentro_de_palabra_no",
                 "guion_bajo_que_no_abre_dentro_de_palabra"}
    for nombre, salida in ejecutado.items():
        if nombre in legitimos:
            continue
        for crudo in ("**", "__", "\\(", "\\[", "Highlight", "](", "## "):
            assert crudo not in salida["texto"], f"{nombre}: queda «{crudo}» a la vista: {salida['texto']!r}"


def test_los_nodos_ponen_el_texto_como_texto(ejecutado) -> None:
    """`nodosDeCita` arma `strong`/`em` con `textContent`: un `<img>` del dato
    llega escapado al serializar, nunca como etiqueta."""
    nodos = ejecutado["inyeccion_en_negrita"]["nodos"]
    assert nodos == [{"html": '<strong>&lt;img src=x onerror="alert(1)"></strong>'}, {"texto": " dice"}], nodos
    nodos = ejecutado["triple_es_negrita_y_cursiva"]["nodos"]
    assert nodos == [{"texto": "Es "}, {"html": "<strong><em>clave</em></strong>"}, {"texto": " hoy"}], nodos


def test_el_archivo_no_usa_innerhtml() -> None:
    js = CITAS.read_text(encoding="utf-8")
    codigo = "\n".join(l for l in js.splitlines() if not l.lstrip().startswith(("*", "/*", "//")))
    for prohibido in ("innerHTML", "outerHTML", "insertAdjacentHTML", "DOMParser", "document.write"):
        assert prohibido not in codigo, f"citas.js usa {prohibido}: el texto de una IA no puede volverse HTML"


