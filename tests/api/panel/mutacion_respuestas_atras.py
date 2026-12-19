"""Mutación de los «atrás» de la página de respuestas.

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_respuestas_atras.py [--solo N | --seco]

Aplica cada mutante, corre `test_respuestas_atras_pintado.py`
(`PANEL_RESPUESTAS=exigir`) y restaura el archivo SIEMPRE. Modifica el árbol:
no correr en un checkout compartido.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from tests.api.panel import mutacion_tema as base  # noqa: E402

APP = "segunlaia/api/panel/static/app.js"
RSP = "segunlaia/api/panel/static/respuestas.js"
CSS = "segunlaia/api/panel/static/rubros.css"
base.TESTS = ["tests/api/panel/test_respuestas_atras_pintado.py"]
base.MUTANTES = [
    ("el botón de la cabecera siempre va a los rubros", APP,
     'id === "volver-rubros" && VOLVER_DE_CABECERA ? VOLVER_DE_CABECERA.ir() : verGrilla(null)', "verGrilla(null)"),
    ("al salir de las respuestas el botón sigue diciendo la marca", APP,
     'if (r.vista !== "respuestas") volverDeCabecera(null);', ""),
    ("sin nombre accesible con la marca", APP, '    b.setAttribute("aria-label", b.title);\n', ""),
    ("las respuestas no ponen su destino", RSP,
     '  volverDeCabecera({ nombre: d.nombre, ir: () => navegar({ vista: "marca", brand_id: bid, categoria: cat, vs: null, cartera: [] }) });\n', ""),
    ("el botón pierde el rubro", RSP,
     'navegar({ vista: "marca", brand_id: bid, categoria: cat, vs: null, cartera: [] })',
     'navegar({ vista: "marca", brand_id: bid, categoria: null, vs: null, cartera: [] })'),
    ("en el teléfono el nombre no se acorta", CSS,
     "  .sia-volver .sia-volver-marca { max-width: 7ch; }", "  .sia-volver .sia-volver-marca { max-width: 30ch; }"),
    ("en la tableta el nombre no se acorta", CSS,
     "@media (max-width: 860px) { .sia-volver .sia-volver-marca { max-width: 9ch; } }",
     "@media (max-width: 860px) { .sia-volver .sia-volver-marca { max-width: 30ch; } }"),
    ("bajo 400 px el nombre sigue a la vista", CSS,
     "  .sia-volver .sia-volver-marca { display: none; }\n", ""),
    ("hasta 1100 px se ve «Volver a»", CSS,
     "@media (max-width: 1100px) { .sia-volver .sia-volver-largo { display: none; } }", ""),
]
base.os.environ["PANEL_TEMA"] = "x"
base.os.environ["PANEL_RESPUESTAS"] = "exigir"

if __name__ == "__main__":
    sys.exit(base.main(sys.argv[1:]))
