"""Mutación del front de «Atributos y defectos» (puntos apilados).

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_atributos_puntos.py
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_atributos_puntos.py --solo 7
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_atributos_puntos.py --seco

Aplica cada mutante sobre `app.js` (`seccionAtributos`) o `rubros.css`, corre `test_front_ejecutado.py` (que ejecuta el
front con node) y, en los mutantes de CSS, los tests con Chromium de `test_responsivo_pintado.py` (hay que tener Chrome:
cierra su navegador siempre). Restaura el archivo SIEMPRE. Un mutante cuyo texto original no aparece EXACTAMENTE una vez
aborta la corrida. Modifica el árbol: no correr en un checkout compartido.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
APPJS = "segunlaia/api/panel/static/app.js"
CSS = "segunlaia/api/panel/static/rubros.css"
TESTS = ["tests/api/panel/test_front_ejecutado.py"]
CHROMIUM = ["tests/api/panel/test_responsivo_pintado.py", "-k", "puntos or cita_de_un_punto or x_y_escape"]

MUTANTES = [
    ("orden: por neto y no por total de respuestas", APPJS,
     "(total(b) - total(a)) || (b.n - a.n) ||", "(b.n - a.n) ||"),
    ("lados: el izquierdo pinta los verdes", APPJS,
     'lado("izq", dMenos, menos.length)', 'lado("izq", dMas, mas.length)'),
    ("lados: el número del derecho cuenta los rojos", APPJS,
     'lado("der", dMas, mas.length)', 'lado("der", dMas, menos.length)'),
    ("lados: el número del izquierdo cuenta los verdes", APPJS,
     'lado("izq", dMenos, menos.length)', 'lado("izq", dMenos, mas.length)'),
    ("selección: ningún punto queda pulsado", APPJS,
     'todos.forEach((t) => t.setAttribute("aria-pressed", String(t === boton)));',
     'todos.forEach((t) => t.setAttribute("aria-pressed", "false"));'),
    ("selección: se acumulan los puntos pulsados", APPJS,
     'String(t === boton)', 'String(t === boton || t.getAttribute("aria-pressed") === "true")'),
    ("detalle: la cita es la de ejemplo del tema y no la del punto", APPJS,
     "      citaDeFicha(r.cita), x_);", "      citaDeFicha(x.cita), x_);"),
    ("detalle: el chip invierte lo destaca y lo critica", APPJS,
     'r.signo === "+" ? "Lo destaca" : "Lo critica"', 'r.signo === "+" ? "Lo critica" : "Lo destaca"'),
    ("teclado: ninguna fila tiene parada de tab", APPJS,
     "    if (visuales.length) visuales[0].tabIndex = 0;\n", ""),
    ("teclado: tras un clic la parada de tab no se mueve", APPJS,
     'visuales.forEach((b) => b.addEventListener("click", () => { visuales.forEach((t) => { t.tabIndex = -1; }); b.tabIndex = 0; }));\n', ""),
    ("teclado: la flecha izquierda avanza", APPJS, "ArrowLeft: -1", "ArrowLeft: 1"),
    ("teclado: la flecha derecha retrocede", APPJS, "ArrowRight: 1", "ArrowRight: -1"),
    ("teclado: sin tope en los extremos", APPJS,
     "Math.max(0, Math.min(visuales.length - 1, i + paso))", "i + paso"),
    ("teclado: Home va al segundo punto", APPJS, 'e.key === "Home" ? 0', 'e.key === "Home" ? 1'),
    ("teclado: End no va al último", APPJS, 'e.key === "End" ? visuales.length - 1', 'e.key === "End" ? 0'),
    ("teclado: las flechas desplazan la página", APPJS, "        e.preventDefault();\n        visuales.forEach", "        visuales.forEach"),
    ("accesibilidad: la etiqueta del punto invierte critica y destaca", APPJS,
     'r.signo === "+" ? "lo destaca" : "lo critica"} ${r.superficie}', 'r.signo === "+" ? "lo critica" : "lo destaca"} ${r.superficie}'),
    ("accesibilidad: la etiqueta del punto sin la superficie", APPJS, "} ${r.superficie}, ${r.cita", "}, ${r.cita"),
    ("accesibilidad: la etiqueta del punto no dice si tiene fuente", APPJS,
     'r.cita && r.cita.con_fuente ? "con fuente citada" : "sin fuente citada"', '"con fuente citada"'),
    ("accesibilidad: el grupo no dice cuántas lo critican", APPJS,
     '`${nombre}: ${menos.length} lo critican y ${mas.length} lo destacan`', '`${nombre}`'),
    ("cabeceras: Defectos y Fortalezas cambian de lado", APPJS,
     'nodo("span", "izq", `${MENOS} Defectos`), nodo("span"), nodo("span", "der", "Fortalezas +")',
     'nodo("span", "izq", "Fortalezas +"), nodo("span"), nodo("span", "der", `${MENOS} Defectos`)'),
    ("estado inicial: la cita arranca visible", APPJS, "  detalle.hidden = true;\n  const instruccion", "  const instruccion"),
    ("estado inicial: la cita no aparece al elegir un punto", APPJS, "    detalle.hidden = false;\n", ""),
    ("estado inicial: la indicación no está", APPJS, "    instruccion,\n    nodo(\"div\", \"cq-bal cq-pt-bal\"", "    nodo(\"div\", \"cq-bal cq-pt-bal\""),
    ("estado inicial: la indicación no se oculta al elegir un punto", APPJS, "    instruccion.hidden = true;\n", ""),
    ("estado inicial: la indicación no reaparece al cerrar la tarjeta", APPJS,
     "    instruccion.hidden = false;   // sin punto elegido, el estado vuelve a ser el inicial\n", ""),
    ("estado inicial: la indicación arranca oculta", APPJS,
     '  const instruccion = nodo("p", "cg-instruccion", "Elige un punto para ver lo que dijo esa respuesta");\n',
     '  const instruccion = nodo("p", "cg-instruccion", "Elige un punto para ver lo que dijo esa respuesta");\n  instruccion.hidden = true;\n'),
    ("estado inicial: la indicación cambia de texto", APPJS, '"Elige un punto para ver lo que dijo esa respuesta"', '"Elige un punto"'),
    ("tarjeta: no se enfoca al abrirse en el teléfono", APPJS, "    if (movil()) tarjeta.focus();\n", ""),
    ("tarjeta: se enfoca también en escritorio", APPJS, "    if (movil()) tarjeta.focus();", "    tarjeta.focus();"),
    ("tarjeta: el foco no vuelve al punto al cerrar", APPJS, "    if (ultimo) ultimo.focus();\n", ""),
    ("tarjeta: al cerrar el punto sigue seleccionado", APPJS,
     '    todos.forEach((t) => t.setAttribute("aria-pressed", "false"));\n    detalle.hidden = true;', "    detalle.hidden = true;"),
    ("tarjeta: al cerrar no se oculta", APPJS, "    detalle.hidden = true;\n    instruccion.hidden = false;", "    instruccion.hidden = false;"),
    ("tarjeta: la X no cierra", APPJS, "    x_.onclick = cerrar;\n", ""),
    ("tarjeta: la X sin etiqueta «Cerrar»", APPJS, 'x_.setAttribute("aria-label", "Cerrar");', 'x_.setAttribute("aria-label", "×");'),
    ("tarjeta: Escape cierra también en escritorio", APPJS, 'e.key === "Escape" && !detalle.hidden && movil()', 'e.key === "Escape" && !detalle.hidden'),
    ("tarjeta: Escape no cierra", APPJS, 'e.key === "Escape" && !detalle.hidden && movil()', 'e.key === "Esc" && !detalle.hidden && movil()'),
    ("tarjeta: Escape desplaza la página", APPJS, "{ e.preventDefault(); cerrar(); }", "{ cerrar(); }"),
    ("tarjeta: se cierra con cualquier tecla", APPJS, 'e.key === "Escape" && !detalle.hidden && movil()', '!detalle.hidden && movil()'),
    ("tarjeta (CSS): no flota", CSS, "    position: fixed; z-index: 60; left: 12px;", "    position: static; z-index: 60; left: 12px;", CHROMIUM),
    ("tarjeta (CSS): la X se ve también en escritorio", CSS, ".ficha .cq-det-cerrar { display: none; }\n", "", CHROMIUM),
    ("tarjeta (CSS): la X es diminuta en el teléfono", CSS, "display: grid; place-items: center; width: 40px; height: 40px;", "display: grid; place-items: center; width: 18px; height: 18px;", CHROMIUM),
    ("tarjeta (CSS): la tarjeta se sale de la pantalla", CSS, "left: 12px; right: 12px; bottom: 12px; width: auto;", "left: 12px; right: -40px; bottom: 12px; width: auto;", CHROMIUM),
    ("bajada: la del servidor no se pinta", APPJS,
     'const bajada = f.atributos_y_defectos_bajada || "";', 'const bajada = "";'),
]


def _correr(tests):
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rA", *tests],
        cwd=RAIZ, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(RAIZ), "PYTHONDONTWRITEBYTECODE": "1",
             "PANEL_DIMENSION_VIVA": "", "GOOGLE_APPLICATION_CREDENTIALS": "/nonexistente"})
    salida = r.stdout + r.stderr
    return (r.returncode, set(re.findall(r"^(?:FAILED|ERROR) (\S+)", salida, re.M)),
            set(re.findall(r"^PASSED (\S+)", salida, re.M)))


def main(argv):
    solo_node = "--sin-chromium" in argv
    solo = None
    if "--solo" in argv:
        solo = int(argv[argv.index("--solo") + 1])
        if not 1 <= solo <= len(MUTANTES):
            print(f"ID fuera de rango (1…{len(MUTANTES)})")
            return 2
    for nombre, archivo, original, *_ in MUTANTES:
        n = (RAIZ / archivo).read_text(encoding="utf-8").count(original)
        if n != 1:
            print(f"!! {nombre}: el texto a mutar aparece {n} veces")
            return 2
    if "--seco" in argv:
        print(f"{len(MUTANTES)} mutantes, todos con su texto único.")
        return 0
    codigo, fallados, todos = _correr(TESTS)
    if codigo == 0 and any(len(m) > 4 for m in MUTANTES) and not solo_node:
        c2, f2, t2 = _correr(CHROMIUM)
        codigo, fallados, todos = max(codigo, c2), fallados | f2, todos | t2
    if codigo != 0:
        print("La suite de base no está verde; no se muta sobre rojo:")
        print("\n".join(sorted(fallados)))
        return 2
    vistos, vivos, muertos = set(), [], []
    for i, (nombre, archivo, original, mutado, *mt) in enumerate(MUTANTES, 1):
        if solo is not None and i != solo:
            continue
        ruta = RAIZ / archivo
        texto = ruta.read_text(encoding="utf-8")
        try:
            nuevo = texto.replace(original, mutado)
            ruta.write_text(nuevo, encoding="utf-8")
            if solo is not None:
                veces = nuevo.count(mutado) if mutado else int(nuevo != texto)
                print(f"[{i}] aplicado: el archivo {'cambió' if nuevo != texto else 'NO cambió'}; "
                      f"el texto mutado aparece {veces} veces en {archivo}")
            codigo, fallados, _ = _correr(mt[0] if mt else TESTS)
        finally:
            ruta.write_text(texto, encoding="utf-8")
        if codigo != 0:
            muertos.append(nombre)
            vistos |= fallados
            print(f"muerto  [{i}] {nombre}  ({len(fallados)} tests en rojo)")
        else:
            vivos.append(nombre)
            print(f"VIVO    [{i}] {nombre}")
    if solo is not None:
        return 1 if vivos else 0
    verdes = sorted(todos - vistos)
    print(f"\nmutantes: {len(muertos)} muertos de {len(MUTANTES)}; vivos: {len(vivos)}")
    print(f"tests: {len(todos)} en total; vistos fallar {len(todos & vistos)}; "
          f"nacidos verdes {len(verdes)}")
    for t in verdes:
        print(f"  nacido verde: {t}")
    return 1 if vivos else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
