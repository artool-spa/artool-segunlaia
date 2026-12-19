"""Clasifica los archivos de un cambio: ¿es solo documentación?

Lo usa el job `clasificar` de `.github/workflows/ci.yml`. Los patrones salen de
`ci/patrones-documentacion.txt`. Solo biblioteca estándar: corre antes de
instalar nada.

    python3 scripts/clasificar_cambios.py --base <rev> --head <rev>

Escribe `solo_documentacion=true|false` en `$GITHUB_OUTPUT` (y en la salida).
Ante cualquier duda (sin archivos, error de git, patrones ilegibles) la
respuesta es `false`: corre todo.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
ARCHIVO_PATRONES = RAIZ / "ci" / "patrones-documentacion.txt"


def leer_patrones(ruta: Path = ARCHIVO_PATRONES) -> list[str]:
    patrones = []
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        linea = linea.split("#", 1)[0].strip()
        if linea:
            patrones.append(linea)
    return patrones


def _regex(patron: str) -> re.Pattern[str]:
    """`*` no cruza `/`; `**` sí; lo demás es literal."""
    salida, i = [], 0
    while i < len(patron):
        if patron.startswith("**", i):
            salida.append(".*")
            i += 2
        elif patron[i] == "*":
            salida.append("[^/]*")
            i += 1
        else:
            salida.append(re.escape(patron[i]))
            i += 1
    return re.compile("".join(salida) + r"\Z")


def es_documentacion(ruta: str, patrones: list[str]) -> bool:
    return any(_regex(p).match(ruta) for p in patrones)


def solo_documentacion(rutas: list[str], patrones: list[str]) -> bool:
    """Verdadero solo si hay archivos y TODOS son documentación."""
    rutas = [r for r in rutas if r]
    return bool(rutas) and all(es_documentacion(r, patrones) for r in rutas)


def archivos_cambiados(base: str, head: str) -> list[str]:
    # `--no-renames`: un renombre lista el nombre viejo y el nuevo, así que
    # mover un `.py` a `.md` no se cuela como documentación.
    salida = subprocess.run(
        ["git", "diff", "--name-only", "--no-renames", "-z", base, head],
        cwd=RAIZ, check=True, capture_output=True, text=True).stdout
    return [r for r in salida.split("\0") if r]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--head", required=True)
    args = ap.parse_args(argv)
    try:
        rutas = archivos_cambiados(args.base, args.head)
        resultado = solo_documentacion(rutas, leer_patrones())
        print(f"{len(rutas)} archivo(s) cambiado(s):", *rutas, sep="\n  ")
    except Exception as e:  # noqa: BLE001 - ante la duda, corre todo
        print(f"no se pudo clasificar ({e}); corre todo", file=sys.stderr)
        resultado = False
    linea = f"solo_documentacion={'true' if resultado else 'false'}"
    print(linea)
    destino = os.environ.get("GITHUB_OUTPUT")
    if destino:
        with open(destino, "a", encoding="utf-8") as f:
            f.write(linea + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
