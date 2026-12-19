"""Arnés de mutación de las categorías no preguntadas que una corrida
puntúa en otro rubro (`Corrida.puntuadas_en`, `categorias.con_puntuadas_en`).

NO es un test: se corre a mano, de a uno (nunca en paralelo con otro arnés),

    PYTHONPATH=. python tests/scoring/mutacion_puntuadas_en.py [--solo ID] [--informe]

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

S = RAIZ / "segunlaia" / "scoring"
CA = S / "categorias.py"
CO = S / "corridas.py"
DA = RAIZ / "scripts" / "dimension_alpha.py"
PROPIOS = "tests/scoring/test_puntuadas_en.py"
V6.PROPIOS = PROPIOS
V6.TESTS = [PROPIOS, "tests/scoring/test_sin_empates.py",
            "tests/scoring/test_corridas.py",
            "tests/scoring/test_corridas_propias.py"]

V6.MUTANTES = [
    ("P1", CO, '                      ("lacteos", "alimentos"))),',
     '                      )),', "la beta olvida lacteos"),
    ("P2", CA, "            if b not in salida[destino]:\n                salida[destino].append(b)",
     "            salida[destino].append(b)", "marcas repetidas en el rubro"),
    ("P3", CA, "    salida = {c: list(v) for c, v in por_categoria.items()\n              if c not in puntuadas_en}",
     "    salida = {c: list(v) for c, v in por_categoria.items()}",
     "la no preguntada sigue como rubro"),
    ("P4", CA, "        if destino not in salida:\n            raise ValueError(",
     "        if False:\n            raise ValueError(", "destino ausente en silencio"),
    ("P5", CA, "    salida = {c: list(v) for c, v",
     "    salida = {c: v for c, v", "altera la entrada"),
    ("P6", DA, "    return set(rubros) | {c for c, r in puntuadas_en.items() if r in rubros}",
     "    return set(rubros) | set(puntuadas_en)",
     "el universo acotado suma no preguntadas de otros rubros"),
    ("P7", DA, "    por_cat = CAT.con_puntuadas_en(alcance(\n        por_cat, formula, todas=todas_las_categorias,\n        rubros=rubros_del_universo(rubros, pe)), pe)",
     "    por_cat = alcance(\n        por_cat, formula, todas=todas_las_categorias,\n        rubros=rubros)",
     "calcular sin puntuadas_en"),
    ("P8", DA, "    por_cat = CAT.con_puntuadas_en(alcance(\n        por_cat, formula, rubros=rubros_del_universo(rubros, pe)), pe)",
     "    por_cat = alcance(por_cat, formula, rubros=rubros)",
     "anclas faltantes sin puntuadas_en"),
    ("P9", CO, "            nota, puntuadas_en=tuple(puntuadas_en.items()))",
     "            nota)", "el YAML propio ignora puntuadas_en"),
]

if __name__ == "__main__":
    raise SystemExit(V6.main())
