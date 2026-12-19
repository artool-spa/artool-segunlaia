"""Arnés de mutación del alias compartido por categoría.

NO es un test (el nombre no empieza con `test_`): se corre a mano,

    PYTHONPATH=. python tests/scoring/mutacion_alias_por_categoria.py [--solo ID] [--informe]

Reutiliza la mecánica de `mutacion_alias_v6.py` (restaura el archivo SIEMPRE,
fecha nueva en cada escritura). «SOBREVIVE» = todo sigue en verde: ahí falta
un test.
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
P = RAIZ / "scripts" / "poblar_menciones.py"
PROPIOS = "tests/scoring/test_alias_por_categoria.py"
V6.PROPIOS = PROPIOS
V6.TESTS = [PROPIOS, "tests/scoring/test_menciones_alias_v6.py",
            "tests/scoring/test_doble_nombramiento.py",
            "tests/scoring/test_menciones.py",
            "tests/scoring/test_menciones_alias_v5.py"]

V6.MUTANTES = [
    ("C1", M, "alias_por_categoria=True),", "alias_por_categoria=False),",
     "alias-v6 no aplica la regla"),
    ("C2", M, "    alias_por_categoria: bool = False\n",
     "    alias_por_categoria: bool = True\n",
     "toda config aplica la regla (v4 y v5 incluidas)"),
    ("C3", M, "if self._config.alias_por_categoria and categoria_id is not _OMITIDA:",
     "if categoria_id is not _OMITIDA:",
     "la regla corre sin que la config la pida"),
    ("C4", M, "if self._config.alias_por_categoria and categoria_id is not _OMITIDA:",
     "if self._config.alias_por_categoria:",
     "omitir la categoria no desactiva la regla"),
    ("C5", M, "if len(ganan) == 1:", "if len(ganan) >= 1:",
     "con varias marcas de la categoria gana una sola (no hay duda)"),
    ("C6", M, "if len(bs) < 2:\n                continue", "if len(bs) < 1:\n                continue",
     "una marca sola con su aparicion tambien entra al grupo"),
    ("C7", M, "categoria in self._brands[b].category_ids]",
     "categoria == self._brands[b].category_id]",
     "solo la categoria principal cuenta (ignora las extra)"),
    ("C8", M, "for b in bs - set(ganan):", "for b in set(ganan):",
     "pierde la que es de la categoria, no las otras"),
    ("C9", M, "nuevas.setdefault(b, rival[b])", "pass",
     "las ambiguas quedan sin marcar como dudosas"),
    ("C10", M, "rival[b] = min(rival.get(b, otra), otra)", "rival[b] = otra",
     "dudosa_por deja de ser determinista (gana la ultima, no la menor)"),
    ("C11", M, "            if limpias:\n                ms = limpias\n",
     "            if False:\n                ms = limpias\n",
     "las apariciones ambiguas cuentan aunque haya limpias"),
    ("C12", M, "            elif dudas:\n                nuevas.setdefault(b, rival[b])",
     "            elif dudas and not limpias and False:\n                nuevas.setdefault(b, rival[b])",
     "variante de C9 (rama muerta)"),
    ("C13", M, "            todos, dudosas = self._separar_solapes(todos)\n"
     "            tipos = {b: TIPO_NOMBRE_LARGO for b in dudosas}\n"
     "            if self._config.alias_por_categoria",
     "            if self._config.alias_por_categoria",
     "la regla corre sin la supresion de solapes (ordena mal / quita solapes)"),
    ("C14", M, "        if category_id:\n            return category_id\n",
     "        if False:\n            return category_id\n",
     "la categoria de una respuesta de categoria se ignora"),
    ("C15", M, "return (marca.category_id or None) if marca else None",
     "return (marca.categorias_extra[-1] if marca.categorias_extra else None) if marca else None",
     "respuesta de marca no usa la categoria principal"),
    ("C16", B, '    if not matcher.config.alias_por_categoria:\n        return {}\n',
     "", "argumentos_de_categoria pasa categoria tambien a v4/v5"),
    ("C17", B, '        extra += ", r.level, r.category_id, r.brand_id"\n',
     "        pass\n", "el SQL no lee las columnas de categoria"),
    ("C18", P, "                             con_categoria=matcher.config.alias_por_categoria,\n",
     "                             con_categoria=False,\n",
     "poblar no pide las columnas de categoria"),
    ("C19", P, "            **MBQ.argumentos_de_categoria(matcher, r))", ")",
     "poblar no pasa la categoria al matcher"),
    ("C20", P, "con_dudosa = (matcher.config.suprimir_solapes\n"
               "                  or matcher.config.alias_por_categoria)",
     "con_dudosa = matcher.config.suprimir_solapes",
     "exp:categoria sin solapes pierde la columna dudosa_por"),
    ("C21", M, 'partes.append("categoria")', 'partes.append("cat")',
     "el token exp: de la regla cambia"),
    ("C22", M, 'alias_por_categoria="categoria" in tokens,',
     "alias_por_categoria=False,", "la inversa del rotulo exp: pierde la regla"),
    ("C23", P, "                               alias_por_categoria=config.alias_por_categoria)",
     "                               )",
     "--sin-reglas-ambiguas apaga la regla sin avisar"),
]

if __name__ == "__main__":
    raise SystemExit(V6.main())
