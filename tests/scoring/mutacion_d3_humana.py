"""Arnés de mutación de la decisión humana de D3: tabla
`recomendacion_decision`, vista `recomendacion_consenso_vigente` con la
etiqueta efectiva, su equivalente en Python y la huella de `rec-f4`.

NO es un test: se corre a mano, de a uno (nunca en paralelo con otro arnés),
con credenciales de BigQuery (el test vivo corre la vista con datos en línea,
cero bytes; sin credenciales es rojo, no se salta):

    PYTHONPATH=. python tests/scoring/mutacion_d3_humana.py [--solo ID] [--informe]

Reutiliza la mecánica de `mutacion_alias_v6.py`. «SOBREVIVE» = todo sigue en
verde: ahí falta un test. «el texto a mutar aparece 0 veces» NO es un
sobreviviente: el mutante no se aplicó y hay que re-apuntarlo.
"""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "mutacion_alias_v6", Path(__file__).with_name("mutacion_alias_v6.py"))
V6 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(V6)

S = RAIZ / "segunlaia" / "scoring"
RJ, RB, FO = S / "recomendacion_juez.py", S / "recomendacion_bq.py", S / "formula.py"
DDL = RAIZ / "scripts" / "recomendacion_ddl.py"
PROPIOS = "tests/scoring/test_recomendacion_vista_viva.py"
os.environ["SEGUNLAIA_EXIGIR_VIVA"] = "1"
V6.PROPIOS = PROPIOS
V6.TESTS = [PROPIOS, "tests/scoring/test_recomendacion_juez.py",
            "tests/scoring/test_formula_neutras_fuera.py",
            "tests/scoring/test_recomendacion_formula.py",
            "-m", "servicio_real or not servicio_real"]

V6.MUTANTES = [
    # --- la vista (recomendacion_bq.py)
    ("H1", RB, "         IFNULL(hu.etiqueta, c.etiqueta) AS etiqueta_efectiva,",
     "         c.etiqueta AS etiqueta_efectiva,",
     "la vista ignora la decisión humana"),
    ("H2", RB, "         IF(h.estado = 'retirada', NULL, h.etiqueta) AS etiqueta",
     "         h.etiqueta AS etiqueta", "una retirada no anula"),
    ("H3", RB, "  WHERE h.estado IN ({estados})\n    AND ({dominio_humano}){corte}\n",
     "  WHERE TRUE{corte}\n", "sin filtro de dominio ni de estado antes de elegir"),
    ("H4", RB, "    AND ({dominio_humano}){corte}\n", "{corte}\n",
     "una etiqueta de otro reactivo puede ganar"),
    ("H5", RB, "                             ORDER BY h.decidido_en DESC) = 1",
     "                             ORDER BY h.decidido_en) = 1",
     "gana la primera decisión, no la última"),
    ("H6", RB, "       IF(c.decidida_por = 'humano', NULL, c.motivo_pendiente)",
     "       c.motivo_pendiente", "una decidida sigue con motivo pendiente"),
    ("H7", RB, '{signo.replace("etiqueta", "c.etiqueta_efectiva")} AS signo',
     '{signo.replace("etiqueta", "c.etiqueta_juez")} AS signo',
     "el signo sale del consenso y no de la efectiva"),
    ("H8", RB, "         IF(hu.etiqueta IS NULL, 'consenso', 'humano') AS decidida_por",
     "         'consenso' AS decidida_por", "decidida_por siempre consenso"),
    ("H9", RB, '    "veredictos", "etiqueta", "etiqueta_juez", "decidida_por", "signo",',
     '    "veredictos", "etiqueta", "decidida_por", "etiqueta_juez", "signo",',
     "columnas de la vista en otro orden que el SELECT"),
    ("H10", RB, '    {"name": "etiqueta", "type": "STRING", "mode": "REQUIRED"},\n    {"name": "estado"',
     '    {"name": "polaridad", "type": "STRING", "mode": "REQUIRED"},\n    {"name": "estado"',
     "la tabla nueva copia el nombre de la columna de polaridad"),
    ("H11", RB, "            f\"{cols}\\n)\\nCLUSTER BY {', '.join(DECISION_CLUSTERING)}\")",
     "            f\"{cols}\\n)\")", "la tabla de decisiones sin clustering"),
    # --- Python (recomendacion_juez.py)
    ("H12", RJ, "    return None if ultima.estado == RETIRADA else ultima.etiqueta",
     "    return ultima.etiqueta", "Python: la retirada no anula"),
    ("H13", RJ, "              if f.estado in ESTADOS_DECISION and f.etiqueta in validas]",
     "              if f.estado in ESTADOS_DECISION]",
     "Python: sin dominio antes de elegir"),
    ("H14", RJ, "    ultima = max(buenas, key=lambda f: f.decidido_en)",
     "    ultima = min(buenas, key=lambda f: f.decidido_en)",
     "Python: gana la primera"),
    ("H15", RJ, '    return Efectiva(humana, c.etiqueta, "humano", None)',
     '    return Efectiva(humana, c.etiqueta, "humano", c.motivo_pendiente)',
     "Python: la decidida conserva el motivo"),
    # --- la huella de rec-f4 (formula.py)
    ("H16", FO, "        jueces=RJ.huella_jueces(RJ.juez_version_primera),\n        humana=RB.TABLA_DECISION)",
     "        jueces=RJ.huella_jueces(RJ.juez_version_primera))",
     "rec-f4 sin la decisión humana en la huella"),
    ("H17", FO, "        if self.humana:\n            d[\"humana\"] = self.humana\n",
     "", "la huella ignora el campo humana"),
    ("H18", FO, "        if self.humana:\n            d[\"humana\"] = self.humana\n",
     "        d[\"humana\"] = self.humana\n",
     "rec-f1 a rec-f3 cambian de huella"),
    # --- el DDL
    ("H19", DDL, "            RB.create_decision_sql(project, dataset),\n", "",
     "el DDL no crea la tabla de decisiones"),
]

if __name__ == "__main__":
    raise SystemExit(V6.main())
