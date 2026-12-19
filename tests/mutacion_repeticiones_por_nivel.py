"""Arnés de mutación de N_RUNS_RUBRO / N_RUNS_MARCA y la verificación de
arranque (incidente captura-whln8).

Cada mutante reemplaza un texto que debe aparecer EXACTAMENTE una vez en su
archivo; si no aparece así, se reporta «no aplicado» y el arnés falla (un
mutante no aplicado no es un sobreviviente). Restaura siempre el archivo.

Uso: python tests/mutacion_repeticiones_por_nivel.py
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
JOB = "segunlaia/alpha_job.py"
PRUEBAS = ["tests/test_alpha_repeticiones_por_nivel.py"]

MUTANTES = [
    ("R1 N_RUNS_RUBRO ignorada", JOB,
     'return entero("N_RUNS_RUBRO", base), entero("N_RUNS_MARCA", base)',
     'return base, entero("N_RUNS_MARCA", base)'),
    ("R2 N_RUNS_MARCA ignorada", JOB,
     'return entero("N_RUNS_RUBRO", base), entero("N_RUNS_MARCA", base)',
     'return entero("N_RUNS_RUBRO", base), base'),
    ("R3 cero se acepta", JOB,
     "        if valor < 1:\n            raise SystemExit(",
     "        if valor < 0:\n            raise SystemExit("),
    ("R4 marca con las repeticiones de rubro", JOB,
     '+ [t for t in expandir(n_marca) if t.level == "brand"])',
     '+ [t for t in expandir(n_rubro) if t.level == "brand"])'),
    ("R5 rubro con las repeticiones de marca", JOB,
     '    return ([t for t in expandir(n_rubro) if t.level == "category"]',
     '    return ([t for t in expandir(n_marca) if t.level == "category"]'),
    ("D1 declaración con un solo n_runs", JOB,
     '+ expected["brand_total"] * n_marca),', '+ expected["brand_total"] * n_runs),'),
    ("D2 sin escribir con repeticiones distintas exige el universo", JOB,
     "          or n_runs is None):", "          or False):"),
    ("V1 sin verificación de arranque", JOB,
     "    if project and ya_existentes:\n", "    if False:\n"),
    ("V2 arranque mira todas las superficies de BigQuery", JOB,
     "              for p, m in superficies\n",
     "              for p, m in set(superficies) | set(por)\n"),
    ("V3 arranque sin abortar", JOB,
     "    if ajenas:\n        raise SystemExit(\n            f\"BigQuery tiene filas",
     "    if False:\n        raise SystemExit(\n            f\"BigQuery tiene filas"),
]


def main() -> int:
    vivos, no_aplicados = [], []
    for nombre, ruta, viejo, nuevo in MUTANTES:
        archivo = RAIZ / ruta
        original = archivo.read_text()
        if original.count(viejo) != 1:
            no_aplicados.append(nombre)
            print(f"NO APLICADO  {nombre} (aparece {original.count(viejo)} veces)")
            continue
        try:
            archivo.write_text(original.replace(viejo, nuevo))
            r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "-p",
                                "no:cacheprovider", *PRUEBAS], cwd=RAIZ,
                               capture_output=True, text=True)
        finally:
            archivo.write_text(original)
        muerto = r.returncode != 0
        print(f"{'muerto' if muerto else 'VIVO  '}  {nombre}", flush=True)
        if not muerto:
            vivos.append(nombre)
    print(f"{len(MUTANTES) - len(vivos) - len(no_aplicados)}/{len(MUTANTES)} muertos")
    return 1 if vivos or no_aplicados else 0


if __name__ == "__main__":
    sys.exit(main())
