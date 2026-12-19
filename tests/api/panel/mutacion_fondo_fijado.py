"""Mutación del papel fijado a mano (`fondo` del YAML → `fijados` de la tabla).

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_fondo_fijado.py
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_fondo_fijado.py --solo 3
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_fondo_fijado.py --seco

Aplica cada mutante sobre `tinta_de_logo.py`, corre los tests de la regla y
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
TINTA = "segunlaia/api/panel/tinta_de_logo.py"
TESTS = ["tests/api/panel/test_fondo_fijado.py", "tests/api/panel/test_tinta_de_logo.py",
         "tests/test_brand_logos.py"]

MUTANTES = [
    ("lectura: el fijado no se consulta", TINTA,
     "        if nombre in self._fijados:\n",
     "        if False and nombre in self._fijados:\n"),
    ("lectura: la medida va antes que el fijado", TINTA,
     "        if nombre in self._fijados:\n            return self._fijados[nombre]\n"
     "        m = self._m.get(nombre)\n        return fondo_de(m) if m else CLARO",
     "        m = self._m.get(nombre)\n        if m:\n            return fondo_de(m)\n"
     "        return self._fijados.get(nombre, CLARO)"),
    ("lectura: desde_json pierde los fijados", TINTA,
     "        return cls(medidas, fijados)", "        return cls(medidas)"),
    ("lectura: acepta cualquier papel", TINTA,
     "if isinstance(n, str) and f in (CLARO, OSCURO)}", "if isinstance(n, str)}"),
    ("manifiesto: un fondo mal escrito pasa", TINTA,
     "        if fondo not in (CLARO, OSCURO):\n", "        if False:\n"),
    ("manifiesto: un fondo sin archivo pasa", TINTA,
     "        if not isinstance(archivo, str) or not archivo:\n",
     "        if False:\n"),
    ("manifiesto: la llave es el brand_id y no el archivo", TINTA,
     "        fijados[Path(archivo).name] = fondo", "        fijados[str(bid)] = fondo"),
    ("manifiesto: ignora el campo", TINTA,
     '        if not isinstance(f, dict) or "fondo" not in f:',
     '        if True:'),
    ("generación: la tabla no guarda los fijados", TINTA,
     '        "fijados": dict(sorted((fijados or {}).items())),',
     '        "fijados": {},'),
]


def _correr(tests):
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rA", *tests],
        cwd=RAIZ, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(RAIZ), "PYTHONDONTWRITEBYTECODE": "1"})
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
                print(f"[{i}] aplicado: el archivo {'cambió' if nuevo != texto else 'NO cambió'}")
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
    print(f"\nmutantes: {len(muertos)} muertos de {len(MUTANTES)}; vivos: {len(vivos)}")
    print(f"tests: {len(todos)} en total; vistos fallar {len(todos & vistos)}")
    return 1 if vivos else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
