"""Mutación de las tarjetas de ranking: orden y cita de preguntas.

Uso: python tests/api/panel/mutacion_tarjetas.py   (revierte siempre el archivo)
Cada mutante debe ser matado por al menos un test; si sobrevive, sale 1.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
PANEL = RAIZ / "segunlaia/api/panel"
TESTS = ["tests/api/panel/test_preguntas_de_las_tarjetas.py",
         "tests/api/panel/test_rubros_pintados.py",
         "tests/api/panel/test_rubro_oculto_vista_nueva.py"]

CONF = '    { id: "confiabilidad", nombre: "Confiabilidad", signo: true, ayuda: "Si la mencionan más en tono positivo que negativo. De −100 a +100." },\n'
REC = '    { id: "recomendacion", nombre: nombreRec(datos), corto: "Recomendación", signo: true, ayuda: "Si la recomiendan más de lo que la desaconsejan. De −100 a +100." },\n'
CITA = '      for (const q of ((c.preguntas || {})[col.id] || [])) if (q && q.texto) tc.append(el("p", "cg-rk-pregunta", `“${q.texto}”`));\n'
AYUDA = '      tc.append(el("p", "cg-rk-ayuda", col.ayuda));'

MUTANTES = [
    ("orden invertido (rec antes de conf)", "static/rubros.js", CONF + REC, REC + CONF),
    ("sin cita", "static/rubros.js", CITA, ""),
    ("cita sin comillas", "static/rubros.js", "`“${q.texto}”`", "q.texto"),
    ("cita después de la bajada", "static/rubros.js", CITA + AYUDA, AYUDA + "\n" + CITA),
    ("sin cursiva", "static/rubros.css", "line-height: 1.4; font-style: italic;", "line-height: 1.4;"),
    ("solo la primera pregunta", "static/rubros.js", "for (const q of ((c.preguntas || {})[col.id] || []))",
     "for (const q of ((c.preguntas || {})[col.id] || []).slice(0, 1))"),
    ("recomendación con un solo reactivo", "preguntas.py", "    for rid in ids:", "    for rid in ids[:1]:"),
    ("reactivo de confiabilidad cambiado", "preguntas.py", '    ids = DIM.por_clave(DIMENSION_DE_METRICA[metrica]).reactivos',
     '    ids = ("1.1",) if metrica == "confiabilidad" else DIM.por_clave(DIMENSION_DE_METRICA[metrica]).reactivos'),
    ("cita las preguntas de otro rubro", "preguntas.py",
     "    cat = categorias.get(category_id)", '    cat = categorias.get("banca")'),
    ("la respuesta no trae preguntas", "vistas.py",
     '                "preguntas": preguntas.preguntas_de_categoria(cid),\n', ""),
]


def main() -> int:
    vivos = []
    for nombre, rel, a, b in MUTANTES:
        ruta = PANEL / rel
        original = ruta.read_text(encoding="utf-8")
        if original.count(a) != 1:
            print(f"NO APLICA  {nombre}: el original aparece {original.count(a)} veces")
            vivos.append(nombre)
            continue
        try:
            ruta.write_text(original.replace(a, b), encoding="utf-8")
            r = subprocess.run([sys.executable, "-m", "pytest", "-n", "auto", "-q", "-x", *TESTS],
                               cwd=RAIZ, capture_output=True, text=True)
        finally:
            ruta.write_text(original, encoding="utf-8")
        estado = "MATADO " if r.returncode != 0 else "VIVO   "
        print(f"{estado} {nombre}")
        if r.returncode == 0:
            vivos.append(nombre)
    return 1 if vivos else 0


if __name__ == "__main__":
    sys.exit(main())
