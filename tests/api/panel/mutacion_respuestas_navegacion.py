"""Mutación de la navegación continua entre plataformas.

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_respuestas_navegacion.py [--solo N | --seco]

Aplica cada mutante, corre `test_respuestas_navegacion.py` y restaura el
archivo SIEMPRE. Modifica el árbol: no correr en un checkout compartido.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from tests.api.panel import mutacion_tema as base  # noqa: E402

RSP = "segunlaia/api/panel/static/respuestas.js"
base.TESTS = ["tests/api/panel/test_respuestas_navegacion.py"]
base.MUTANTES = [
    ("no salta las plataformas vacías", RSP, "if (hayEn(p, ids[j])) return ids[j];", "return ids[j];"),
    ("el paso se ignora (siempre adelante)", RSP, "for (let j = i + paso; j >= 0 && j < ids.length; j += paso)",
     "for (let j = i + 1; j >= 0 && j < ids.length; j += 1)"),
    ("la vecina ignora la pregunta", RSP, "const p = preguntaDe(cat, pregunta);\n  const ids",
     "const p = (cat.preguntas || [])[0];\n  const ids"),
    ("el umbral del deslizamiento desaparece", RSP, "Math.abs(dx) < umbral ||", ""),
    ("un gesto vertical cuenta como horizontal", RSP, " || Math.abs(dx) < 1.5 * Math.abs(dy)", ""),
    ("el sentido del deslizamiento se invierte", RSP, "return dx < 0 ? 1 : -1;", "return dx < 0 ? -1 : 1;"),
    ("la flecha ‹ se apaga en la primera corrida aunque haya plataforma", RSP,
     "ant.disabled = actual === 0 && !hayVecina(-1)", "ant.disabled = actual === 0"),
    ("la flecha › se apaga en la última corrida aunque haya plataforma", RSP,
     "sig.disabled = actual === rs.length - 1 && !hayVecina(1)", "sig.disabled = actual === rs.length - 1"),
    ("el cambio no se anuncia", RSP, "RSP.nodos.anuncio.textContent =", "RSP.nodos.anuncio.title ="),
    ("el toque cruza aunque el scroll ya se haya movido", RSP, "Math.abs(pista.scrollLeft - t0.izq) > 2", "false"),
    ("el toque cruza desde cualquier corrida", RSP, "(paso === 1 && t0.i === rs.length - 1)", "(paso === 1)"),
    ("el toque sobre una tabla con scroll también cruza", RSP, "!conScrollLateral(e.target)", "true"),
    ("el teclado se captura en los select", RSP, 'closest("select, input, textarea, [contenteditable]")',
     'closest("[contenteditable]")'),
]
if __name__ == "__main__":
    sys.exit(base.main(sys.argv[1:]))
