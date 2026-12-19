"""Arnés de mutación de D2 con signo, `conf-f2` (D57).

NO es un test: se corre a mano, de a uno (nunca en paralelo con otro arnés),

    PYTHONPATH=. python tests/scoring/mutacion_conf_signo.py [--solo ID] [--informe]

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

FO = RAIZ / "segunlaia" / "scoring" / "formula.py"
VI = RAIZ / "segunlaia" / "scoring" / "visibilidad.py"
DA = RAIZ / "scripts" / "dimension_alpha.py"
PE = RAIZ / "segunlaia" / "scoring" / "pesos.py"
IB = RAIZ / "segunlaia" / "scoring" / "indice_bq.py"
PROPIOS = "tests/scoring/test_confiabilidad_signo.py"
V6.PROPIOS = PROPIOS
V6.TESTS = [PROPIOS, "tests/scoring/test_formula.py",
            "tests/scoring/test_visibilidad.py",
            "tests/scoring/test_multicategoria_scoring.py",
            "tests/scoring/test_grupos.py"]

V6.MUTANTES = [
    # --- el signo en el cálculo (visibilidad.py)
    ("C1", VI, "                obs = (obs[0] * s, obs[1])",
     "                obs = obs", "el signo no se aplica"),
    ("C2", VI, "                obs = (obs[0] * s, obs[1])",
     "                obs = (obs[0] * abs(s), obs[1])",
     "el negativo suma en vez de restar"),
    ("C3", VI, "                obs = (obs[0] * s, obs[1])",
     "                obs = (obs[0] * s, obs[1] * s)",
     "la presencia también lleva signo"),
    ("C4", VI, "                    continue\n                obs = (obs[0] * s, obs[1])",
     "                    s = 0\n                obs = (obs[0] * s, obs[1])",
     "pendiente cuenta como 0 en vez de quedar fuera"),
    ("C5", VI, "                if bid not in r.polaridades:",
     "                if False:", "mención sin polaridad no levanta con mensaje"),
    ("C6", VI, "            if regla is not None and bid in r.menciones:",
     "            if regla is not None and bid in r.polaridades:",
     "mención sin polaridad pasa como sin signo"),
    ("C7", VI, "            obs = evaluada[bid]\n            if regla is not None",
     "            obs = evaluada[bid]\n            if False and regla is not None",
     "la fórmula con signo se calcula sin signo"),
    ("C33", VI, "            if regla is not None and bid in r.menciones:",
     "            if r.polaridades and bid in r.menciones:",
     "una fórmula sin signo (D1, conf-f1) mira las polaridades"),
    # --- la regla (formula.py)
    ("C8", FO, '("mixto", 0), ("negativo", -1), ("neutral", 0), ("positivo", 1)',
     '("mixto", 1), ("negativo", -1), ("neutral", 0), ("positivo", 1)',
     "mixto suma"),
    ("C9", FO, '("mixto", 0), ("negativo", -1), ("neutral", 0), ("positivo", 1)',
     '("mixto", 0), ("negativo", -1), ("neutral", 1), ("positivo", 1)',
     "neutral suma"),
    ("C10", FO, '("mixto", 0), ("negativo", -1), ("neutral", 0), ("positivo", 1)',
     '("mixto", 0), ("negativo", 0), ("neutral", 0), ("positivo", 1)',
     "negativo vale cero"),
    ("C11", FO, '    excluidas=("pendiente",),\n    fuente=',
     '    excluidas=(),\n    fuente=', "pendiente sin regla (levanta como desconocida)"),
    ("C12", FO, "        if polaridad in self.excluidas:\n            return None\n",
     "", "las excluidas no se excluyen"),
    ("C13", FO, "        raise ErrorFormula(\n            f\"polaridad desconocida",
     "        return 0\n        raise ErrorFormula(\n            f\"polaridad desconocida",
     "polaridad desconocida vale 0 en silencio"),
    ("C14", FO, "        malos = [p for p, s in self.signos if s not in (-1, 0, 1)]",
     "        malos = []", "acepta signos fuera de −1/0/1"),
    ("C15", FO, "        doble = sorted({p for p, _ in self.signos} & set(self.excluidas))",
     "        doble = []", "acepta una polaridad con signo y excluida"),
    ("C16", FO, "        if not self.signos:\n            raise ErrorFormula(\"ReglaSigno sin signos",
     "        if False:\n            raise ErrorFormula(\"ReglaSigno sin signos",
     "acepta una regla vacía"),
    ("C17", FO, "        if self.regla_signo is not None:\n            d[\"regla_signo\"] = self.regla_signo.como_dict()",
     "        d[\"regla_signo\"] = (None if self.regla_signo is None\n                             else self.regla_signo.como_dict())",
     "la clave entra siempre: cambia la huella de conf-f1 y vis-f2"),
    ("C18", FO, "            d[\"regla_signo\"] = self.regla_signo.como_dict()",
     "            pass", "la regla de signo no entra en la huella"),
    ("C19", FO, '"confiabilidad": conf_f8,',
     '"confiabilidad": conf_f1,',
     "D2 se sigue calculando con conf-f1"),
    ("C20", FO, 'conf_f1(escenario), nombre="conf-f2", regla_signo=SIGNO_REGLA_103,',
     'conf_f1(escenario), nombre="conf-f1", regla_signo=SIGNO_REGLA_103,',
     "conf-f2 se rotula conf-f1"),
    ("C21", FO, '    fuente="polaridad_consenso_vigente.polaridad",',
     '    fuente="polaridad_consenso_vigente.polaridad_juez",',
     "la fuente declarada no es la que se lee"),
    # --- de dónde sale la polaridad (dimension_alpha.py)
    ("C22", DA, "    if formula.regla_signo is not None:\n        # D57",
     "    if False:\n        # D57", "D2 no lee la polaridad"),
    ("C23", DA, "    if formula.regla_signo is not None:\n        # D57",
     "    if True:\n        # D57", "D1 también lee la polaridad"),
    ("C24", DA, "                a = por_ancla.get((r.response_id, b, pos))",
     "                a = next((v for (x, y, _), v in por_ancla.items()\n"
     "                          if (x, y) == (r.response_id, b)), None)",
     "el ancla se busca sin posición: se pega un juicio huérfano"),
    ("C25", DA, "                    del men[b]\n                    continue\n",
     "                    pols[b] = \"neutral\"\n                    continue\n",
     "la mención eliminada sigue ocupando posición"),
    ("C26", DA, "                if a[1]:", "                if False:",
     "la mención eliminada cuenta"),
    ("C27", DA, "        if k in por_ancla:", "        if False:",
     "ancla repetida pasa en silencio (gana la última)"),
    ("C34", DA, "                if a is None:\n                    if b in universo:\n",
     "                if a is None:\n                    if False:\n",
     "mención vigente sin juicio se excluye en silencio (sin guardia)"),
    ("C35", DA, "                    if b in universo:\n",
     "                    if True:\n",
     "se exige juicio también a marcas de otras categorías"),
    ("C36", DA, "    if faltan:\n        raise FaltanJuicios(",
     "    if len(faltan) > 1:\n        raise FaltanJuicios(",
     "la guardia deja pasar una sola faltante"),
    ("C37", DA, 'f"faltan {len(faltan)} anclas por juzgar',
     'f"faltan anclas por juzgar', "el mensaje no dice cuántas faltan"),
    ("C38", PE, '    """Las que NO salen del estudio. Desde D48, ninguna',
     '    """Las que NO salen del estudio. Hoy: `google_ai_mode`. Desde D48, ninguna',
     "el docstring vuelve a nombrar google_ai_mode"),
    ("C39", IB, '"POR ESO NO ES COMPARABLE ENTRE DIMENSIONES',
     '"Comparable entre dimensiones por construcción',
     "la descripción de puntaje vuelve a decir comparable"),
    ("C40", IB, '"escala de la dimensión de la fila (0–100 en Visibilidad; −100 a 100 "\n'
                '        "en las de juicio con signo, como Confiabilidad conf-f2). NULL "',
     '"escala 0–100. NULL "',
     "superficies.puntaje vuelve a 0–100"),
    ("C28", DA, "WHERE run_id = @run_id\n  AND reactivo_id IN UNNEST(@reactivos)\n\"\"\"\n\n\nclass LenteDiscrepa",
     "WHERE reactivo_id IN UNNEST(@reactivos)\n\"\"\"\n\n\nclass LenteDiscrepa",
     "polaridad sin predicado de run_id"),
    ("C29", DA, "SELECT response_id, brand_id, pos_char, polaridad, mencion_eliminada",
     "SELECT response_id, brand_id, pos_char, polaridad_juez AS polaridad, mencion_eliminada",
     "lee la polaridad de los jueces y no la efectiva"),
    ("C30", DA, "    return regla.fuente.split(\".\")[0]\n",
     "    return \"polaridad_consenso\"\n",
     "lee la vista cruda (todos los jueces)"),
    ("C31", DA, "                                         list(formula.reactivos)),\n        ]))\n    return list(job.result())",
     "                                         [\"1.1\"]),\n        ]))\n    return list(job.result())",
     "polaridad de otro reactivo"),
    ("C32", DA, "            q = visibilidad_categoria(rs, marcas, formula=formula)",
     "            q = visibilidad_categoria(rs, marcas, formula=F.conf_f1(escenario) if formula.regla_signo else formula)",
     "el piso de ruido de D2 se mide sin signo (rango 100)"),
]

if __name__ == "__main__":
    raise SystemExit(V6.main())
