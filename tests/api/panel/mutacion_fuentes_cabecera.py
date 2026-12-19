"""Mutación de las fuentes propias y de la cabecera sin corrida, medición ni
veredicto (rediseño de «Según la IA»).

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_fuentes_cabecera.py
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_fuentes_cabecera.py --contar

Aplica cada mutante, corre sus tests en Chrome (`PANEL_*=exigir`) y restaura
el archivo SIEMPRE. Modifica el árbol: al terminar, `git status` limpio.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
CSS = "segunlaia/api/panel/static/rubros.css"
RUBROS = ["tests/api/panel/test_rubros_pintados.py"]
CABECERA = ["tests/api/panel/test_medicion_en_pantalla.py", "tests/api/panel/test_veredicto_en_pantalla.py",
            "tests/api/panel/test_pintura_del_panel.py"]
PANTALLA = [*RUBROS, *CABECERA, "tests/api/panel/test_cookies_navegador.py"]

MUTANTES = [
    ("fuentes: sin @font-face de Outfit", CSS,
     '@font-face { font-family: "Outfit"; font-style: normal; font-weight: 100 900; font-display: swap; src: url("outfit.woff2") format("woff2"); }\n',
     "", RUBROS),
    ("fuentes: Outfit desde un sitio externo", CSS,
     'src: url("outfit.woff2") format("woff2"); }', 'src: url("https://fonts.gstatic.com/s/outfit/v11/outfit.woff2") format("woff2"); }', RUBROS),
    ("fuentes: Rubros vuelve a la letra del sistema", CSS,
     '  --cg-sans: "Outfit", system-ui, -apple-system, "Segoe UI", sans-serif;\n  --cg-serif: "Castoro Titling", Georgia, serif;',
     '  --cg-sans: system-ui, -apple-system, "Segoe UI", sans-serif;\n  --cg-serif: "Castoro Titling", Georgia, serif;', RUBROS),
    ("cabecera: vuelve a pintar corrida, medición y veredicto", CSS,
     ".cabecera .marca-app, .cabecera .migas { display: none; }", ".cabecera .marca-app .punto, .cabecera .marca-app h1, .cabecera .migas { display: none; }", CABECERA),
    ("cabecera: deja de mandar los datos al DOM (no solo de pintarlos)", "segunlaia/api/panel/static/app.js",
     "    pintarMedicion(d.medicion);\n", "", CABECERA),
    ("fuentes: el aviso de cookies no se vuelve a medir al cargar las letras", "segunlaia/api/panel/static/app.js",
     '  document.fonts.addEventListener("loadingdone", () => window.dispatchEvent(new Event("resize")));\n', "",
     ["tests/api/panel/test_cookies_navegador.py"]),
    ("universo: sin el campo vuelve la cifra escrita a mano", "segunlaia/api/panel/static/rubros.js",
     '"rubros")}.`), el("br", "cg-br-desk"), " ");\n    }\n',
     '"rubros")}.`), el("br", "cg-br-desk"), " ");\n    }\n    else h.append("Medimos 437 marcas en 55 rubros.", el("br"));\n', RUBROS),
    ("universo: se acepta un campo a medias", "segunlaia/api/panel/static/rubros.js",
     "if (u && contable(u.marcas) && contable(u.rubros)) {", "if (u && (contable(u.marcas) || contable(u.rubros))) {", RUBROS),
    ("universo: rubros y marcas cruzados", "segunlaia/api/panel/static/rubros.js",
     '`Medimos ${cuenta(u.marcas, "marca", "marcas")}`), el("br", "cg-br-movil"), " ",\n        el("span", "cg-tl", `en ${cuenta(u.rubros, "rubro", "rubros")}.`)',
     '`Medimos ${cuenta(u.rubros, "marca", "marcas")}`), el("br", "cg-br-movil"), " ",\n        el("span", "cg-tl", `en ${cuenta(u.marcas, "rubro", "rubros")}.`)', RUBROS),
    ("recomendación: no lee el nombre del servidor", "segunlaia/api/panel/static/rubros.js",
     "((datos && datos.nombres_de_dimension) || {}).recomendacion || ", "", RUBROS),
]


def _correr(tests):
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rA", *tests],
        cwd=RAIZ, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(RAIZ), "PYTHONDONTWRITEBYTECODE": "1", "PANEL_PINTURA": "exigir", "PANEL_RUBROS": "exigir", "PANEL_MEDICION": "exigir"})
    salida = r.stdout + r.stderr
    return (r.returncode, set(re.findall(r"^(?:FAILED|ERROR) (\S+)", salida, re.M)),
            set(re.findall(r"^PASSED (\S+)", salida, re.M)))


def main(argv):
    solo = {int(x) for x in argv[argv.index("--solo") + 1].split(",")} if "--solo" in argv else None
    if solo is not None and not all(1 <= i <= len(MUTANTES) for i in solo):
        print(f"ID fuera de rango (1…{len(MUTANTES)})")
        return 2
    for nombre, archivo, original, mutado, _t in MUTANTES:
        t = (RAIZ / archivo).read_text(encoding="utf-8")
        n = t.count(original) if original is not None else (1 if mutado(t) != t else 0)
        if n != 1:
            print(f"!! {nombre}: el texto a mutar aparece {n} veces")
            return 2
    if "--contar" in argv or "--seco" in argv:
        print(f"{len(MUTANTES)} mutantes, todos con su texto único. No se escribió nada.")
        return 0
    codigo, fallados, todos = _correr(PANTALLA)
    if codigo != 0:
        print("La suite de base no está verde; no se muta sobre rojo:")
        print("\n".join(sorted(fallados)))
        return 2
    vistos, vivos, muertos = set(), [], []
    for i, (nombre, archivo, original, mutado, tests) in enumerate(MUTANTES, 1):
        if solo is not None and i not in solo:
            continue
        ruta = RAIZ / archivo
        texto = ruta.read_text(encoding="utf-8")
        try:
            nuevo = mutado(texto) if original is None else texto.replace(original, mutado)
            ruta.write_text(nuevo, encoding="utf-8")
            if solo is not None:
                print(f"[{i}] aplicado: el archivo {'cambió' if nuevo != texto else 'NO cambió'}")
            codigo, fallados, _ = _correr(tests)
        finally:
            ruta.write_text(texto, encoding="utf-8")
        if codigo != 0:
            muertos.append(nombre)
            vistos |= fallados
            print(f"muerto  [{i}] {nombre}  ({len(fallados)} en rojo: {', '.join(sorted(f.split('::')[-1] for f in fallados)[:4])})", flush=True)
        else:
            vivos.append(nombre)
            print(f"VIVO    [{i}] {nombre}", flush=True)
    if solo is not None:
        return 1 if vivos else 0
    print(f"\nmutantes: {len(muertos)} muertos de {len(MUTANTES)}; vivos: {len(vivos)}")
    print(f"tests: {len(todos)} en total; vistos fallar {len(todos & vistos)}")
    nunca = sorted(t.split("::", 1)[-1] for t in todos - vistos)
    if nunca:
        print("nunca vistos fallar (guardas, no prueba):\n  " + "\n  ".join(nunca))
    return 1 if vivos else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
