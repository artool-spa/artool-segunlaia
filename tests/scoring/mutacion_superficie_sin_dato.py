"""Arnés de mutación de la superficie sin dato (NULL en la apertura).

NO es un test: se corre a mano, de a uno (nunca en paralelo con otro arnés),

    PYTHONPATH=. python tests/scoring/mutacion_superficie_sin_dato.py [--solo ID] [--informe]

Reutiliza la mecánica de `mutacion_alias_v6.py`. «SOBREVIVE» = todo sigue en
verde: ahí falta un test. «el texto a mutar aparece 0 veces» NO es un
sobreviviente: el mutante no se aplicó y hay que re-apuntarlo. Los tests del
front necesitan `node`.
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
os.environ["PANEL_FRONT_EJECUTADO"] = "exigir"

S = RAIZ / "segunlaia" / "scoring"
VI, RE, RA, IB = (S / "visibilidad.py", S / "recomendacion.py",
                  S / "ranking.py", S / "indice_bq.py")
P = RAIZ / "segunlaia" / "api" / "panel"
ST, VS, JS = P / "store.py", P / "vistas.py", P / "static" / "app.js"
MG = RAIZ / "scripts" / "ddl" / "relajar_superficies_sin_dato.py"
PROPIOS = "tests/scoring/test_superficie_sin_dato.py"
V6.PROPIOS = PROPIOS
V6.TESTS = [PROPIOS, "tests/api/panel/test_ficha_superficie_sin_dato.py",
            "tests/scoring/test_confiabilidad_signo.py",
            "tests/scoring/test_formula_neutras_fuera.py",
            "tests/api/panel/test_ficha_c22.py",
            "tests/api/panel/test_comparador.py"]

V6.MUTANTES = [
    # --- el cálculo
    ("S1", VI, "        if denom == 0 and sin_dato:\n            salida[bid] = None",
     "        if denom == 0:\n            salida[bid] = None",
     "el total también sale None en vez de levantar"),
    ("S2", VI, "        if denom == 0 and sin_dato:\n            salida[bid] = None",
     "        if denom == 0 and sin_dato:\n            salida[bid] = Puntaje("
     "brand_id=bid, visibilidad=0.0, presencia_efectiva=0.0, "
     "prominencia=None, superficies=0, respuestas=len(usables))",
     "sin dato vale 0"),
    ("S3", VI, "                                       formula=formula, sin_dato=sin_dato)",
     "                                       formula=formula)",
     "D3 no recibe sin_dato"),
    ("S4", RE, "        if denom == 0 and sin_dato:\n            salida[b] = None",
     "        if False:\n            salida[b] = None",
     "D3 levanta en la apertura"),
    ("S5", RE, "        if any(p[b] is None for p in partes):",
     "        if all(p[b] is None for p in partes):",
     "D3 con un reactivo sin dato promedia el otro"),
    ("S6", RA, "                                  formula=formula, sin_dato=True)",
     "                                  formula=formula)",
     "la apertura vuelve a levantar"),
    ("S7", RA, "                visibilidad=None if p is None else p.visibilidad,",
     "                visibilidad=0.0 if p is None else p.visibilidad,",
     "la superficie sin dato vale 0"),
    ("S8", RA, "                presencia_efectiva=None if p is None else p.presencia_efectiva,",
     "                presencia_efectiva=0.0 if p is None else p.presencia_efectiva,",
     "presencia 0 en la superficie sin dato"),
    # --- las filas y el schema
    ("S9", IB, '            "puntaje": (None if s.visibilidad is None\n'
     '                        else round(s.visibilidad, dec)),',
     '            "puntaje": round(s.visibilidad or 0.0, dec),',
     "la fila escribe 0"),
    ("S10", IB, '            "presencia_efectiva": (None if s.presencia_efectiva is None\n'
     '                                   else round(s.presencia_efectiva, dec)),',
     '            "presencia_efectiva": round(s.presencia_efectiva or 0.0, dec),',
     "el detalle escribe 0"),
    ("S11", IB, '        {"name": "puntaje", "type": "FLOAT64", "mode": "NULLABLE"},',
     '        {"name": "puntaje", "type": "FLOAT64", "mode": "REQUIRED"},',
     "schema comparable sigue REQUIRED"),
    ("S12", IB, '        {"name": "presencia_efectiva", "type": "FLOAT64", "mode": "NULLABLE"},\n        {"name": "prominencia"',
     '        {"name": "presencia_efectiva", "type": "FLOAT64", "mode": "REQUIRED"},\n        {"name": "prominencia"',
     "schema detalle sigue REQUIRED"),
    # --- el panel
    ("S13", ST, 'f["suma"], n - int(f.get("sin_dato") or 0))}',
     'f["suma"], n)}', "BQ: el hueco cuenta como 0"),
    ("S14", ST, "COUNTIF(s.puntaje IS NULL)", "0",
     "BQ: la consulta no cuenta los NULL"),
    ("S15", ST, "_promedio_con_huecos(suma[p], n - huecos.get(p, 0))}",
     "_promedio_con_huecos(suma[p], n)}", "estático: el hueco cuenta como 0"),
    ("S16", ST, "                    huecos[p] = huecos.get(p, 0) + 1\n",
     "                    pass\n", "estático: los huecos no se cuentan"),
    ("S17", ST, "    return None if con_dato <= 0 else float(suma or 0) / con_dato",
     "    return 0.0 if con_dato <= 0 else float(suma or 0) / con_dato",
     "sin marcas con número el promedio es 0"),
    ("S18", VS, '             "puntaje": (None if s["puntaje"] is None\n'
     '                         else round(float(s["puntaje"]), 6))}',
     '             "puntaje": round(float(s["puntaje"] or 0), 6)}',
     "la vista del promedio vuelve 0 el null"),
    ("S19", JS, '    if (nada(s.puntaje)) return conGlobo(filaDeBarra(s.nombre, null, null, "Sin dato en esta plataforma"',
     '    if (false) return conGlobo(filaDeBarra(s.nombre, null, null, "Sin dato en esta plataforma"',
     "el front dibuja la superficie null como barra"),
    # --- la migración
    ("S20", MG, '        g["mode"] = "NULLABLE"\n', "",
     "la migración no relaja el modo"),
]

if __name__ == "__main__":
    raise SystemExit(V6.main())
