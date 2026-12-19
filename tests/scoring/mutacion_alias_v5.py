"""Arnés de mutación de `alias-v5` (pieza E2).

NO es un test (el nombre no empieza con `test_`): se corre a mano,

    PYTHONPATH=. python tests/scoring/mutacion_alias_v5.py [--solo ID] [--informe]

Aplica, de a uno, cada mutante de `MUTANTES` sobre el archivo indicado
(`menciones.py`, `menciones_bq.py` o `scripts/poblar_menciones.py`), corre los
tests de matcher y de BigQuery y restaura el archivo SIEMPRE (`finally`). Un
mutante «SOBREVIVE» si todo sigue en verde: ahí falta un test.

`--informe` corre cada mutante sin `-x` y cuenta cuántos de los tests de
`test_menciones_alias_v5.py` vieron fallar a algún mutante («vistos fallar») y
cuántos no («nacidos verdes»: su valor es el de un control, no el de una
guardia).

Va en el repo porque la cifra «N de N muertos» del PR es un hecho de este
archivo: quien quiera comprobarla lo corre.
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
B = RAIZ / "segunlaia" / "scoring" / "menciones_bq.py"
# La versión vigente se lee del código: fijar el número deja a M8 sin aplicarse (0 veces)
# en cada subida del matcher.
_VIGENTE = re.search(r'MATCHER_VERSION = "alias-v\d+"', M.read_text(encoding="utf-8")).group(0)
P = RAIZ / "scripts" / "poblar_menciones.py"
PROPIOS = "tests/scoring/test_menciones_alias_v5.py"
TESTS = [PROPIOS, "tests/scoring/test_menciones.py",
         "tests/scoring/test_menciones_bq.py"]

# (id, archivo, antes, después, por qué). `antes` tiene que aparecer UNA vez.
MUTANTES = [
    # ── menciones.py ────────────────────────────────────────────────────
    ("M1", M, "if cfg.enmascarar_ruido and plataforma == PLATAFORMA_RUIDO:",
     "if cfg.enmascarar_ruido and plataforma != PLATAFORMA_RUIDO:",
     "se enmascara toda plataforma menos Copilot"),
    ("M2", M, 'PLATAFORMA_RUIDO = "copilot"', 'PLATAFORMA_RUIDO = "chatgpt"',
     "la plataforma con ruido es otra"),
    ("M3", M, "        if not (cfg.enmascarar_ruido or cfg.ai_mode_fuentes):\n            return crudo",
     "        if (cfg.enmascarar_ruido or cfg.ai_mode_fuentes):\n            return crudo",
     "la config que enmascara no enmascara (y las demás sí)"),
    ("M4", M, "        if plataforma is None:\n            raise",
     "        if plataforma is None and False:\n            raise",
     "alias-v5 sin plataforma ya no levanta"),
    ("M5", M, "ruido_copilot(crudo, sources))", "ruido_copilot(crudo, None))",
     "se ignoran los sources: solo queda la regla de widget"),
    ("M6", M, "ConfigMatcher(r1_refinada=True, enmascarar_ruido=True)",
     "ConfigMatcher(r1_refinada=False, enmascarar_ruido=True)",
     "alias-v5 pierde R1 refinada"),
    ("M7", M, 'RUIDO_VERSION_DE_ALIAS_V5 = "copilot-ruido-v1"',
     'RUIDO_VERSION_DE_ALIAS_V5 = "copilot-ruido-v2"',
     "la constante de atadura no coincide con ruido.VERSION"),
    ("M8", M, _VIGENTE, 'MATCHER_VERSION = "alias-v5"',
     "el default retrocede de la versión vigente a alias-v5 sin decisión"),
    ("M9", M, 'partes.append("ruido")', 'partes.append("sinruido")',
     "el token exp: de ruido cambia"),
    ("M10", M, 'enmascarar_ruido="ruido" in tokens,', "enmascarar_ruido=False,",
     "la inversa de rótulo exp: pierde el ruido"),
    ("M11", M, "texto, mapa = self._normalizar(\n            self._sin_ruido(crudo, plataforma, sources, raw_item))",
     "texto, mapa = self._normalizar(crudo)", "el enmascarado nunca se aplica"),
    ("M12", M, "    enmascarar_ruido: bool = False\n",
     "    enmascarar_ruido: bool = True\n",
     "toda config enmascara por defecto (alias-v4 incluido)"),
    ("M13", M, "        return crudo\n\n    def _normalizar(self, crudo: str)",
     "        return crudo.replace(\"a\", \" \")\n\n    def _normalizar(self, crudo: str)",
     "se altera el texto de otras plataformas"),
    # ── menciones_bq.py ─────────────────────────────────────────────────
    ("B1", B, 'extra = ", r.platform, r.sources" if (con_ruido or con_crudo) else ""',
     'extra = ", r.platform, r.sources" if not (con_ruido or con_crudo) else ""',
     "el SQL pide sources al revés"),
    ("B2", B, 'extra = ", r.platform, r.sources" if (con_ruido',
     'extra = ", r.platform" if (con_ruido', "el SQL no pide sources"),
    ("B3", B, 'extra = ", r.platform, r.sources" if (con_ruido',
     'extra = ", r.sources" if (con_ruido', "el SQL no pide platform"),
    ("B4", B, "    if not (config.enmascarar_ruido or config.ai_mode_fuentes):\n        return {}",
     "    if (config.enmascarar_ruido or config.ai_mode_fuentes):\n        return {}",
     "los argumentos de ruido se entregan al revés"),
    ("B5", B, '"sources": [dict(s) for s in (fila.sources or [])],',
     '"sources": [],', "sources de la fila se descartan"),
    ("B6", B, '"plataforma": fila.platform,', '"plataforma": "copilot",',
     "la plataforma de la fila se ignora"),
    ("B7", B, "for s in (fila.sources or [])]", "for s in fila.sources]",
     "sources NULL ya no se tolera"),
    # ── poblar_menciones.py ─────────────────────────────────────────────
    ("P1", P, "con_ruido=matcher.config.enmascarar_ruido,", "con_ruido=False,",
     "el job nunca lee sources"),
    ("P2", P, "            **MBQ.argumentos_de_ruido(matcher.config, r),",
     "            **{},",
     "el job no pasa sources al matcher (y rompe a alias-v4)"),
    ("P3", P, "enmascarar_ruido=config.enmascarar_ruido,",
     "enmascarar_ruido=False,",
     "--sin-reglas-ambiguas apaga el enmascarado sin avisar"),
]


_reloj = [int(time.time()) + 10]


def escribir(ruta: Path, texto: str) -> None:
    """Escribe con una fecha de modificación nueva cada vez (un mutante del
    mismo tamaño en el mismo segundo reutilizaría el `.pyc` viejo)."""
    ruta.write_text(texto, encoding="utf-8")
    _reloj[0] += 1
    os.utime(ruta, (_reloj[0], _reloj[0]))


def correr(todos: bool = False) -> tuple[bool, str]:
    # Caché de bytecode PROPIA de cada corrida (la misma corrección que
    # `mutacion_alias_v6.py`). `PYTHONDONTWRITEBYTECODE` impide escribir
    # `.pyc` pero no impide LEERLOS: M1, M2, M7 y M8 tienen el mismo tamaño
    # que el original, y si en `__pycache__` había un `.pyc` del original con
    # la misma fecha que `escribir` le da al mutante —el reloj es predecible y
    # deja el original restaurado con fecha futura— Python validaba ese `.pyc`
    # (fecha + tamaño) y corría el código SIN mutar: el mutante «sobrevivía» a
    # veces. Con un directorio de caché vacío no hay `.pyc` que reutilizar.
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
    vistos_fallar: set[str] = set()
    informe = "--informe" in sys.argv
    elegidos = [m for m in MUTANTES if not solo or m[0] == solo]
    for ident, ruta, antes, despues, por_que in elegidos:
        original = ruta.read_text(encoding="utf-8")
        if original.count(antes) != 1:
            print(f"{ident}: el texto a mutar aparece {original.count(antes)} "
                  "veces (tiene que ser 1)")
            sobreviven.append(ident)
            continue
        try:
            escribir(ruta, original.replace(antes, despues, 1))
            ok, salida_m = correr(todos=informe)
        finally:
            escribir(ruta, original)
        if informe:
            vistos_fallar |= {l[len("FAILED "):].split(" - ")[0]
                              for l in salida_m.splitlines()
                              if l.startswith("FAILED ")}
        estado = "SOBREVIVE" if ok else "muerto"
        if ok:
            sobreviven.append(ident)
        print(f"{ident:4} {estado:9} {por_que}")
    n = len(elegidos)
    print(f"\n{n - len(sobreviven)} de {n} muertos; sobreviven: "
          f"{sobreviven or 'ninguno'}")
    if informe:
        total = subprocess.run(
            [sys.executable, "-m", "pytest", PROPIOS, "--collect-only", "-q",
             "-p", "no:cacheprovider"], cwd=RAIZ, capture_output=True, text=True,
            env={**os.environ, "PYTHONPATH": str(RAIZ)}).stdout
        ids = {l for l in total.splitlines() if "::" in l}
        print(f"tests propios: {len(ids)}; vistos fallar con algún mutante: "
              f"{len(vistos_fallar & ids)}; nacidos verdes: "
              f"{len(ids - vistos_fallar)}")
        for nombre in sorted(ids - vistos_fallar):
            print("  nacido verde:", nombre)
    return 1 if sobreviven else 0


if __name__ == "__main__":
    raise SystemExit(main())
