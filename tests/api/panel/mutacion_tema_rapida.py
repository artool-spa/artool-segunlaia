"""La mutación del tema contra los tests SIN navegador (`test_tema.py`), en segundos.

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_tema_rapida.py

Los mismos mutantes de `mutacion_tema.py`. Los que sobreviven aquí son los que
solo puede matar Chrome: se corren con `mutacion_tema.py --solo N`.
Modifica el árbol: no correr en un checkout compartido.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from tests.api.panel import mutacion_tema as base  # noqa: E402

base.TESTS = ["tests/api/panel/test_tema.py"]

if __name__ == "__main__":
    sys.exit(base.main(sys.argv[1:]))
