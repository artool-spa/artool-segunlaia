"""Arnés de mutación del puntaje de grupo.

NO es un test: se corre a mano, de a uno (nunca en paralelo con otro arnés),

    PYTHONPATH=. python tests/scoring/mutacion_grupos.py [--solo ID] [--informe]

Reutiliza la mecánica de `mutacion_alias_v6.py`. «SOBREVIVE» = todo sigue en
verde: ahí falta un test.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "mutacion_alias_v6", Path(__file__).with_name("mutacion_alias_v6.py"))
V6 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(V6)

G = RAIZ / "segunlaia" / "scoring" / "grupos.py"
PROPIOS = "tests/scoring/test_grupos.py"
V6.PROPIOS = PROPIOS
V6.TESTS = [PROPIOS]

V6.MUTANTES = [
    ("G1", G, "            for h in hijas[g]:",
     "            for h in descendientes(g, hijas):",
     "toda la descendencia en vez de las hijas directas"),
    ("G2", G, "            if g in propio:  # madre operativa",
     "            if False:  # madre operativa",
     "la madre operativa no entra"),
    ("G3", G, "                if h in propio:\n",
     "                if h in propio and h not in hijas:\n",
     "la hija que también es madre entra con su puntaje de grupo, no el propio"),
    ("G3b", G, "                elif h in hijas:\n", "                elif False:\n",
     "la hija que solo agrupa no entra"),
    ("G3c", G, "                    if sub is not None:", "                    if True:",
     "la hija sin puntaje propio ni de grupo entra igual"),
    ("G3d", G, "                        por_grupo.append(h)", "                        pass",
     "no se nota qué hijas entran con su puntaje de grupo"),
    ("G3e", G, "                    miembros[h] = propio[h]",
     "                    miembros[h] = propio[h]\n                    por_grupo.append(h)",
     "se marca como «por grupo» a una hija con puntaje propio"),
    ("G4", G, "puntaje=sum(p for _, p in comp) / len(comp)",
     "puntaje=sum(p for _, p in comp)",
     "suma en vez de promedio"),
    ("G5", G, "puntaje=sum(p for _, p in comp) / len(comp)",
     "puntaje=sum(p for _, p in comp) / (len(comp) + 1)",
     "divisor con un miembro de más"),
    ("G6", G, "        if f[\"dimension\"] != dimension:\n            continue\n",
     "", "las filas de otras dimensiones se mezclan"),
    ("G7", G, 'DIMENSIONES_DE_GRUPO: tuple[str, ...] = ("visibilidad", "confiabilidad")',
     'DIMENSIONES_DE_GRUPO: tuple[str, ...] = ("visibilidad",)',
     "D2 sin puntaje de grupo"),
    ("G8", G, "        p = f[\"puntaje\"]\n        if p is None:",
     "        p = f[\"puntaje\"] or None\n        if p is None:",
     "el cero se trata como ausente (levanta o se pierde)"),
    ("G9", G, "            if not miembros:\n                memo[g] = None\n                return None\n",
     "            if not miembros:\n                miembros[g] = 0.0\n",
     "grupo sin marcas con puntaje recibe un 0 inventado"),
    ("G11", G, "    return {b: sum(v) / len(v) for b, v in por_marca.items()}",
     "    return {b: v[0] for b, v in por_marca.items()}",
     "marca multicategoría: solo su primera categoría"),
    ("G12", G, "        por_marca.setdefault(b, []).append(p)\n    return {b: sum(v) / len(v) for b, v in por_marca.items()}",
     "        por_marca.setdefault(b, []).append(p)\n    return {b: sum(v) for b, v in por_marca.items()}",
     "marca multicategoría: suma en vez de promedio"),
    ("G13", G, "    for inicio in padre:  # ciclos", "    for inicio in ():  # ciclos",
     "no detecta ciclos"),
    ("G14", G, "        if b in vistas or b == grupo_id:\n            continue\n",
     "        if b in vistas:\n            continue\n",
     "el propio grupo entra entre sus descendientes (ciclo que lo incluye)"),
    ("G15", G, "        if par in por_par:",
     "        if False:", "fila repetida pasa en silencio"),
    ("G16", G, "        if b.marca_madre not in padre:",
     "        if False:", "madre inexistente pasa en silencio"),
    ("G18", G, "        for g in sorted(hijas):",
     "        for g in sorted(set(hijas) | set(propio)):",
     "toda marca con puntaje se trata como grupo"),
    ("G17", G, "            if r is not None:\n                salida",
     "            if r is not None and len(r.marcas) > 1:\n                salida",
     "un grupo con una sola marca puntuada no aparece"),
]

if __name__ == "__main__":
    raise SystemExit(V6.main())
