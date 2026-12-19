"""Mutación del diseño responsivo y de la zona cualitativa de la réplica.

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_responsivo.py
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_responsivo.py --solo 3
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_responsivo.py --seco

Aplica cada mutante, corre los tests que miran el panel a varios anchos, los
rubros, la precarga y el front ejecutado (`PANEL_RESPONSIVO=exigir`,
`PANEL_RUBROS=exigir`, `PANEL_PRECARGA=exigir`) y restaura el archivo SIEMPRE.
Modifica el árbol: no correr en un checkout compartido.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from tests.api.panel import mutacion_tema as base  # noqa: E402

APP = "segunlaia/api/panel/static/app.js"
RUB = "segunlaia/api/panel/static/rubros.js"
CSS = "segunlaia/api/panel/static/rubros.css"
PRE = "segunlaia/api/panel/static/precarga.js"
base.TESTS = [
    "tests/api/panel/test_responsivo_pintado.py",
    "tests/api/panel/test_rubros_pintados.py",
    "tests/api/panel/test_precarga.py",
    "tests/api/panel/test_front_ejecutado.py",
]
base.MUTANTES = [
    ("la franja parte acercada también fuera del teléfono", APP,
     "return esTelefono ? FRANJA.zoomDelTelefono : 1;", "return FRANJA.zoomDelTelefono;"),
    ("la letra mínima no agranda nada", APP,
     "return Number((LETRA_MINIMA.px / escala).toFixed(2));", "return null;"),
    ("la letra mínima es de 9 px", APP, "const LETRA_MINIMA = { px: 11,", "const LETRA_MINIMA = { px: 9,"),
    ("el menú de la cabecera solo hasta 620 px", APP,
     'const MENU_DE_CABECERA = "(max-width: 760px)";', 'const MENU_DE_CABECERA = "(max-width: 620px)";'),
    ("la ficha según las IA sin botón para plegar", APP, "      botonDePlegado(dato, sups.length),\n", "      null,\n"),
    ("la zona cualitativa sin pista «desliza»", APP,
     'raiz.querySelectorAll(".cq-fila").forEach((f) => window.Rubros.pistaDesliza(f));', "null;"),
    ("el carrusel sin «Ver todas»", APP, "          texto.append(todas);\n", ""),
    ("el carrusel sin la pista para filtrar", APP,
     'if (!esMovil()) texto.append(nodo("span", "cg-car-pista", "Haz clic en un tipo para filtrar"));', ""),
    ("desde «todas» la flecha elige el segundo tipo", APP,
     "if (!filtro) i = d > 0 ? 0 : ts.length - 1;", "if (!filtro) i = d > 0 ? 1 : ts.length - 1;"),
    ("los rankings se deslizan solo en el teléfono", RUB,
     "const cortePista = (esRanking) => (esRanking ? HASTA_TABLETA : TELEFONO);",
     "const cortePista = (esRanking) => (esRanking ? TELEFONO : TELEFONO);"),
    ("el buscador del teléfono no dice que se desliza", RUB,
     "      ponerPista();\n      if (mqBusca", "      if (mqBusca"),
    ("la precarga queda pintada tras el fundido", PRE,
     'root.style.display = "none"; } }, 320);', "} }, 320);"),
    ("la precarga no vuelve tras sacarse", PRE, 'root.style.display = "";\n    void root.offsetWidth;', "void root.offsetWidth;"),
    ("la precarga no espera a una vista ocupada", PRE,
     'if (v.querySelector(".cargando, [aria-busy=\\"true\\"]")) return true;', 'if (v.querySelector(".cargando")) return true;'),
    ("«historia» visible entre 621 y 860 px", CSS,
     "@media (min-width: 621px) and (max-width: 860px) { .cabecera .sia-historia, .cabecera .sia-sep { display: none; }",
     "@media (min-width: 621px) and (max-width: 860px) { .cabecera .sia-nada { display: none; }"),
    ("sin botón de menú entre 621 y 760 px", CSS,
     "  .sia-menu-btn { display: inline-flex; flex-direction: column;", "  .sia-menu-btn { display: none; flex-direction: column;"),
    ("los rankings de tableta no se deslizan", CSS,
     "@media (min-width: 621px) and (max-width: 900px) {\n  .cg-rankings {",
     "@media (min-width: 621px) and (max-width: 600px) {\n  .cg-rankings {"),
    ("la ficha no se pliega en el teléfono", CSS, "  .ficha .cq-dato:not(.cq-abierto) > .cq-resps { display: none; }\n", ""),
    ("el buscador del teléfono a 15 px", CSS,
     "  .cg-foco .cg-foco-buscar { font-size: 16px; }", "  .cg-foco .cg-foco-buscar { font-size: 15px; }"),
    ("«Volver a todos los rubros» largo en la tableta", CSS,
     "@media (max-width: 1100px) { .sia-volver .sia-volver-largo { display: none; } }", ""),
    ("la ficha muestra los botones de plegado fuera del teléfono", CSS,
     ".ficha .cq-ver-resps, .ficha .cq-ver-canal { display: none; }", ".ficha .cq-ver-canal { display: none; }"),
    ("el índice de la ficha en tableta con tres columnas", CSS,
     "  .ficha .indice { grid-template-columns: minmax(0, 1fr); }\n", "  .ficha .indice { grid-template-columns: repeat(3, minmax(0, 1fr)); }\n"),
]
base.os.environ["PANEL_TEMA"] = "x"
base.os.environ["PANEL_RESPONSIVO"] = "exigir"
base.os.environ["PANEL_RUBROS"] = "exigir"
base.os.environ["PANEL_PRECARGA"] = "exigir"

if __name__ == "__main__":
    sys.exit(base.main(sys.argv[1:]))
