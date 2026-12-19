"""Arnés de mutación de la clase de duda y la fila hermana.

NO es un test (el nombre no empieza con `test_`): se corre a mano,

    PYTHONPATH=. python tests/scoring/mutacion_dudosa_tipo.py [--solo ID] [--informe]

Reutiliza la mecánica de `mutacion_alias_v6.py` (restaura el archivo SIEMPRE,
fecha nueva en cada escritura, caché de bytecode propia). «SOBREVIVE» = todo
sigue en verde: ahí falta un test. No correr dos arneses a la vez: mutan
archivos en sitio.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "mutacion_alias_v6", Path(__file__).with_name("mutacion_alias_v6.py"))
V6 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(V6)

M = RAIZ / "segunlaia" / "scoring" / "menciones.py"
B = RAIZ / "segunlaia" / "scoring" / "menciones_bq.py"
D = RAIZ / "segunlaia" / "scoring" / "dudosas.py"
P = RAIZ / "segunlaia" / "scoring" / "polaridad_bq.py"
PROPIOS = "tests/scoring/test_dudosa_tipo.py"
V6.PROPIOS = PROPIOS
V6.TESTS = [PROPIOS, "tests/scoring/test_doble_nombramiento.py",
            "tests/scoring/test_alias_por_categoria.py",
            "tests/scoring/test_doble_nombramiento_cuenta.py"]

_GRUPO = ("(x.run_id, x.response_id, x.matcher_version, x.pos_char)\n"
          "             == (d.run_id, d.response_id, d.matcher_version, d.pos_char)]")

V6.MUTANTES = [
    # --- matcher
    ("T1", M, "tipos = {b: TIPO_NOMBRE_LARGO for b in dudosas}",
     "tipos = {b: TIPO_ALIAS_COMPARTIDO for b in dudosas}",
     "la regla 9 sale con el tipo de la regla 10"),
    ("T2", M, "tipos.update({b: TIPO_ALIAS_COMPARTIDO",
     "tipos.update({b: TIPO_NOMBRE_LARGO",
     "la regla 10 sale con el tipo de la regla 9"),
    ("T3", M, "for b in dudosas if b not in tipos})", "for b in dudosas})",
     "la regla 10 pisa el tipo de una fila ya dudosa por la regla 9"),
    ("T4", M, "dudosa_tipo=tipos.get(brand_id),", "dudosa_tipo=None,",
     "el matcher no guarda el tipo"),
    ("T5", M, "dudosa_tipo=tipos.get(brand_id),",
     "dudosa_tipo=tipos.get(brand_id) or TIPO_NOMBRE_LARGO,",
     "una fila sin duda sale con tipo"),
    ("T6", M, 'TIPO_ALIAS_COMPARTIDO = "alias_compartido"',
     'TIPO_ALIAS_COMPARTIDO = "alias"', "cambia el valor del tipo"),
    ("T7", M, 'TIPO_NOMBRE_LARGO = "nombre_largo"',
     'TIPO_NOMBRE_LARGO = "larga"', "cambia el valor del tipo"),
    ("T8", M, "tipos: dict[str, str] = {}\n        if self._config.suprimir_solapes:",
     "tipos: dict[str, str] = {}\n        if False:",
     "sin solapes (rama completa) no hay duda ni tipo"),
    # --- columna, MERGE y fila
    ("B1", B, '        f["dudosa_tipo"] = m.dudosa_tipo\n', "",
     "la fila C10 no lleva el tipo"),
    ("B2", B, '    {"name": "dudosa_tipo", "type": "STRING", "mode": "NULLABLE"},\n',
     "", "el esquema no declara la columna"),
    ("B3", B, "S.dudosa_por, S.dudosa_tipo", "S.dudosa_por, S.dudosa_por",
     "el MERGE copia dudosa_por en dudosa_tipo"),
    ("B4", B, "confianza, dudosa_por, dudosa_tipo\n", "confianza, dudosa_por\n",
     "el MERGE no inserta la columna"),
    ("B5", B, '"dudosa_tipo": "scripts/ddl/2026-10-09_menciones_dudosa_tipo.sql"',
     '"dudosa_tipo": "scripts/ddl/2026-10-08_menciones_dudosa_por.sql"',
     "el error manda a aplicar el DDL equivocado"),
    ("B6", B, "DDL_DE_COLUMNA[c] for c in faltan)", "DDL_DE_COLUMNA[c] for c in DDL_DE_COLUMNA)",
     "el error lista DDL que no faltan"),
    # --- lector de dudosas y fila hermana
    ("D1", D, "dudosa_tipo=m.dudosa_tipo)", "dudosa_tipo=None)",
     "`Dudosa` pierde el tipo de la mencion"),
    ("D2", D, "    if d.dudosa_tipo != TIPO_ALIAS_COMPARTIDO:\n        return None\n",
     "", "una nombre_largo o sin tipo puede tener hermana"),
    ("D3", D, "if len(grupo) != 2:", "if len(grupo) < 2:",
     "con tres marcas en el tramo se elige una hermana"),
    ("D4", D, "or otra.dudosa_por != d.brand_id", "or False",
     "la hermana no tiene que apuntarme"),
    ("D5", D, "d.dudosa_por != otra.brand_id", "False",
     "yo no tengo que apuntar a la hermana"),
    ("D6", D, _GRUPO,
     "(x.run_id, x.response_id, x.matcher_version)\n"
     "             == (d.run_id, d.response_id, d.matcher_version)]",
     "la hermana puede ser de otra aparicion (pos_char)"),
    ("D7", D, _GRUPO,
     "(x.run_id, x.response_id, x.pos_char)\n"
     "             == (d.run_id, d.response_id, d.pos_char)]",
     "la hermana puede ser de otra version de matcher"),
    ("D8", D, _GRUPO,
     "(x.run_id, x.matcher_version, x.pos_char)\n"
     "             == (d.run_id, d.matcher_version, d.pos_char)]",
     "la hermana puede ser de otra respuesta"),
    ("D9", D, "x for x in dudosas\n             if x.dudosa_tipo == TIPO_ALIAS_COMPARTIDO\n             and ",
     "x for x in dudosas\n             if x.dudosa_tipo is not None\n             and ",
     "una dudosa de otra clase en el tramo cuenta para el grupo"),
    ("D10", D, "otra = next((x for x in grupo if x.brand_id != d.brand_id), None)",
     "otra = next((x for x in grupo if x.brand_id == d.brand_id), None)",
     "la hermana es ella misma"),
    # --- vista
    ("V1", P, " AND h.dudosa_por = m.brand_id", "",
     "la vista no exige reciprocidad"),
    ("V2", P, "m.n_en_el_tramo = 2", "m.n_en_el_tramo >= 2",
     "la vista da hermana con tres marcas"),
    ("V3", P, "AND h.pos_char = m.pos_char\n     AND h.brand_id", "AND h.brand_id",
     "la vista no exige la misma aparicion"),
    ("V4", P, "     AND h.matcher_version = m.matcher_version AND h.pos_char",
     "     AND h.pos_char", "la vista cruza versiones de matcher"),
    ("V5", P, "AND h.dudosa_tipo = 'alias_compartido'\n  )",
     "\n  )", "la vista acepta hermana de otra clase"),
    ("V6", P, 'if "ancla_hermana_id" not in cruda:', 'if "dudosa_por" not in cruda:',
     "migrar no recrea la vista que solo trae dudosa_por"),
    ("V7", P, 'for c in ("dudosa_por", "dudosa_tipo") if c not in existentes]',
     'for c in ("dudosa_por",) if c not in existentes]',
     "migrar no pide la columna dudosa_tipo"),
    ("V8", P, 'if "ancla_hermana_id" not in vigente:', 'if "dudosa_por" not in vigente:',
     "migrar no recrea la vista vigente que solo trae dudosa_por"),
    ("V9", P, '    "dudosa_por", "dudosa_tipo", "ancla_hermana_id")',
     '    "dudosa_por", "dudosa_tipo")', "la vista no expone la hermana"),
]

if __name__ == "__main__":
    raise SystemExit(V6.main())
