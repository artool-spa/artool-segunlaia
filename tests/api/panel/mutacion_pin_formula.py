"""Mutación de los pines de fórmula y supresiones del panel.

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_pin_formula.py
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_pin_formula.py --seco
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_pin_formula.py --solo 3

Aplica cada mutante sobre el archivo real, corre los tests de abajo SIN
credenciales (ningún test sale a BigQuery) y restaura el archivo SIEMPRE.
Reporta muertos, vivos y tests vistos fallar contra nacidos verdes.

`--seco` solo comprueba que cada texto original aparece exactamente una vez
(si no, el mutante se aplicaría 0 veces y contaría como vivo sin haberse
probado). `--solo ID` aplica uno e imprime cuántas veces aparece el texto
mutado. No es un test de la suite: modifica el árbol; correr en serie.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
STORE = "segunlaia/api/panel/store.py"
TESTS = ["tests/api/panel/test_pin_de_formula.py",
         "tests/api/panel/test_panel_store.py",
         "tests/api/panel/test_supresiones_en_el_predicado.py",
         "tests/api/panel/test_migracion_a_dimension.py",
         "tests/api/panel/test_confiabilidad.py"]
# Los textos a mutar salen de las constantes del store, para que el próximo
# cambio de pin no deje mutantes que se aplican 0 veces. Importar el store
# no sale a BigQuery.
sys.path.insert(0, str(RAIZ))
from segunlaia.api.panel import store as _S  # noqa: E402


def _otra_huella(pin: str) -> str:
    """El mismo pin con la huella (tras `+f-`/`+u-`) en ceros."""
    return re.sub(r"(?<=[+][fu]-)[0-9a-f]+$",
                  lambda m: "0" * len(m.group()), pin)


_FV = _S.FORMULA_VERSION
_FVM = _S.FORMULA_VERSION_CON_MARGEN
_REC = _S.FORMULA_VERSION_RECOMENDACION
_REC_K = _S.DIMENSION_RECOMENDACION
_MATCHER_ANT = re.sub(r"alias-v(\d+)",
                      lambda m: f"alias-v{int(m.group(1)) - 1}",
                      _S.MATCHER_VERSION)
_SCORING = '__import__("segunlaia.scoring.formula", fromlist=["x"])'

# (nombre, archivo, texto original, texto mutado). El ID es el número (1…).
MUTANTES = [
    ("pin de visibilidad cambiado", STORE,
     f'"visibilidad": "{_FV["visibilidad"]}",',
     '"visibilidad": "vis-f2+f-0cf163b58758",'),
    ("pin anterior de visibilidad cambiado", STORE,
     f'"visibilidad": "{_FVM["visibilidad"]}",',
     '"visibilidad": "vis-f2+f-0cf163b58758",'),
    ("pin de confiabilidad cambiado", STORE,
     f'"confiabilidad": "{_FV["confiabilidad"]}",',
     '"confiabilidad": "conf-f2+f-cf15ca309a11",'),
    ("pin anterior de confiabilidad cambiado", STORE,
     f'"confiabilidad": "{_FVM["confiabilidad"]}",',
     '"confiabilidad": "conf-f2+f-cf15ca309a11",'),
    ("pin anterior de la recomendación cambiado", STORE,
     f'"{_REC_K}": "{_FVM[_REC_K]}",',
     f'"{_REC_K}": "{_otra_huella(_FVM[_REC_K])}",'),
    ("pin de supresiones cambiado", STORE,
     f'SUPRESIONES_VERSION: str | None = "{_S.SUPRESIONES_VERSION}"',
     "SUPRESIONES_VERSION: str | None = None"),
    ("IS NOT DISTINCT FROM → =", STORE,
     '"AND supresiones_version IS NOT DISTINCT FROM @supresiones_version"',
     '"AND supresiones_version = @supresiones_version"'),
    ("fórmula desde de_dimension (sin import)", STORE,
     "        self.formula_version = formula_version_de(\n            dimension, escenario_pesos, confianza_umbral)",
     f"        self.formula_version = {_SCORING}.de_dimension("
     "dimension, escenario_pesos).version"),
    ("fórmula desde de_dimension (con import)", STORE,
     "    return fijadas[dimension]\n",
     "    from segunlaia.scoring import formula as F\n"
     "    return F.de_dimension(dimension, escenario).version\n"),
    ("reactivos desde de_dimension", STORE,
     "    return DIM.por_clave(dimension).reactivos\n",
     f"    return {_SCORING}.de_dimension(dimension).reactivos\n"),
    ("sin guarda de escenario", STORE,
     "    if escenario != ESCENARIO_PESOS:\n        raise PinSinFormula(",
     "    if False:\n        raise PinSinFormula("),
    ("sin guarda de dimensión", STORE,
     "    if dimension not in fijadas:\n        raise PinSinFormula(",
     "    if False:\n        raise PinSinFormula("),
    ("huella con la fórmula de otra dimensión", STORE,
     '            "formula_version": self.formula_version,',
     '            "formula_version": FORMULA_VERSION["visibilidad"],'),
    ("pin del matcher en la generación anterior", STORE,
     f'MATCHER_VERSION = "{_S.MATCHER_VERSION}"',
     f'MATCHER_VERSION = "{_MATCHER_ANT}"'),
    ("pin de la Recomendación en otra huella", STORE,
     f'FORMULA_VERSION_RECOMENDACION: str | None = "{_REC}"',
     f'FORMULA_VERSION_RECOMENDACION: str | None = "{_otra_huella(_REC)}"'),
    ("pin de la Recomendación sin valor", STORE,
     f'FORMULA_VERSION_RECOMENDACION: str | None = "{_REC}"',
     'FORMULA_VERSION_RECOMENDACION: str | None = None'),
    ("dimensión fijada de más", STORE,
     f'    "confiabilidad": "{_FV["confiabilidad"]}",\n}}',
     f'    "confiabilidad": "{_FV["confiabilidad"]}",\n'
     f'    "recomendacion": "{_otra_huella(_REC)}",\n}}'),
]


def _correr(tests) -> tuple[int, set[str], set[str]]:
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "-rA", *tests],
        cwd=RAIZ, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(RAIZ),
             "PYTHONDONTWRITEBYTECODE": "1", "PANEL_DIMENSION_VIVA": "",
             "PANEL_SUPRESIONES_VIVA": "",
             "GOOGLE_APPLICATION_CREDENTIALS": "/nonexistente"})
    salida = r.stdout + r.stderr
    fallados = set(re.findall(r"^(?:FAILED|ERROR) (\S+)", salida, re.M))
    pasados = set(re.findall(r"^PASSED (\S+)", salida, re.M))
    return r.returncode, fallados, pasados


def main(argv: list[str]) -> int:
    solo = None
    if "--solo" in argv:
        solo = int(argv[argv.index("--solo") + 1])
        if not 1 <= solo <= len(MUTANTES):
            print(f"ID fuera de rango (1…{len(MUTANTES)})")
            return 2
    ceros = []
    for i, (nombre, archivo, original, _) in enumerate(MUTANTES, 1):
        n = (RAIZ / archivo).read_text(encoding="utf-8").count(original)
        if n != 1:
            ceros.append((i, nombre, n))
    for i, nombre, n in ceros:
        print(f"!! [{i}] {nombre}: el texto a mutar aparece {n} veces")
    if "--seco" in argv or ceros:
        print(f"{len(MUTANTES) - len(ceros)} de {len(MUTANTES)} se aplican "
              f"exactamente una vez; {len(ceros)} se aplicarían 0 o más de 1 vez")
        return 2 if ceros else 0
    codigo, fallados, todos = _correr(TESTS)
    if codigo != 0:
        print(f"la suite no está verde sin mutar: {sorted(fallados)}")
        return 2
    muertos, vivos, vistos_fallar = [], [], set()
    for i, (nombre, archivo, original, mutado) in enumerate(MUTANTES, 1):
        if solo is not None and i != solo:
            continue
        ruta = RAIZ / archivo
        texto = ruta.read_text(encoding="utf-8")
        try:
            nuevo = texto.replace(original, mutado)
            ruta.write_text(nuevo, encoding="utf-8")
            if solo is not None:
                print(f"[{i}] aplicado: el archivo "
                      f"{'cambió' if nuevo != texto else 'NO cambió'}; el texto "
                      f"mutado aparece {nuevo.count(mutado)} veces en {archivo}")
            codigo, fallados, _ = _correr(TESTS)
        finally:
            ruta.write_text(texto, encoding="utf-8")
        if codigo != 0:
            muertos.append(nombre)
            vistos_fallar |= fallados
            print(f"muerto  [{i}] {nombre}  ({len(fallados)} tests en rojo)")
            if solo is not None:
                for t in sorted(fallados):
                    print(f"    {t}")
        else:
            vivos.append(nombre)
            print(f"VIVO    [{i}] {nombre}")
    if solo is not None:
        return 1 if vivos else 0
    nuevos = {t for t in todos if "test_pin_de_formula" in t}
    print(f"\nmutantes: {len(muertos)} muertos de {len(MUTANTES)}; "
          f"vivos: {len(vivos)}; aplicados 0 veces: 0")
    print(f"tests de test_pin_de_formula.py: {len(nuevos)}; vistos fallar "
          f"{len(nuevos & vistos_fallar)}")
    for t in sorted(nuevos - vistos_fallar):
        print(f"  sin ver fallar acá: {t}")
    return 1 if vivos else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
