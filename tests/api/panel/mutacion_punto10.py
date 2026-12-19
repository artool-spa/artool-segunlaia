"""Mutación del punto 10 de la réplica: la entrada de los medidores, el índice
alineado por franjas y la cabecera negra de cada tarjeta.

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_punto10.py
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_punto10.py --contar

Aplica cada mutante, corre `test_rubros_pintados.py` en Chrome
(`PANEL_RUBROS=exigir`) y restaura el archivo SIEMPRE. Modifica el árbol: al
terminar, `git status` limpio.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
JS = "segunlaia/api/panel/static/app.js"
CSS = "segunlaia/api/panel/static/rubros.css"
PANTALLA = ["tests/api/panel/test_rubros_pintados.py"]

MUTANTES = [
    ("entrada: la ficha no la pide", JS,
     "  vigilarEntradaDeMedidores(raiz);\n", "", PANTALLA),
    ("entrada: también con movimiento reducido (los dos cortes)", JS, None,
     lambda t: t.replace("  if (SIN_MOVIMIENTO() || typeof m.animate !== \"function\") return;", "  if (typeof m.animate !== \"function\") return;")
               .replace("  if (SIN_MOVIMIENTO() || !raiz || typeof raiz.querySelectorAll !== \"function\") return;", "  if (!raiz || typeof raiz.querySelectorAll !== \"function\") return;"),
     PANTALLA),
    ("entrada: la diferencia no entra", JS,
     "  if (dif && typeof dif.animate === \"function\") {", "  if (false) {", PANTALLA),
    ("índice: el puesto sigue el orden de la tarjeta", JS,
     "  if (c.contains(\"f-puesto\")) return { z: Z.puesto, fija: true };", "  if (c.contains(\"f-puesto\")) return { z: Math.max(actual, Z.contexto) };", PANTALLA),
    ("índice: sin la clase que alinea", JS,
     'nodo("div", "indice cg-alineado",', 'nodo("div", "indice",', PANTALLA),
    ("índice: la instrucción cae con el medidor", JS,
     "  if (c.contains(\"cg-instruccion\")) return { z: Z.instr };", "  if (c.contains(\"cg-instruccion\")) return { z: Z.medidor };", PANTALLA),
    ("cabecera negra: sin fondo oscuro", CSS,
     "  background: var(--cg-noche, #0c0c0c); margin-left: -20px; margin-right: -20px; padding-left: 20px; padding-right: 20px;",
     "  margin-left: -20px; margin-right: -20px; padding-left: 20px; padding-right: 20px;", PANTALLA),
    ("cabecera negra: título oscuro", CSS,
     ".ficha .indice .card > .cg-zona-cab h3 { color: #ffffff; }", "", PANTALLA),
]


def _correr(tests):
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rA", *tests],
        cwd=RAIZ, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(RAIZ), "PYTHONDONTWRITEBYTECODE": "1", "PANEL_PINTURA": "exigir", "PANEL_RUBROS": "exigir"})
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
