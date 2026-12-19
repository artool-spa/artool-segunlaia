"""Arnés de mutación de la marca en cada categoría y de «Grupos o Holdings»
fuera del ranking y de los conteos.

NO es un test: se corre a mano,

    PYTHONPATH=. python tests/scoring/mutacion_multicategoria.py [--solo ID] [--informe]

Reutiliza la mecánica de `mutacion_alias_v6.py`. «SOBREVIVE» = todo sigue en
verde: ahí falta un test. Los mutantes `*-viejo` devuelven UN script a la
agrupación de antes (`brand.category_id`) sin tocar el módulo compartido:
prueban que el test de ESE script mira la agrupación, no solo el helper.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "mutacion_alias_v6", Path(__file__).with_name("mutacion_alias_v6.py"))
V6 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(V6)

C = RAIZ / "segunlaia" / "scoring" / "categorias.py"
S = RAIZ / "scripts"
PROPIOS = "tests/scoring/test_multicategoria_scoring.py"
V6.PROPIOS = PROPIOS
V6.TESTS = [PROPIOS]

#: La agrupación de antes de las marcas multicategoría: la categoría principal, grupos incluida.
VIEJA = ("{c: [b.brand_id for b in brands if b.category_id == c] "
         "for c in dict.fromkeys(b.category_id for b in brands)}")
NUEVA = "CAT.marcas_por_categoria(brands, categorias)"

V6.MUTANTES = [
    ("C1", C, "c for c in marca.category_ids if not",
     "c for c in marca.category_ids[:1] if not",
     "solo la categoría principal (marca en cada categoría deshecha en el helper)"),
    ("C2", C, "if not categorias[c].es_grupos)", "if True)",
     "«Grupos o Holdings» vuelve al ranking"),
    ("C3", C, "    if faltan:\n", "    if False:\n",
     "categoría desconocida sin mensaje propio"),
    ("C4", C, "salida.setdefault(c, []).append(m.brand_id)",
     "salida.setdefault(c, []).insert(0, m.brand_id)",
     "orden dentro de la categoría distinto del YAML"),
    ("C4b", C, "salida.setdefault(c, []).append(m.brand_id)",
     "salida.setdefault(c, []).append(m.brand_id) if m is not marcas[-1] "
     "else None",
     "se cae la última marca del YAML (¿el control de «lo mismo que antes» "
     "puede fallar?)"),
    ("C5", C, "    if len(pares) != len(set(pares)):",
     "    if False:", "verificar: no detecta un par repetido"),
    ("C6", C, "    if set(pares) != esperados:", "    if False:",
     "verificar: no detecta pares faltantes ni sobrantes"),
    ("C7", C, "        verificar([f for f in fichas if f.category_id == cat], "
              "set(marcas))", "        pass",
     "verificar: no corre las invariantes por categoría"),
    ("D1", S / "dimension_alpha.py", f"por_cat = {NUEVA}\n    corpus = cargar_corpus(",
     f"por_cat = {VIEJA}\n    corpus = cargar_corpus(", "dimension_alpha-viejo (consulta de polaridades)"),
    ("D1b", S / "dimension_alpha.py", f"por_cat = {NUEVA}\n    # `rubros`",
     f"por_cat = {VIEJA}\n    # `rubros`", "dimension_alpha-viejo (calcular)"),
    ("D3", S / "dimension_alpha.py", "        rs = [r for _, r in corpus[cat]]",
     "        rs = [r for _, r in corpus[min(por_cat)]]",
     "dimension_alpha: x se puntúa con el corpus de una sola categoría"),
    ("D2", S / "dimension_alpha.py",
     "    CAT.verificar_por_categoria(fichas, por_cat)\n", "",
     "dimension_alpha no verifica el universo (guardia redundante)"),
    ("P1", S / "poblar_indice.py",
     "pares = len({(x['category_id'], x['brand_id']) for x in comp})",
     "pares = len({x['brand_id'] for x in comp})",
     "poblar_indice cuenta marcas en vez de pares"),
    ("A1", S / "visibilidad_alpha.py", f"por_categoria = {NUEVA}",
     f"por_categoria = {VIEJA}", "visibilidad_alpha-viejo"),
    ("A2", S / "visibilidad_alpha.py",
     "            por_cat[cat], por_categoria.get(cat, []), pesos=w,",
     "            por_cat[min(por_cat)], por_categoria.get(cat, []), pesos=w,",
     "visibilidad_alpha: x se puntúa con el corpus de una sola categoría"),
    ("R1", S / "piso_ruido_alpha.py",
     "por_cat = CAT.marcas_por_categoria(*CAT.cargar_universo(DATA_DIR))",
     "brands = CAT.cargar_universo(DATA_DIR)[0]\n    por_cat = " + VIEJA,
     "piso_ruido_alpha-viejo"),
    ("S1", S / "sensibilidad_pesos.py", f"por_cat = {NUEVA}",
     f"por_cat = {VIEJA}", "sensibilidad_pesos-viejo"),
    ("S2", S / "sensibilidad_pesos.py",
     "rs = [r for _, r in por_categoria[cat]]",
     "rs = [r for _, r in por_categoria[min(por_cat)]]",
     "sensibilidad: x se puntúa con el corpus de una sola categoría"),
    ("F1", S / "delta_formula.py", f"marcas_de = {NUEVA}",
     f"marcas_de = {VIEJA}", "delta_formula-viejo"),
    ("O1", S / "polaridad_export_oro.py",
     'r["categoria"] in propias.get(r["brand_id"], ())',
     'r["categoria"] == (propias.get(r["brand_id"]) or ("",))[0]',
     "export_oro: categoría propia = solo la principal"),
    ("O2", S / "polaridad_export_oro.py",
     "propias = {b.brand_id: CAT.categorias_puntuables(b, por_id)",
     "propias = {b.brand_id: b.category_ids",
     "export_oro: «Grupos o Holdings» cuenta como categoría propia"),
    ("J1", S / "juez_desambiguacion.py",
     "                    if c is None or not c.es_grupos]",
     "                    if True]", "juez: «Grupos o Holdings» como sector"),
    ("J2", S / "juez_desambiguacion.py",
     "                    for cid in b.category_ids\n",
     "                    for cid in b.category_ids[:1]\n",
     "juez: solo la categoría principal en el prompt"),
]

if __name__ == "__main__":
    raise SystemExit(V6.main())
