"""Arnés de mutación del puesto estricto por puntaje.

NO es un test: se corre a mano, de a uno (nunca en paralelo con otro arnés),

    PYTHONPATH=. python tests/scoring/mutacion_sin_empates.py [--solo ID] [--informe]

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
FO = S / "formula.py"
RA = S / "ranking.py"
IB = S / "indice_bq.py"
DA = RAIZ / "scripts" / "dimension_alpha.py"
PROPIOS = "tests/scoring/test_sin_empates.py"
V6.PROPIOS = PROPIOS
V6.TESTS = [PROPIOS, "tests/scoring/test_puntuadas_en.py",
            "tests/scoring/test_formula.py", "tests/scoring/test_ranking.py",
            "tests/scoring/test_indice_bq.py",
            "tests/scoring/test_recomendacion_formula.py"]

V6.MUTANTES = [
    # --- la regla (ranking.py)
    ("P1", RA, "        mejores = sum(1 for q in redondo.values() if q > p)",
     "        mejores = sum(1 for q in redondo.values() if q >= p) - 1",
     "puesto denso/ordinal en vez de competencia"),
    ("P2", RA, "    redondo = {b: round(p, decimales) for b, p in puntajes.items()}",
     "    redondo = dict(puntajes)", "idénticos sin redondear"),
    ("P3", RA, "        iguales = sorted(x for x, q in redondo.items() if q == p and x != b)",
     "        iguales = []", "los idénticos no se declaran"),
    ("P4", RA, "        percentil[b] = percentil_hazen(mejores + 1 + len(iguales) / 2.0, n)",
     "        percentil[b] = percentil_hazen(mejores + 1, n)",
     "percentil sin rango medio"),
    ("P5", RA, "    if (umbral is None) != (formula.regla_puesto is not None):\n",
     "    if False:\n", "umbral y regla de puesto incoherentes pasan"),
    ("P6", RA, "    if formula.regla_puesto is not None:\n        posicion, companeros, percentil",
     "    if False:\n        posicion, companeros, percentil",
     "f4 agrupa por umbral"),
    ("P7", RA, "            sensibilidad_alta=(None if umbral is None\n",
     "            sensibilidad_alta=(False if umbral is None\n",
     "sensibilidad_alta sin umbral es False"),
    # --- rótulo (formula.py)
    ("P10", FO, '        if self.regla_puesto is not None:\n            d["regla_puesto"]',
     '        if False:\n            d["regla_puesto"]',
     "la regla de puesto no entra en la huella"),
    ("P11", FO, '        if self.regla_puesto is not None:\n            d["regla_puesto"] = self.regla_puesto.como_dict()',
     '        d["regla_puesto"] = (None if self.regla_puesto is None else\n'
     '                             self.regla_puesto.como_dict())',
     "la clave entra siempre: cambia la huella de lo publicado"),
    ("P12", FO, '_POR_DIMENSION = {"visibilidad": vis_f5, "confiabilidad": conf_f8,',
     '_POR_DIMENSION = {"visibilidad": vis_f3, "confiabilidad": conf_f8,',
     "Visibilidad se sigue publicando con margen"),
    ("P13", FO, '                  "recomendacion_espontanea": rec_f7}',
     '                  "recomendacion_espontanea": rec_f1}', "D3 con margen"),
    ("P14", FO, '    return replace(conf_f3(escenario), nombre="conf-f4",\n                   regla_puesto=PUESTO_COMPETENCIA,',
     '    return replace(conf_f3(escenario), nombre="conf-f4",\n                   regla_puesto=None,',
     "conf-f4 sin regla"),
    # --- fila (indice_bq.py)
    ("P20", IB, "        if self.formula.regla_puesto is not None:\n            if self.confianza != SIN_MARGEN:",
     "        if False:\n            if self.confianza != SIN_MARGEN:",
     "f4 acepta una confianza de piso"),
    ("P21", IB, "        elif self.confianza not in CONFIANZAS:",
     "        elif False:", "f3 acepta 'sin_margen'"),
    ("P22", IB, '        "factor_sensibilidad": (None if f.umbral_empate_categoria is None\n',
     '        "factor_sensibilidad": (2.0 if f.umbral_empate_categoria is None\n',
     "factor sin umbral"),
    ("P23", IB, '    {"name": "umbral_empate_categoria", "type": "FLOAT64", "mode": "NULLABLE"},',
     '    {"name": "umbral_empate_categoria", "type": "FLOAT64", "mode": "REQUIRED"},',
     "el esquema sigue exigiendo umbral"),
    # --- cálculo (dimension_alpha.py)
    ("P31", DA, "        umbral = {c: None for c in por_cat}\n",
     "        umbral = {c: 0.0 for c in por_cat}\n", "f4 con umbral 0"),
    ("P32", DA, "    if formula.regla_puesto is not None:\n        # puesto estricto por puntaje; no se mide piso de ruido.",
     "    if False:\n        # puesto estricto por puntaje; no se mide piso de ruido.",
     "f4 mide piso"),
]

if __name__ == "__main__":
    raise SystemExit(V6.main())
