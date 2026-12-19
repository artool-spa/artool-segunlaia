"""Arnés de mutación de la guardia de huella de `poblar_indice`.

NO es un test: se corre a mano, de a uno,

    PYTHONPATH=. python tests/scoring/mutacion_poblar_huella.py [--solo ID] [--informe]

Reutiliza la mecánica de `mutacion_alias_v6.py`. «SOBREVIVE» = todo sigue en
verde: ahí falta un test. «el texto a mutar aparece 0 veces» NO es un
sobreviviente: el mutante no se aplicó y hay que re-apuntarlo.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "mutacion_alias_v6", Path(__file__).with_name("mutacion_alias_v6.py"))
V6 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(V6)

UV = RAIZ / "segunlaia" / "universo_version.py"
PI = RAIZ / "scripts" / "poblar_indice.py"
PROPIOS = "tests/scoring/test_poblar_indice_huella.py"
V6.PROPIOS = PROPIOS
V6.TESTS = [PROPIOS, "tests/scoring/test_multicategoria_scoring.py"]

V6.MUTANTES = [
    ("H1", UV, "    if pedida != actual:", "    if False:",
     "una huella distinta pasa"),
    ("H2", UV, "    if pedida is None:", "    if False:",
     "un rótulo sin huella pasa"),
    ("H3", PI, "        exigir_universo_del_rotulo(\n            args.matcher_version, CAT.cargar_universo(DATA_DIR)[0])",
     "        pass", "poblar_indice no llama a la guardia"),
    ("H5", PI, "    except UniversoNoCalza as e:\n        raise SystemExit(f\"NO SE ESCRIBE NI SE SIMULA: {e}\")",
     "    except UniversoNoCalza as e:\n        if not dry:\n            raise SystemExit(f\"NO SE ESCRIBE NI SE SIMULA: {e}\")",
     "en seco la guardia no corta"),
]

if __name__ == "__main__":
    raise SystemExit(V6.main())
