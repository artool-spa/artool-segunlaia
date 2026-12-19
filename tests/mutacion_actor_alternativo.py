"""Arnés de mutación del actor alternativo de Apify (`APIFY_ACTOR_<PLATAFORMA>`).

Mutante con texto que no aparece exactamente una vez = «no aplicado» y el arnés
falla. Restaura siempre el archivo. Uso: python tests/mutacion_actor_alternativo.py
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
PROV = "segunlaia/providers/apify_provider.py"
JOB = "segunlaia/alpha_job.py"
PRUEBAS = ["tests/test_apify_parse.py", "tests/test_alpha_job.py::TestApifyFueraDelDefaultPeroInvocable"]

MUTANTES = [
    ("A1 queries siempre como texto", PROV,
     'queries = preguntas if self.actor_id in QUERIES_COMO_LISTA else "\\n".join(preguntas)',
     'queries = "\\n".join(preguntas)'),
    ("A2 sin lista cerrada", PROV,
     "        if actor is not None and actor not in ACTORES_ALTERNATIVOS.get(platform, ()):\n",
     "        if False:\n"),
    ("A3 el actor pedido se ignora", PROV,
     "        self.actor_id = actor or ACTOR_BY_PLATFORM[platform]",
     "        self.actor_id = ACTOR_BY_PLATFORM[platform]"),
    ("A4 alpha_job no pasa el actor", JOB,
     '            extra = {"actor": actor} if actor else {}',
     "            extra = {}"),
]


def main() -> int:
    vivos, no_aplicados = [], []
    for nombre, ruta, viejo, nuevo in MUTANTES:
        archivo = RAIZ / ruta
        original = archivo.read_text()
        if original.count(viejo) != 1:
            no_aplicados.append(nombre)
            print(f"NO APLICADO  {nombre}")
            continue
        try:
            archivo.write_text(original.replace(viejo, nuevo))
            r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "-p",
                                "no:cacheprovider", *PRUEBAS], cwd=RAIZ,
                               capture_output=True, text=True)
        finally:
            archivo.write_text(original)
        print(f"{'muerto' if r.returncode else 'VIVO  '}  {nombre}")
        if not r.returncode:
            vivos.append(nombre)
    print(f"{len(MUTANTES) - len(vivos) - len(no_aplicados)}/{len(MUTANTES)} muertos")
    return 1 if vivos or no_aplicados else 0


if __name__ == "__main__":
    sys.exit(main())
