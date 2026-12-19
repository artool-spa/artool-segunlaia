"""Arnés de mutación del empate de posición en rango medio (`ReglaEmpate`).

NO es un test: se corre a mano, de a uno (nunca en paralelo con otro arnés),

    PYTHONPATH=. python tests/scoring/mutacion_empate_posicion.py [--solo ID] [--informe]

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
VI = S / "visibilidad.py"
FO = S / "formula.py"
PROPIOS = "tests/scoring/test_empate_posicion.py"
V6.PROPIOS = PROPIOS
V6.TESTS = [PROPIOS, "tests/scoring/test_sin_empates.py",
            "tests/scoring/test_rec_f3.py",
            "tests/scoring/test_recomendacion_formula.py",
            "tests/scoring/test_atribucion.py", "tests/scoring/test_formula.py"]

V6.MUTANTES = [
    # --- la regla (visibilidad.py)
    ("E1", VI, "    if formula.regla_empate is not None:\n",
     "    if False:\n", "la regla no se aplica (desempate por brand_id)"),
    ("E2", VI, "            if len(empatadas) < 2:\n",
     "            if len(empatadas) < 3:\n", "dos empatadas no se promedian"),
    ("E3", VI, "            pts = sum(base[b][0] for b in empatadas) / len(empatadas)",
     "            pts = max(base[b][0] for b in empatadas)",
     "las empatadas reciben el mejor puesto, no el medio"),
    ("E4", VI, "            pres = sum(base[b][1] for b in empatadas) / len(empatadas)",
     "            pres = base[empatadas[0]][1]", "la presencia no se promedia"),
    ("E5", VI, "            mismo_caracter.setdefault(respuesta.menciones[b], []).append(b)",
     "            mismo_caracter.setdefault(rank[b], []).append(b)",
     "agrupa por puesto en vez de por carácter (nunca hay dos en un puesto)"),
    # --- las fórmulas (formula.py)
    ("E6", FO, '''    return replace(vis_f4(escenario), nombre="vis-f5",
                   regla_empate=EMPATE_RANGO_MEDIO,''',
     '''    return replace(vis_f4(escenario), nombre="vis-f5",''',
     "vis-f5 sin la regla"),
    ("E7", FO, '''    return replace(conf_f5(escenario), nombre="conf-f6",
                   regla_empate=EMPATE_RANGO_MEDIO,''',
     '''    return replace(conf_f5(escenario), nombre="conf-f6",''',
     "conf-f6 sin la regla"),
    ("E8", FO, '''    return replace(rec_f4(escenario), nombre="rec-f5",
                   regla_empate=EMPATE_RANGO_MEDIO,''',
     '''    return replace(rec_f4(escenario), nombre="rec-f5",''',
     "rec-f5 sin la regla"),
    ("E9", FO, '            d["regla_empate"] = self.regla_empate.como_dict()',
     "            pass", "la regla no entra en la huella"),
    ("E10", FO, '_POR_DIMENSION = {"visibilidad": vis_f5,',
     '_POR_DIMENSION = {"visibilidad": vis_f4,', "de_dimension sigue en vis-f4"),
    ("E11", FO, '        if self.tipo != "rango_medio":\n            raise ErrorFormula(f"regla de empate',
     '        if False:\n            raise ErrorFormula(f"regla de empate',
     "acepta cualquier tipo de empate"),
]

if __name__ == "__main__":
    raise SystemExit(V6.main())
