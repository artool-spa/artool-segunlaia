"""Mutación de los arreglos de desbordes en el teléfono.

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_desbordes_movil.py
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_desbordes_movil.py --seco
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_desbordes_movil.py --solo 3

Aplica cada mutante sobre el archivo real, corre `test_desbordes_movil.py`
(que LANZA Chrome por su arnés, que lo cierra siempre) y restaura el archivo
SIEMPRE (`try/finally`). `--seco` solo comprueba que cada texto original
aparece EXACTAMENTE una vez, sin tocar nada ni correr tests; `--solo N`
aplica uno. Modifica el árbol: no correr en un checkout compartido.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
P = "segunlaia/api/panel/static/"
CSS, JS, APP = P + "rubros.css", P + "rubros.js", P + "app.js"
TESTS = ["tests/api/panel/test_desbordes_movil.py"]

MUTANTES = [
    ("flotante: el puesto no pasa de línea", CSS,
     "  .cg-flota .cg-foco-puesto dd { max-width: 100%; white-space: normal; }\n", ""),
    ("flotante: «Sin menciones» con la letra del puesto", CSS,
     "  .cg-flota .cg-foco-n.cg-foco-sin { display: block;", "  .cg-flota .cg-foco-n.cg-foco-nada { display: block;"),
    ("flotante: «Sin menciones» sin su clase", JS,
     'el("span", "cg-foco-n cg-foco-sin", "Sin menciones")', 'el("span", "cg-foco-n", "Sin menciones")'),
    ("flotante: el nombre de la columna sin guion opcional", JS,
     "const partible = (txt) => PARTES[txt] || txt;", "const partible = (txt) => txt;"),
    ("flotante: el nombre de la columna no pasa de línea", CSS,
     "align-self: end; max-width: 100%; white-space: normal;", "align-self: end; max-width: 100%; white-space: nowrap;"),
    ("flotante: sin filas compartidas", CSS,
     "  .cg-flota .cg-foco-puesto { grid-row: span 3; grid-template-rows: subgrid; }\n", ""),
    ("flotante: «de las N» en la misma línea del puesto", CSS,
     "  .cg-flota .cg-foco-de { display: block; margin-top: 3px; line-height: 1.25; }\n", ""),
    ("ficha: el puesto sin menciones no se encoge", CSS,
     ":has(> .cg-sin-puesto) { flex: 1.6 1 0; min-width: 0; }", ":has(> .cg-sin-puesto) { min-width: 0; }"),
    ("ficha: sin la clase del caso sin puesto", APP,
     'nodo("div", "f-puesto cg-sin-puesto",', 'nodo("div", "f-puesto",'),
    ("ficha: la frase en una sola línea", CSS,
     "line-height: 1.35; color: rgba(255,255,255,.72); white-space: normal; }",
     "line-height: 1.35; color: rgba(255,255,255,.72); white-space: nowrap; }"),
    ("oficiales: la fila de cada marca no pasa de línea", CSS,
     ".ficha .ofi-marca { flex-wrap: wrap; row-gap: 2px; }\n", ""),
    ("poca altura: la cabecera sigue pegada", CSS,
     "@media (min-width: 621px) and (max-height: 500px) {\n  .cabecera { position: relative; }\n",
     "@media (min-width: 621px) and (max-height: 500px) {\n"),
    ("poca altura: «Volver» y la barra de la ficha siguen pegados", CSS,
     "  .cg-des-ancla, .cg-volver-ficha, .ficha .cg-ancla { position: relative; top: auto; }\n", ""),
    ("poca altura: el resumen sigue pegado abajo", CSS,
     "  .cg-flota { position: relative; bottom: auto; }\n", ""),
    ("poca altura: también con altura normal", CSS,
     "@media (min-width: 621px) and (max-height: 500px) {", "@media (min-width: 621px) {"),
    ("poca altura: también en el teléfono en vertical", CSS,
     "@media (min-width: 621px) and (max-height: 500px) {", "@media (max-height: 500px), (max-width: 620px) {"),
    ("medidor: no reconoce sin menciones", APP,
     "const sinMencionesEn = (x) => !!(x && x.posicion && x.posicion.sin_menciones);", "const sinMencionesEn = (x) => false;"),
    ("medidor: la frase del cero sigue", APP,
     'x.frase && !sinM ? nodo("p", "frase", x.frase) : null,', 'x.frase ? nodo("p", "frase", x.frase) : null,'),
    ("medidor: por plataforma sigue en cero", APP,
     "const sups = sinM ? x.superficies.map((s) => ({ ...s, puntaje: null, sin_menciones: true })) : x.superficies;",
     "const sups = x.superficies;"),
    ("medidor: la comparada sin menciones conserva su cero", APP,
     'const sinM = clave !== "vis" && sinMencionesEn(x);', "const sinM = false;"),
    ("medidor: la comparación dice «no tiene datos»", APP,
     "const sinM = faltaA ? !!(posA && posA.sin_menciones) : !!otra.sinMenciones;", "const sinM = false;"),
    ("medidor: «Sin menciones» con la letra del número", APP,
     'nodo("span", sinDato && texto && texto !== "—" ? "n n-texto" : "n", texto);', 'nodo("span", "n", texto);'),
    ("medidor: «pts» bajo «Sin menciones»", APP,
     'conTexto ? null : nodo("span", "escala", escalaDe(signo)));', 'nodo("span", "escala", escalaDe(signo)));'),
]


def main() -> int:
    seco = "--seco" in sys.argv
    solo = int(sys.argv[sys.argv.index("--solo") + 1]) if "--solo" in sys.argv else None
    malos = 0
    for i, (nombre, ruta, viejo, nuevo) in enumerate(MUTANTES, 1):
        if solo and i != solo:
            continue
        f = RAIZ / ruta
        original = f.read_text(encoding="utf-8")
        veces = original.count(viejo)
        if veces != 1:
            print(f"{i:2} ✗ {nombre}: el texto original aparece {veces} veces")
            malos += 1
            continue
        if seco:
            print(f"{i:2} · {nombre}")
            continue
        try:
            f.write_text(original.replace(viejo, nuevo), encoding="utf-8")
            r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", *TESTS],
                               cwd=RAIZ, capture_output=True, text=True, env={**os.environ, "PANEL_RUBROS": "exigir"})
        finally:
            f.write_text(original, encoding="utf-8")
        cayo = [ln for ln in r.stdout.splitlines() if ln.startswith("FAILED")]
        estado = "muere" if r.returncode else "VIVE"
        malos += r.returncode == 0
        print(f"{i:2} {estado}: {nombre}" + (f" → {cayo[0][:160]}" if cayo else ""))
    return 1 if malos else 0


if __name__ == "__main__":
    sys.exit(main())
