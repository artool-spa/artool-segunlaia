"""Mutación del conteo de menciones juzgadas de Confiabilidad y del reparto
de Recomendación (neutras y mixtas por separado).

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_menciones_confiabilidad.py
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_menciones_confiabilidad.py --solo 3
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_menciones_confiabilidad.py --seco

Usa el arnés de `mutacion_ficha_c22.py` (aplica, corre, restaura siempre).
Los mutantes de la pantalla (JS y CSS) los mira el navegador: `--pantalla`.
No es un test de la suite: modifica el árbol.
"""
from __future__ import annotations

import sys

import mutacion_ficha_c22 as M

STORE, APP = M.STORE, M.APP
JS = "segunlaia/api/panel/static/app.js"
CSS = "segunlaia/api/panel/static/styles.css"

SERVIDOR = [
    ("confiabilidad: cuenta también las eliminadas", STORE,
     "AND reactivo_id IN ({reactivos})\n          AND NOT mencion_eliminada",
     "AND reactivo_id IN ({reactivos})"),
    ("confiabilidad: sin el filtro de reactivos de la dimensión", STORE,
     "AND categoria = @category_id AND reactivo_id IN ({reactivos})",
     "AND categoria = @category_id"),
    ("confiabilidad: las mixtas se juntan con las neutras", STORE,
     "COUNTIF(polaridad = 'neutral') AS neutras,",
     "COUNTIF(polaridad IN ('neutral', 'mixto')) AS neutras,"),
    ("confiabilidad: las pendientes no se cuentan", STORE,
     "COUNTIF(polaridad = 'pendiente') AS pendientes,\n               COUNT(*) AS total\n        FROM `{TABLA_CONSENSO_POLARIDAD}`",
     "0 AS pendientes,\n               COUNT(*) AS total\n        FROM `{TABLA_CONSENSO_POLARIDAD}`"),
    ("confiabilidad: sin la corrida del pin", STORE,
     "WHERE run_id = @run_id AND brand_id = @brand_id\n          AND categoria = @category_id AND reactivo_id",
     "WHERE brand_id = @brand_id\n          AND categoria = @category_id AND reactivo_id"),
    ("confiabilidad: sin la marca", STORE,
     "AND brand_id = @brand_id\n          AND categoria = @category_id AND reactivo_id",
     "AND categoria = @category_id AND reactivo_id"),
    ("confiabilidad: el positivo cuenta también los mixtos", STORE,
     "COUNTIF(polaridad = 'positivo') AS a_favor,",
     "COUNTIF(polaridad IN ('positivo', 'mixto')) AS a_favor,"),
    ("confiabilidad: la ficha no trae el conteo", APP,
     "store_confiabilidad.conteo_de_confiabilidad(brand_id, cid))",
     "None)"),
    ("confiabilidad: el conteo sin menciones devuelve ceros", STORE,
     "    if not filas or not int(filas[0].get(\"total\") or 0):\n        return None\n    return {k: int(filas[0][k] or 0) for k in claves}",
     "    if not filas:\n        return None\n    return {k: int(filas[0][k] or 0) for k in claves}"),
    ("recomendación: las neutras salen por signo y se juntan con las mixtas", STORE,
     "COUNTIF(etiqueta = 'neutra') AS neutras,",
     "COUNTIF(signo = 0) AS neutras,"),
    ("recomendación: las mixtas no se cuentan", STORE,
     "COUNTIF(etiqueta = 'mixta') AS mixtas,",
     "0 AS mixtas,"),
    ("recomendación: pierde las pendientes", STORE,
     "COUNTIF(etiqueta = 'pendiente') AS pendientes,\n               COUNT(*) AS total\n        FROM `{TABLA_CONSENSO_RECOMENDACION}`",
     "0 AS pendientes,\n               COUNT(*) AS total\n        FROM `{TABLA_CONSENSO_RECOMENDACION}`"),
    ("estático: el conteo de confiabilidad lee el de recomendación", STORE,
     'self._d.get("conteo_confiabilidad", {})',
     'self._d.get("conteo_recomendacion", {})'),
]

PANTALLA = [
    ("pantalla: el bloque no pinta las mixtas", JS,
     'c.mixtas == null ? null : par("mix", c.mixtas, c.mixtas === 1 ? "mixta" : "mixtas"), ',
     ""),
    ("pantalla: el cuadrito de mixtas no tiene el amarillo del panel", CSS,
     ".ficha .cuenta .k.mix { background: var(--marca-mencion);",
     ".ficha .cuenta .k.mix { background: var(--div-0);"),
]

if __name__ == "__main__":
    pantalla = "--pantalla" in sys.argv
    if pantalla:
        M.MUTANTES = PANTALLA
        M.TESTS = ["tests/api/panel/test_ficha_pintada.py", "-k", "confiabilidad_cuenta_las_menciones"]
    else:
        M.MUTANTES = SERVIDOR
        M.TESTS = ["tests/api/panel/test_ficha_c22.py"]
    sys.exit(M.main([a for a in sys.argv[1:] if a != "--pantalla"]))
