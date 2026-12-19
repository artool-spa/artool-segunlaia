"""Mutación de la lista de categorías del panel (C22 §6).

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_categorias_visibles.py
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_categorias_visibles.py --solo 7
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_categorias_visibles.py --seco

Aplica cada mutante sobre el archivo real, corre `test_categorias_visibles.py` y
restaura el archivo SIEMPRE. `--solo ID` confirma que un vivo se aplicó. Un
mutante cuyo texto original no aparece EXACTAMENTE una vez aborta la corrida.
Modifica el árbol: no correr en un checkout compartido.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
P = "segunlaia/api/panel/"
STORE, APP = P + "store.py", P + "app.py"
TESTS = ["tests/api/panel/test_categorias_visibles.py"]

#: Sin mutantes de la grilla (`_listada` en `/api/grilla` y el conteo de «en
#: varias»): el almacén ya recorta a lo publicado, así que quitar ese filtro
#: es un mutante equivalente. El recorte lo matan los mutantes «almacén» de
#: `mutacion_rubro_no_publicado.py`.
MUTANTES = [
    ("lista: falta una de las listadas", STORE,
     '    "tiendas-departamento", "transmision-electrica")',
     '    "transmision-electrica")'),
    ("lista: sobra una categoría", STORE,
     '    "afp", "aerolineas", "banca", "clinicas",', '    "afp", "aerolineas", "banca", "universidades", "clinicas",'),
    ("lista: otro orden", STORE,
     '    "forestal-celulosa", "generacion-electrica", "isapres", "mineria",',
     '    "forestal-celulosa", "isapres", "generacion-electrica", "mineria",'),
    ("lista: el almacén no la declara", STORE,
     "        categorias_listadas: tuple[str, ...] | None = CATEGORIAS_LISTADAS,",
     "        categorias_listadas: tuple[str, ...] | None = None,"),
    ("lista: el almacén pierde lo que se le pide", STORE,
     "        self.categorias_listadas = categorias_listadas\n        #: Lo único que trae",
     "        self.categorias_listadas = None\n        #: Lo único que trae"),
    ("selector: no filtra", APP,
     "        cats = [c for c in cats if _listada(c.get(\"category_id\"))]",
     "        cats = list(cats)"),
    ("selector: no ordena como la grilla", APP,
     "            cats.sort(key=lambda c: tuple(_ORDEN_DE_LISTA).index(c[\"category_id\"]))",
     "            cats.sort(key=lambda c: c[\"category_id\"])"),
    ("selector: filtra al revés", APP,
     "        cats = [c for c in cats if _listada(c.get(\"category_id\"))]",
     "        cats = [c for c in cats if not _listada(c.get(\"category_id\"))]"),
    ("selector: la procedencia sale solo de la lista", APP,
     "        fechas = [c.pop(\"calculado_at\", None) for c in cats]",
     "        cats = [c for c in cats if _listada(c.get(\"category_id\"))]\n        fechas = [c.pop(\"calculado_at\", None) for c in cats]"),
    ("lista: sin lista declarada se oculta todo", APP,
     "    return _LISTADAS is None or category_id in _LISTADAS",
     "    return _LISTADAS is not None and category_id in _LISTADAS"),
    ("ficha: la categoría no listada responde", STORE,
     "                 if not solo_publicadas or self.categorias_publicadas is None\n",
     "                 if True or self.categorias_publicadas is None\n"),
    ("chips: la marca muestra también las categorías no listadas", STORE,
     "            (f for f in self._filas() if f[\"brand_id\"] == brand_id),",
     "            (f for f in self._filas(solo_publicadas=False) if f[\"brand_id\"] == brand_id),"),

]


def _correr(tests):
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rA", *tests],
        cwd=RAIZ, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(RAIZ), "PYTHONDONTWRITEBYTECODE": "1",
             "PANEL_DIMENSION_VIVA": "", "GOOGLE_APPLICATION_CREDENTIALS": "/nonexistente"})
    salida = r.stdout + r.stderr
    return (r.returncode, set(re.findall(r"^(?:FAILED|ERROR) (\S+)", salida, re.M)),
            set(re.findall(r"^PASSED (\S+)", salida, re.M)))


def main(argv):
    solo = None
    if "--solo" in argv:
        solo = int(argv[argv.index("--solo") + 1])
        if not 1 <= solo <= len(MUTANTES):
            print(f"ID fuera de rango (1…{len(MUTANTES)})")
            return 2
    for nombre, archivo, original, _ in MUTANTES:
        n = (RAIZ / archivo).read_text(encoding="utf-8").count(original)
        if n != 1:
            print(f"!! {nombre}: el texto a mutar aparece {n} veces")
            return 2
    if "--seco" in argv:
        print(f"{len(MUTANTES)} mutantes, todos con su texto único.")
        return 0
    codigo, fallados, todos = _correr(TESTS)
    if codigo != 0:
        print("La suite de base no está verde; no se muta sobre rojo:")
        print("\n".join(sorted(fallados)))
        return 2
    vistos, vivos, muertos = set(), [], []
    for i, (nombre, archivo, original, mutado) in enumerate(MUTANTES, 1):
        if solo is not None and i != solo:
            continue
        ruta = RAIZ / archivo
        texto = ruta.read_text(encoding="utf-8")
        try:
            nuevo = texto.replace(original, mutado)
            ruta.write_text(nuevo, encoding="utf-8")
            if solo is not None:
                veces = nuevo.count(mutado) if mutado else int(nuevo != texto)
                print(f"[{i}] aplicado: el archivo {'cambió' if nuevo != texto else 'NO cambió'}; "
                      f"el texto mutado aparece {veces} veces en {archivo}")
            codigo, fallados, _ = _correr(TESTS)
        finally:
            ruta.write_text(texto, encoding="utf-8")
        if codigo != 0:
            muertos.append(nombre)
            vistos |= fallados
            print(f"muerto  [{i}] {nombre}  ({len(fallados)} tests en rojo)")
        else:
            vivos.append(nombre)
            print(f"VIVO    [{i}] {nombre}")
    if solo is not None:
        return 1 if vivos else 0
    verdes = sorted(todos - vistos)
    print(f"\nmutantes: {len(muertos)} muertos de {len(MUTANTES)}; vivos: {len(vivos)}")
    print(f"tests: {len(todos)} en total; vistos fallar {len(todos & vistos)}; "
          f"nacidos verdes {len(verdes)}")
    for t in verdes:
        print(f"  nacido verde: {t}")
    return 1 if vivos else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
