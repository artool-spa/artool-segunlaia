"""Arnés de mutación de la fuente de apariciones y de la regla de atribución.

NO es un test (el nombre no empieza con `test_`): se corre a mano,

    PYTHONPATH=. python tests/scoring/mutacion_atribucion_fuente.py \
        [--seco] [--solo ID]

Aplica de a uno cada mutante sobre su archivo, corre los tests que deberían
verlo y restaura el archivo SIEMPRE (`finally`). Reporta por separado:

* muerto: algún test falló con el mutante aplicado;
* SOBREVIVE: aplicado y todos los tests en verde (falta un test);
* NO APLICADO: el texto a mutar aparece 0 o más de 1 vez; el mutante no
  corrió y no dice nada de los tests.

`--informe` corre cada mutante sin `-x` y declara cada test de `NUEVOS` como
«visto fallar» (algún mutante lo hizo fallar) o «nacido verde» (ninguno).

`--seco` solo comprueba que cada texto aparezca exactamente una vez, sin
correr tests. `test_atribucion_viva.py` necesita BigQuery (ADC): sin
credenciales se salta y los mutantes que solo él ve sobreviven.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
ATR = RAIZ / "segunlaia" / "scoring" / "atribucion.py"
SUP = RAIZ / "segunlaia" / "scoring" / "supresiones.py"
FOR = RAIZ / "segunlaia" / "scoring" / "formula.py"
DIM = RAIZ / "scripts" / "dimension_alpha.py"
VIS = RAIZ / "scripts" / "visibilidad_alpha.py"
POL = RAIZ / "segunlaia" / "scoring" / "polaridad_bq.py"
T_VISTA = ("tests/scoring/test_vista_viva.py::"
           "test_generacion_la_vista_fijada_toma_la_duda_solo_de_su_generacion")
T_PY = "tests/scoring/test_atribucion.py"
T_BQ = "tests/scoring/test_atribucion_viva.py"
T_CONF = "tests/scoring/test_confiabilidad_signo.py"
AMBOS = [T_PY, T_BQ]
#: Los tests de este frente fuera de `AMBOS`, para `--informe`.
NUEVOS_FUERA = [
    T_VISTA,
    T_CONF + "::test_con_conf_f3_una_eliminada_en_el_corpus_detiene_el_calculo",
    T_CONF + "::test_mencion_eliminada_no_cuenta_ni_ocupa_posicion_sin_regla_de_atribucion",
    T_CONF + "::TestEsUnaFormulaNueva::test_las_dimensiones_se_calculan_con_la_regla_de_atribucion",
    "tests/scoring/test_doble_nombramiento_cuenta.py::TestVisibilidad::test_con_regla_de_atribucion_lee_las_apariciones",
    "tests/scoring/test_doble_nombramiento_cuenta.py::TestVisibilidad::test_con_regla_de_atribucion_y_sin_solapes_levanta",
    "tests/scoring/test_doble_nombramiento_cuenta.py::TestSensibilidadDePesos::test_la_vigente_lee_las_apariciones",
]

# (id, archivo, antes, después, tests, por qué)
MUTANTES = [
    ("A1", ATR, "      AND ya.ancla_id IS NULL\n", "\n", AMBOS,
     "sin el anti-join: la creación y la fila del matcher en la misma ancla "
     "cuentan dos veces"),
    ("A2", SUP, "ORDER BY a.pos_char, a.ancla_id) = 1",
     "ORDER BY a.pos_char DESC, a.ancla_id) = 1", AMBOS,
     "MIN→MAX: con dos anclas de la marca queda la de mayor pos_char"),
    ("A3", ATR, "      WHERE run_id = @run_id\n      QUALIFY",
     "      WHERE run_id = @run_id AND estado != 'retirada'\n      QUALIFY",
     AMBOS, "olvida la retirada: se filtra antes del ROW_NUMBER y la "
            "decisión retirada sigue vigente"),
    ("A4", ATR, "      AND p.largo IS NOT NULL AND p.largo > 0\n",
     "      AND IFNULL(p.largo, 1) > 0\n", AMBOS,
     "un «es la marca» con largo nulo crea una mención"),
    ("A5", FOR, '        if self.regla_atribucion is not None:\n'
                '            d["regla_atribucion"] = '
                'self.regla_atribucion.como_dict()\n', "", AMBOS,
     "regla_atribucion fuera de canonico(): vis-f3 y vis-f2 sin regla "
     "comparten huella"),
    ("A6", DIM, "                    if con_regla_atribucion:\n",
     "                    if False:\n", AMBOS + [T_CONF],
     "sin la guardia: con conf-f3 una eliminada del corpus se descuenta "
     "en silencio"),
    ("A7", ATR, "    return origen == ORIGEN_MATCHER and dudosa_por is None\n",
     "    return origen == ORIGEN_MATCHER\n", AMBOS,
     "cuenta(): una dudosa sin decidir cuenta"),
    ("A8", ATR, "f\"ELSE (origen = '{ORIGEN_MATCHER}' AND dudosa_por IS NULL)",
     "f\"ELSE (origen = '{ORIGEN_MATCHER}'", AMBOS,
     "el CASE del SQL deja contar a la dudosa sin decidir"),
    ("A9", ATR, "      AND p.ancla_id = {ancla_p}\n", "", AMBOS,
     "una creación cuyas coordenadas no calzan con su ancla crea igual"),
    ("A10", ATR, "     AND r.level = 'category' AND r.status = 'ok'\n",
     "     AND r.status = 'ok'\n", AMBOS,
     "las apariciones incluyen respuestas de nivel marca"),
    ("A11", VIS, "    if despues.version != antes.version:\n",
     "    if False:\n", AMBOS,
     "no compara las decisiones de antes y de después del corpus"),
    ("A12", DIM, "                          supresiones=decisiones)",
     "                          supresiones=None)", AMBOS,
     "el dimension_id no lleva las decisiones aplicadas"),
    ("A13", ATR, "        crudo = \"\\n\".join(f\"{a}|{d}|{'' if l is None else l}\"",
     "        crudo = \"\\n\".join(f\"{a}|{d}\"", AMBOS,
     "la huella ignora el largo de una creación"),
    ("A14", ATR, "        f\"WHEN {alias}.alcance = '{ALCANCE}' AND {alias}.estado = '{e}' \"",
     "        f\"WHEN {alias}.estado = '{e}' \"", AMBOS,
     "una última fila de alcance par/alias se lee como decisión"),
    ("A15", VIS, "    con_atribucion = formula.regla_atribucion is not None\n",
     "    con_atribucion = False\n", AMBOS,
     "vis-f3 lee la fuente de vis-f2"),
    ("A16", ATR, "    LEFT JOIN del_matcher ya ON ya.ancla_id = p.ancla_id\n",
     "    LEFT JOIN del_matcher ya ON ya.response_id = p.response_id\n"
     "     AND ya.brand_id = p.brand_id AND ya.pos_char = p.pos_char + 1\n",
     AMBOS, "el anti-join no es por ancla"),
    ("A17", POL, "      WHERE dudosa_por IS NOT NULL{generacion}\n",
     "      WHERE dudosa_por IS NOT NULL\n", [T_PY, T_VISTA],
     "la vista fijada toma la duda de cualquier generación"),
    ("A18", ATR, "    if origen == ORIGEN_PERSONA:\n        return \"asignada\"\n"
                 "    if decision == ES_LA_MARCA:\n        return \"es_la_marca\"\n",
     "    if decision == ES_LA_MARCA:\n        return \"es_la_marca\"\n"
     "    if origen == ORIGEN_PERSONA:\n        return \"asignada\"\n",
     [T_PY], "estado(): una asignada se muestra como «es la marca»"),
    ("A19", ATR, "    if dudosa_por is not None:\n        return \"dudosa\"\n"
                 "    if sospecha:\n        return \"sospecha\"\n",
     "    if sospecha:\n        return \"sospecha\"\n"
     "    if dudosa_por is not None:\n        return \"dudosa\"\n",
     [T_PY], "estado(): una dudosa sospechada se muestra como sospecha (que cuenta)"),
    ("A20", ATR, "    if juzgada:\n        return \"acordada\"\n", "", [T_PY],
     "estado(): una juzgada sin sospecha sale «sin juicio»"),
]


def correr(tests: list[str], todos: bool = False) -> tuple[bool, str]:
    r = subprocess.run(
        [sys.executable, "-m", "pytest", *tests, *([] if todos else ["-x"]),
         "-q", "--tb=no", "-rf",
         "-p", "no:cacheprovider"],
        cwd=RAIZ, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(RAIZ), "PYTHONPYCACHEPREFIX": "",
             "PYTHONDONTWRITEBYTECODE": "1"})
    return r.returncode == 0, r.stdout or ""


def main() -> int:
    solo = sys.argv[sys.argv.index("--solo") + 1] if "--solo" in sys.argv else None
    seco = "--seco" in sys.argv
    informe = "--informe" in sys.argv
    vistos: set[str] = set()
    elegidos = [m for m in MUTANTES if not solo or m[0] == solo]
    if not seco:
        todos = sorted({t for m in elegidos for t in m[4]})
        ok, salida = correr(todos)
        if not ok:
            print("La línea base NO está en verde; un mutante «muerto» no "
                  "diría nada.\n", salida)
            return 2
    muertos, sobreviven, no_aplicados, aplicables = [], [], [], []
    for ident, archivo, antes, despues, tests, por_que in elegidos:
        original = archivo.read_text(encoding="utf-8")
        veces = original.count(antes)
        if veces != 1:
            no_aplicados.append(ident)
            print(f"{ident:4} NO APLICADO ({veces} veces) {por_que}")
            continue
        if seco:
            aplicables.append(ident)
            print(f"{ident:4} aplicable  {por_que}")
            continue
        try:
            archivo.write_text(original.replace(antes, despues, 1),
                               encoding="utf-8")
            ok, salida = correr(tests + (NUEVOS_FUERA if informe else []),
                                todos=informe)
        finally:
            archivo.write_text(original, encoding="utf-8")
        if ok:
            sobreviven.append(ident)
            print(f"{ident:4} SOBREVIVE  {por_que}")
        else:
            muertos.append(ident)
            fallaron = [l.split(" ")[1] for l in salida.splitlines()
                        if l.startswith("FAILED ")]
            vistos |= set(fallaron)
            print(f"{ident:4} muerto     {por_que}\n       por "
                  f"{', '.join(fallaron[:3]) or '?'}"
                  f"{f' (+{len(fallaron) - 3})' if len(fallaron) > 3 else ''}")
    if seco:
        print(f"\n{len(aplicables)} aplicables; no aplicados: "
              f"{no_aplicados or 'ninguno'}")
        return 1 if no_aplicados else 0
    print(f"\naplicados {len(muertos) + len(sobreviven)} de {len(elegidos)}: "
          f"{len(muertos)} muertos, {len(sobreviven)} sobreviven "
          f"({sobreviven or 'ninguno'}); no aplicados "
          f"{len(no_aplicados)} ({no_aplicados or 'ninguno'})")
    if informe:
        r = subprocess.run(
            [sys.executable, "-m", "pytest", *AMBOS, *NUEVOS_FUERA,
             "--collect-only", "-q", "-p", "no:cacheprovider"], cwd=RAIZ,
            capture_output=True, text=True,
            env={**os.environ, "PYTHONPATH": str(RAIZ)})
        ids = {l.strip() for l in r.stdout.splitlines() if "::" in l}
        print(f"\ntests del frente: {len(ids)}; vistos fallar: "
              f"{len(ids & vistos)}; nacidos verdes: {len(ids - vistos)}")
        for nombre in sorted(ids - vistos):
            print("  nacido verde:", nombre)
    return 1 if sobreviven or no_aplicados else 0


if __name__ == "__main__":
    raise SystemExit(main())
