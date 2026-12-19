"""Mutación de la jerarquía de marcas, las varias categorías y la huella.

    PYTHONPATH=. .venv/bin/python tests/mutacion_jerarquia.py

Aplica cada mutante sobre el archivo real, corre los tests que lo deben
matar y restaura el archivo SIEMPRE (también ante Ctrl-C). Reporta:

- mutantes muertos / vivos (un vivo es un hueco de los tests);
- tests VISTOS FALLAR (algún mutante los puso en rojo) y tests NACIDOS
  VERDES (ningún mutante los tocó: no hay evidencia de que puedan fallar).

No es un test de la suite (el nombre no empieza con `test_`): modifica
archivos del árbol y no debe correr en paralelo con nada que los lea.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
CONFIG = "segunlaia/config.py"
HUELLA = "segunlaia/universo_version.py"
TESTS = ["tests/test_multicategoria_madre.py", "tests/test_universo_version.py"]

# (nombre, archivo, texto original, texto mutado)
MUTANTES = [
    # --- ciclos y jerarquía ---
    ("ciclos: no se detectan", CONFIG,
     "            if actual in camino:\n",
     "            if actual in camino:\n                break\n"),
    ("ciclos: se marca todo el camino como sano antes de recorrerlo", CONFIG,
     "        while actual is not None and actual not in sin_ciclo:",
     "        sin_ciclo.add(b.brand_id)\n"
     "        while actual is not None and actual not in sin_ciclo:"),
    ("autorreferencia aceptada", CONFIG,
     "        if b.marca_madre == b.brand_id:",
     "        if False:"),
    ("madre inexistente aceptada", CONFIG,
     "        if b.marca_madre not in por_id:",
     "        if False:"),
    ("madre sin categoría especial aceptada", CONFIG,
     "        if not any(por_cat[c].es_grupos for c in madre.category_ids):",
     "        if False:"),
    ("madre como lista aceptada", CONFIG,
     "            marca_madre=_madre_de_la_fila(b),",
     "            marca_madre=b.get(\"marca_madre\"),"),
    ("categoría inexistente aceptada", CONFIG,
     "        faltan = [c for c in b.category_ids if c not in por_cat]",
     "        faltan = []"),
    ("sin validación cruzada con el YAML vecino", CONFIG,
     "        if vecino.exists():",
     "        if False:"),
    ("lista de categorías: repetidas aceptadas", CONFIG,
     "        if len(ids) != len(set(ids)):\n            raise AlphaConfigError(\n"
     "                f\"marca {bid!r}: categoría repetida",
     "        if False:\n            raise AlphaConfigError(\n"
     "                f\"marca {bid!r}: categoría repetida"),
    ("lista de categorías: vacía aceptada", CONFIG,
     "        if not isinstance(ids, list) or not ids:",
     "        if not isinstance(ids, list):"),
    ("las dos formas juntas aceptadas", CONFIG,
     "    if \"category_ids\" in b and \"category_id\" in b:",
     "    if False:"),
    ("la especial puede quedar como principal", CONFIG,
     "    if por_cat is None:\n        return ids\n    preguntables",
     "    if True:\n        return ids\n    preguntables"),
    ("dos categorías de grupos aceptadas", CONFIG,
     "    if len(grupos) > 1:",
     "    if len(grupos) > 2:"),
    ("especial desconocido aceptado", CONFIG,
     "            if especial not in CATEGORIAS_ESPECIALES:",
     "            if False:"),
    # --- exclusión de la categoría especial ---
    ("expand: tareas de categoría para la especial", CONFIG,
     "                for category in preguntables:",
     "                for category in categories:"),
    ("conteo: per_category incluye la especial", CONFIG,
     "        for c in categorias_preguntables(categories)\n    }",
     "        for c in categories\n    }"),
    ("conteo por categoría: la especial espera 4", CONFIG,
     "    especial «Grupos o Holdings» da 0.\"\"\"\n"
     "    if not category.preguntable:\n        return 0\n",
     "    especial «Grupos o Holdings» da 0.\"\"\"\n"),
    ("conteo por marca: la especial espera preguntas", CONFIG,
     "    `expected_alpha_counts` sobre `categorias_de_pregunta`.\"\"\"\n"
     "    if not category.preguntable:\n        return 0\n",
     "    `expected_alpha_counts` sobre `categorias_de_pregunta`.\"\"\"\n"),
    ("categorias_de_pregunta incluye la especial", CONFIG,
     "    preguntables = [by_id[c] for c in brand.category_ids\n"
     "                    if by_id[c].preguntable]",
     "    preguntables = [by_id[c] for c in brand.category_ids]"),
    ("brazo sin búsqueda: per_category incluye la especial", CONFIG,
     "    per_category = {c.category_id: 0 for c in categorias_preguntables(categories)}",
     "    per_category = {c.category_id: 0 for c in categories}"),
    ("categorias_preguntables devuelve todas", CONFIG,
     "    return [c for c in categories if c.preguntable]",
     "    return list(categories)"),
    # --- varias categorías ---
    ("constante en False ignorada: pregunta por cada categoría", CONFIG,
     "    if PREGUNTAS_DE_MARCA_POR_CATEGORIA:\n        return preguntables\n",
     "    if True:\n        return preguntables\n"),
    ("constante en True sin category_id: colisión de response_id", CONFIG,
     "                                     or PREGUNTAS_DE_MARCA_POR_CATEGORIA\n",
     ""),
    ("histograma: solo la principal", CONFIG,
     "                     for category in categorias_de_pregunta(brand, by_id)\n"
     "                     for registro",
     "                     for category in categorias_de_pregunta(brand, by_id)[-1:]\n"
     "                     for registro"),
    # --- huella ---
    ("huella: una categoría se serializa como lista", HUELLA,
     "    return ids[0] if len(ids) == 1 else ids",
     "    return ids"),
    ("huella: la lista no se ordena", HUELLA,
     "    ids = sorted(_categorias_de(b))",
     "    ids = list(_categorias_de(b))"),
    ("huella: las categorías extra no entran", HUELLA,
     "    ids = list(getattr(b, \"category_ids\", None) or ())\n    return ids or [b.category_id]",
     "    return [b.category_id]"),
    ("huella: la madre entra siempre (mueve la huella vigente)", HUELLA,
     "        if madre is not None:\n            fila[\"marca_madre\"] = madre",
     "        fila[\"marca_madre\"] = madre"),
    ("huella: la madre no entra", HUELLA,
     "        if madre is not None:\n            fila[\"marca_madre\"] = madre",
     "        pass"),
]


def _correr() -> tuple[int, set[str], set[str]]:
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "-rA", *TESTS],
        cwd=RAIZ, capture_output=True, text=True,
        env={"PYTHONPATH": str(RAIZ), "PYTHONDONTWRITEBYTECODE": "1",
             "PATH": "/usr/bin:/bin"})
    salida = r.stdout + r.stderr
    fallados = set(re.findall(r"^(?:FAILED|ERROR) (\S+)", salida, re.M))
    pasados = set(re.findall(r"^PASSED (\S+)", salida, re.M))
    return r.returncode, fallados, pasados


def main() -> int:
    codigo, fallados, todos = _correr()
    if codigo != 0:
        print("La suite de base no está verde; no se muta sobre rojo:")
        print("\n".join(sorted(fallados)))
        return 2
    vistos_fallar: set[str] = set()
    vivos, muertos = [], []
    for nombre, archivo, original, mutado in MUTANTES:
        ruta = RAIZ / archivo
        texto = ruta.read_text(encoding="utf-8")
        if texto.count(original) != 1:
            print(f"!! {nombre}: el texto original aparece "
                  f"{texto.count(original)} veces; el mutante no se aplica")
            return 2
        try:
            ruta.write_text(texto.replace(original, mutado), encoding="utf-8")
            codigo, fallados, _ = _correr()
        finally:
            ruta.write_text(texto, encoding="utf-8")
        if codigo != 0:
            muertos.append(nombre)
            vistos_fallar |= fallados
            print(f"muerto  {nombre}  ({len(fallados)} tests en rojo)")
        else:
            vivos.append(nombre)
            print(f"VIVO    {nombre}")
    nacidos_verdes = sorted(todos - vistos_fallar)
    print(f"\nmutantes: {len(muertos)} muertos de {len(MUTANTES)}; "
          f"vivos: {len(vivos)}")
    print(f"tests: {len(todos)} en total; vistos fallar "
          f"{len(todos & vistos_fallar)}; nacidos verdes {len(nacidos_verdes)}")
    for t in nacidos_verdes:
        print(f"  nacido verde: {t}")
    return 1 if vivos else 0


if __name__ == "__main__":
    sys.exit(main())
