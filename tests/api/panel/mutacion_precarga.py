"""Mutación de la precarga (`static/precarga.js` y su carga en `index.html`).

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_precarga.py
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_precarga.py --solo 3
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_precarga.py --seco

Aplica cada mutante, corre `test_precarga.py` (`PANEL_PRECARGA=exigir`) y
restaura el archivo SIEMPRE. Modifica el árbol: no correr en un checkout
compartido.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from tests.api.panel import mutacion_tema as base  # noqa: E402

JS = "segunlaia/api/panel/static/precarga.js"
HTML = "segunlaia/api/panel/static/index.html"
base.TESTS = ["tests/api/panel/test_precarga.py"]
base.MUTANTES = [
    ("tapa el login", JS, "if (login && !login.hidden) return false;", ""),
    ("aparece sin esperar 140 ms", JS, "var MOSTRAR_TRAS = 140,", "var MOSTRAR_TRAS = 0,"),
    ("se retira sin respiro", JS, "RETIRAR_TRAS = 120,", "RETIRAR_TRAS = 0,"),
    ("no avisa al retirarse", JS, 'document.dispatchEvent(new Event("precarga-fuera"));', ""),
    ("cuenta todo, no solo /api", JS,
     "return /^(\\/|https?:\\/\\/[^/]+\\/)api\\//.test(url) ? contar(f0.apply(this, arguments)) : f0.apply(this, arguments);",
     "return contar(f0.apply(this, arguments));"),
    ("no cuenta nada", JS,
     "return /^(\\/|https?:\\/\\/[^/]+\\/)api\\//.test(url) ? contar(f0.apply(this, arguments)) : f0.apply(this, arguments);",
     "return f0.apply(this, arguments);"),
    ("pierde el token", JS, "contar(f0.apply(this, arguments))", "contar(f0.call(this, u))"),
    ("tapa aunque ya haya contenido", JS, 'if (v.querySelector(".cargando, [aria-busy=\\"true\\"]")) return true;', "return true;"),
    ("no se retira si un pedido falla", JS,
     "function (e) { fin(); throw e; }", "function (e) { throw e; }"),
    ("el punto acepta una hora anterior a su creación", JS,
     "var ms = Math.max(0, now - base), vuelta", "var ms = now - base, vuelta"),
    ("se carga después de la app", HTML,
     '<script src="/static/precarga.js"></script>\n<script src="/static/rubros.js"></script>\n<script src="/static/app.js"></script>\n',
     '<script src="/static/rubros.js"></script>\n<script src="/static/app.js"></script>\n<script src="/static/precarga.js"></script>\n'),
]
base.os.environ["PANEL_TEMA"] = "x"
base.os.environ["PANEL_PRECARGA"] = "exigir"

if __name__ == "__main__":
    sys.exit(base.main(sys.argv[1:]))
