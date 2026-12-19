"""Mutación de la lógica del tema (script de `index.html`, selector de `app.js`,
bloque oscuro y foco de `styles.css`).

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_tema.py
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_tema.py --solo 3
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_tema.py --seco

Aplica cada mutante, corre `test_tema.py` y `test_tema_pintado.py` (con Chrome:
`PANEL_TEMA=exigir`, para que «no pude mirar» no cuente como muerto) y
restaura el archivo SIEMPRE. Un mutante cuyo texto original no aparece
EXACTAMENTE una vez aborta la corrida; `--solo ID` confirma que se aplicó.
Modifica el árbol: no correr en un checkout compartido.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
HTML = "segunlaia/api/panel/static/index.html"
CSS = "segunlaia/api/panel/static/styles.css"
JS = "segunlaia/api/panel/static/app.js"
RUB = "segunlaia/api/panel/static/rubros.css"
TESTS = ["tests/api/panel/test_tema.py", "tests/api/panel/test_tema_pintado.py"]

ENLACE = '<link rel="stylesheet" href="/static/styles.css">\n'


def _script_despues_de_la_hoja(t: str) -> str:
    """Mueve el script del tema detrás de la hoja de estilos."""
    a = t.index("<script>\n(function () {")
    b = t.index("</script>\n", a) + len("</script>\n")
    bloque = t[a:b]
    t = t[:a] + t[b:]
    return t.replace(ENLACE, ENLACE + bloque, 1)


# (nombre, archivo, original, mutado) — `original` con texto único; o `original=None`
# y `mutado` callable(texto) -> texto.
MUTANTES = [
    ("resolver: sin elección no mira al dispositivo", HTML,
     'return consulta && consulta.matches ? "oscuro" : "claro";', 'return "claro";'),
    ("resolver: el dispositivo se lee al revés", HTML,
     'consulta.matches ? "oscuro" : "claro"', 'consulta.matches ? "claro" : "oscuro"'),
    ("resolver: lo elegido no manda sobre el dispositivo", HTML,
     'if (elegido) return elegido;', 'if (false) return elegido;'),
    ("guardado: acepta cualquier valor (el «sistema» de antes cuenta como elección)", HTML,
     'return ESTADOS.indexOf(v) >= 0 ? v : null;', 'return v || null;'),
    ("guardado: si falla leer, claro y no el dispositivo", HTML,
     '} catch (e) { return null; }', '} catch (e) { return "claro"; }'),
    ("estados: vuelve el tercer modo", HTML,
     'var ESTADOS = ["claro", "oscuro"];', 'var ESTADOS = ["sistema", "claro", "oscuro"];'),
    ("elegir: no recuerda la elección", HTML,
     'try { window.localStorage.setItem(CLAVE, nuevo); }', 'try { void 0; }'),
    ("elegir: guarda con otra clave que la portada", HTML,
     'var CLAVE = "panel-tema";', 'var CLAVE = "tema-panel";'),
    ("elegir: acepta un estado inventado", HTML,
     'if (ESTADOS.indexOf(nuevo) < 0) return;\n', ''),
    ("elegir: no aplica el tema", HTML,
     '/* no se recuerda, pero se aplica */ }\n    aplicar();', '/* no se recuerda, pero se aplica */ }'),
    ("elegir: si escribir falla, revienta", HTML,
     '} catch (e) { /* no se recuerda, pero se aplica */ }', '} finally { /* sin captura */ }'),
    ("en vivo: el cambio del dispositivo se ignora", HTML,
     'function alCambiarElSistema() { if (!elegido) aplicar(); }', 'function alCambiarElSistema() { }'),
    ("en vivo: no se escucha al dispositivo", HTML,
     'consulta.addEventListener("change", alCambiarElSistema);', 'void 0;'),
    ("en vivo: el cambio del dispositivo pisa lo elegido", HTML,
     'function alCambiarElSistema() { if (!elegido) aplicar(); }',
     'function alCambiarElSistema() { elegido = null; aplicar(); }'),
    ("aplicar: no avisa a la pantalla", HTML,
     'try { document.dispatchEvent(new CustomEvent("tema-panel")); } catch (e) { /* sin evento */ }',
     ''),
    ("otra pestaña: se ignora el cambio", HTML,
     'if (e.key === CLAVE || e.key === null) {', 'if (false) {'),
    ("otra pestaña: reacciona a cualquier clave", HTML,
     'if (e.key === CLAVE || e.key === null) {', 'if (true) {'),
    ("arranque: no se aplica el tema al cargar", HTML,
     '  aplicar();\n})();', '})();'),
    ("arranque: el tema se pone después de la hoja de estilos", HTML, None, _script_despues_de_la_hoja),
    ("arranque: se espera a DOMContentLoaded", HTML,
     '  aplicar();\n})();',
     '  document.addEventListener("DOMContentLoaded", aplicar);\n})();'),
    ("selector: vuelve el botón del sistema", HTML,
     '  <div class="tema" id="tema" role="group" aria-label="Tema de la pantalla">\n',
     '  <div class="tema" id="tema" role="group" aria-label="Tema de la pantalla">\n'
     '    <button type="button" class="tema-op" data-tema-op="sistema" aria-label="Tema del sistema" title="Tema del sistema" aria-pressed="false"></button>\n'),
    ("css: el bloque oscuro es el del tema claro", CSS,
     ':root[data-tema="oscuro"] {', ':root[data-tema="claro"] {'),
    ("css: el bloque oscuro no declara color-scheme", CSS,
     '  color-scheme: dark;\n}\n', '}\n'),
    ("css: se quita el foco visible del selector", CSS,
     '.tema-op:focus-visible { outline: 2px solid #8c8c8c;', '.tema-op:focus-visible { outline: none;'),
    ("css: sin píldora bajo el tema elegido", CSS,
     '.tema::before {\n  content: "";', '.tema::before {\n  content: none;'),
    ("css: la píldora no se mueve en oscuro", RUB,
     ':root[data-tema="oscuro"] .tema::before { transform: translateX(38px); background: #ececec; }',
     ':root[data-tema="oscuro"] .tema::before { background: #ececec; }'),
    ("pantalla: el clic no elige", JS,
     'b.addEventListener("click", () => tema.elegir(b.dataset.temaOp));',
     'b.addEventListener("click", () => {});'),
    ("pantalla: no se marca el elegido al cambiar", JS,
     'document.addEventListener("tema-panel", marcar);', ''),
    ("pantalla: se marca el contrario", JS,
     'String(b.dataset.temaOp === tema.resuelto())', 'String(b.dataset.temaOp !== tema.resuelto())'),
    ("pantalla: sin elección no se marca ninguno", JS,
     'String(b.dataset.temaOp === tema.resuelto())', 'String(b.dataset.temaOp === tema.estado())'),
    ("pantalla: no se monta el selector", JS,
     '  montarSalir();\n  montarTema();\n', '  montarSalir();\n'),
    ("pantalla: la marca inicial no se pinta", JS,
     '  document.addEventListener("tema-panel", repintarLogos);\n  marcar();\n',
     '  document.addEventListener("tema-panel", repintarLogos);\n'),
]


def _aplicar(t: str, original, mutado) -> str:
    return mutado(t) if original is None else t.replace(original, mutado)


def _correr(tests):
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rA", *tests],
        cwd=RAIZ, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(RAIZ), "PYTHONDONTWRITEBYTECODE": "1", "PANEL_TEMA": "exigir"})
    salida = r.stdout + r.stderr
    return (r.returncode, set(re.findall(r"^(?:FAILED|ERROR) (\S+)", salida, re.M)),
            set(re.findall(r"^PASSED (\S+)", salida, re.M)))


def main(argv):
    solo = None
    if "--solo" in argv:
        solo = int(argv[argv.index("--solo") + 1])
        if not 1 <= solo <= len(MUTANTES):
            print(f"ID fuera de rango (1…{len(MUTANTES)})")
            return 2
    for nombre, archivo, original, mutado in MUTANTES:
        texto = (RAIZ / archivo).read_text(encoding="utf-8")
        n = texto.count(original) if original is not None else (1 if _aplicar(texto, None, mutado) != texto else 0)
        if n != 1:
            print(f"!! {nombre}: el texto a mutar aparece {n} veces")
            return 2
    if "--seco" in argv:
        print(f"{len(MUTANTES)} mutantes, todos con su texto único.")
        return 0
    codigo, fallados, todos = _correr(TESTS)
    if codigo != 0:
        print("La suite de base no está verde; no se muta sobre rojo:")
        print("\n".join(sorted(fallados)))
        return 2
    vistos, vivos, muertos = set(), [], []
    for i, (nombre, archivo, original, mutado) in enumerate(MUTANTES, 1):
        if solo is not None and i != solo:
            continue
        ruta = RAIZ / archivo
        texto = ruta.read_text(encoding="utf-8")
        try:
            nuevo = _aplicar(texto, original, mutado)
            ruta.write_text(nuevo, encoding="utf-8")
            if solo is not None:
                print(f"[{i}] aplicado: el archivo {'cambió' if nuevo != texto else 'NO cambió'}")
            codigo, fallados, _ = _correr(TESTS)
        finally:
            ruta.write_text(texto, encoding="utf-8")
        if codigo != 0:
            muertos.append(nombre)
            vistos |= fallados
            print(f"muerto  [{i}] {nombre}  ({len(fallados)} tests en rojo)", flush=True)
        else:
            vivos.append(nombre)
            print(f"VIVO    [{i}] {nombre}", flush=True)
    if solo is not None:
        return 1 if vivos else 0
    print(f"\nmutantes: {len(muertos)} muertos de {len(MUTANTES)}; vivos: {len(vivos)}")
    print(f"tests: {len(todos)} en total; vistos fallar {len(todos & vistos)}")
    return 1 if vivos else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
