"""Arnés de mutación de `alias-v6` (supresión de solapes).

NO es un test (el nombre no empieza con `test_`): se corre a mano,

    PYTHONPATH=. python tests/scoring/mutacion_alias_v6.py [--solo ID] [--informe]

Aplica, de a uno, cada mutante de `MUTANTES`, corre los tests de matcher y
restaura el archivo SIEMPRE (`finally`). «SOBREVIVE» = todo sigue en verde: ahí
falta un test. `--informe` corre sin `-x` y cuenta cuántos de los tests de
`test_menciones_alias_v6.py` vieron fallar a algún mutante («vistos fallar») y
cuántos no («nacidos verdes»: valen como control, no como guardia).
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
M = RAIZ / "segunlaia" / "scoring" / "menciones.py"
P = RAIZ / "scripts" / "poblar_menciones.py"
PROPIOS = "tests/scoring/test_menciones_alias_v6.py"
TESTS = [PROPIOS, "tests/scoring/test_menciones.py",
         "tests/scoring/test_menciones_alias_v5.py",
         "tests/scoring/test_huella_universo_en_el_rotulo.py"]

# La versión vigente se lee del código: fijar el número hacía que S11 dejara de
# aplicarse (0 veces) cada vez que el matcher subía de versión.
_VIGENTE = re.search(r'MATCHER_VERSION = "alias-v\d+"', M.read_text(encoding="utf-8")).group(0)

# (id, archivo, antes, después, por qué). `antes` tiene que aparecer UNA vez.
MUTANTES = [
    ("S1", M, "            todos, dudosas = self._separar_solapes(todos)", "            pass",
     "la config con solapes no suprime nada"),
    ("S2", M, "for b, ms in apariciones.items() for m in ms]",
     "for b, ms in apariciones.items() for m in ms[:1]]",
     "solo la primera aparición de la contenedora suprime"),
    ("S3", M, "\n                    and (s, e) != (m.start(), m.end())\n", "\n",
     "el tramo idéntico de otra marca también suprime"),
    ("S4", M, "s <= m.start() and m.end() <= e", "s < m.start() and m.end() < e",
     "contención estricta por los dos lados: no suprime si comparten extremo"),
    ("S5", M, "s <= m.start() and m.end() <= e",
     "s < m.end() and m.start() < e",
     "el solape parcial también suprime"),
    ("S6", M, "r1_refinada=True, enmascarar_ruido=True,\n"
              "                              suprimir_solapes=True, alias_por_categoria=True),",
     "r1_refinada=True, enmascarar_ruido=True, alias_por_categoria=True),",
     "alias-v6 queda igual a alias-v5"),
    ("S7", M, "    suprimir_solapes: bool = False\n",
     "    suprimir_solapes: bool = True\n",
     "toda config suprime por defecto (alias-v4 y v5 incluidas)"),
    ("S8", M, 'partes.append("solapes")', 'partes.append("solap")',
     "el token exp: de solapes cambia"),
    ("S9", M, 'suprimir_solapes="solapes" in tokens,', "suprimir_solapes=False,",
     "la inversa del rótulo exp: pierde los solapes"),
    ("S10", P, "enmascarar_ruido=config.enmascarar_ruido,\n"
               "                               suprimir_solapes=config.suprimir_solapes,",
     "enmascarar_ruido=config.enmascarar_ruido,\n"
     "                               suprimir_solapes=False,",
     "--sin-reglas-ambiguas apaga la supresión sin avisar"),
    ("S11", M, _VIGENTE, 'MATCHER_VERSION = "alias-v4"',
     "el default retrocede de la versión vigente a alias-v4 sin decisión"),
    ("S12", M, "primera = aciertos[0]", "primera = aciertos[-1]",
     "pos_char sale de la última aparición, no de la primera que sobrevive"),
    ("S13", M, "if self._acepta(brand_id, m, texto, crudo, mapa)", "if True",
     "una aparición rechazada por R1 puede suprimir (y entrar)"),
    ("S14", M, 'RUIDO_VERSION_DE_ALIAS_V5 = "copilot-ruido-v1"',
     'RUIDO_VERSION_DE_ALIAS_V5 = "copilot-ruido-v2"',
     "control: la atadura de ruido sigue vigilada"),
]

_reloj = [int(time.time()) + 10]


def escribir(ruta: Path, texto: str) -> None:
    """Fecha de modificación nueva cada vez (un mutante del mismo tamaño en el
    mismo segundo reutilizaría el `.pyc` viejo)."""
    ruta.write_text(texto, encoding="utf-8")
    _reloj[0] += 1
    os.utime(ruta, (_reloj[0], _reloj[0]))


def correr(todos: bool = False) -> tuple[bool, str]:
    # Caché de bytecode PROPIA de cada corrida: un mutante del mismo tamaño que
    # el original (S14) con la misma fecha de modificación que un `.pyc` de otra
    # corrida —el reloj de `escribir` es predecible— reutilizaba bytecode ajeno y
    # «sobrevivía» a veces. Sin caché compartida no hay colisión posible.
    with tempfile.TemporaryDirectory() as cache:
        r = subprocess.run(
            [sys.executable, "-m", "pytest", *TESTS, *([] if todos else ["-x"]),
             "-q", "--tb=no", "-rf", "-p", "no:cacheprovider"],
            cwd=RAIZ, capture_output=True, text=True,
            env={**os.environ, "PYTHONPATH": str(RAIZ),
                 "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPYCACHEPREFIX": cache})
    return r.returncode == 0, r.stdout or ""


def main() -> int:
    solo = sys.argv[sys.argv.index("--solo") + 1] if "--solo" in sys.argv else None
    base_ok, salida = correr()
    if not base_ok:
        print("La línea base NO está en verde; un mutante «muerto» no diría nada.\n",
              salida)
        return 2
    sobreviven = []
    cero_veces = []
    vistos: set[str] = set()
    informe = "--informe" in sys.argv
    elegidos = [m for m in MUTANTES if not solo or m[0] == solo]
    for ident, ruta, antes, despues, por_que in elegidos:
        original = ruta.read_text(encoding="utf-8")
        if original.count(antes) != 1:
            print(f"{ident}: el texto a mutar aparece {original.count(antes)} "
                  "veces (tiene que ser 1)")
            sobreviven.append(ident)
            cero_veces.append(ident)
            continue
        try:
            escribir(ruta, original.replace(antes, despues, 1))
            ok, salida_m = correr(todos=informe)
        finally:
            escribir(ruta, original)
        if informe:
            vistos |= {l[len("FAILED "):].split(" - ")[0]
                       for l in salida_m.splitlines() if l.startswith("FAILED ")}
        if ok:
            sobreviven.append(ident)
        print(f"{ident:4} {'SOBREVIVE' if ok else 'muerto':9} {por_que}")
    n = len(elegidos)
    print(f"\n{n - len(sobreviven)} de {n} muertos; sobreviven: "
          f"{sobreviven or 'ninguno'}")
    print(f"aplicados {n - len(cero_veces)} de {n}; "
          f"aplicados 0 veces o más de 1: {cero_veces or 'ninguno'}")
    if informe:
        total = subprocess.run(
            [sys.executable, "-m", "pytest", PROPIOS, "--collect-only", "-q",
             "-p", "no:cacheprovider"], cwd=RAIZ, capture_output=True, text=True,
            env={**os.environ, "PYTHONPATH": str(RAIZ)}).stdout
        ids = {l for l in total.splitlines() if "::" in l}
        print(f"tests propios: {len(ids)}; vistos fallar con algún mutante: "
              f"{len(vistos & ids)}; nacidos verdes: {len(ids - vistos)}")
        for nombre in sorted(ids - vistos):
            print("  nacido verde:", nombre)
    return 1 if sobreviven else 0


if __name__ == "__main__":
    raise SystemExit(main())
