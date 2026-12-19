"""Arnés de mutación de la regla 11 (`alias-v10`, `ai_mode.py`): bloque de
fuentes y tarjetas de lugar de Google AI Mode, y su conexión al matcher.

NO es un test (el nombre no empieza con `test_`): se corre a mano,

    PYTHONPATH=. python tests/scoring/mutacion_ai_mode.py [--solo ID] [--informe]

Aplica, de a uno, cada mutante de `MUTANTES` sobre su archivo, corre
`TESTS` y restaura el archivo SIEMPRE (`finally`). Un mutante «SOBREVIVE» si
todos los tests siguen en verde: ahí falta un test. Un mutante cuyo texto no
aparece exactamente una vez no se aplica y se reporta aparte (no está vivo).

`--informe` corre cada mutante sin `-x` y cuenta los tests que vieron fallar
a algún mutante («vistos fallar») y los que no («nacidos verdes»).

Retirado por equivalente: `b not in self._patrones` en `_con_tarjetas` (el
catálogo ya está recortado al universo, mutante C10).
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
AM = RAIZ / "segunlaia" / "scoring" / "ai_mode.py"
MEN = RAIZ / "segunlaia" / "scoring" / "menciones.py"
REJ = RAIZ / "segunlaia" / "scoring" / "rejuicio_p6.py"
TESTS = ["tests/scoring/test_ai_mode_fuentes.py", "tests/test_serpapi_provider.py"]

# (id, archivo, antes, después, por qué). `antes` aparece EXACTAMENTE una vez.
MUTANTES = [
    # ── bloque de fuentes ───────────────────────────────────────────────
    ("F1", AM, 'ENCABEZADO_REFERENCIAS = "\\n### References\\n"',
     'ENCABEZADO_REFERENCIAS = "\\n### Referencias\\n"',
     "el encabezado deja de reconocerse"),
    ("F2", AM, "    return [] if i is None else [(i, len(texto), TIPO_REFERENCIAS)]",
     "    return [] if i is None else [(i, len(texto) - 200, TIPO_REFERENCIAS)]",
     "el bloque no llega hasta el final"),
    ("F3", AM, "    return [] if i is None else [(i, len(texto), TIPO_REFERENCIAS)]",
     "    return [] if i is None else [(i + 300, len(texto), TIPO_REFERENCIAS)]",
     "el bloque empieza tarde"),
    ("F4", AM, "    return [] if i is None else [(i, len(texto), TIPO_REFERENCIAS)]",
     "    return [] if i is None else [(0, len(texto), TIPO_REFERENCIAS)]",
     "se enmascara toda la respuesta"),
    ("F5", MEN, "            return enmascarar_ruido(crudo, intervalos)\n        return crudo\n",
     "            return crudo\n        return crudo\n",
     "el matcher no enmascara las fuentes"),
    ("F6", MEN, "        if cfg.ai_mode_fuentes and plataforma == AM.PLATAFORMA:\n            intervalos = ",
     "        if cfg.ai_mode_fuentes:\n            intervalos = ",
     "las fuentes se enmascaran en todas las plataformas"),
    ("F7", MEN, "        if not (cfg.enmascarar_ruido or cfg.ai_mode_fuentes):",
     "        if not cfg.enmascarar_ruido:",
     "una config solo con la regla 11 no enmascara"),
    # ── tarjetas ────────────────────────────────────────────────────────
    ("T1", AM, '_BLOQUE_TARJETA = re.compile(r"^(?:Llamar)?Cómo llegar")',
     '_BLOQUE_TARJETA = re.compile(r"^LlamarCómo llegar")',
     "una tarjeta sin «Llamar» deja de contarse en el crudo"),
    ("T2", AM, '_LINEA_TARJETA = re.compile(r"(?m)^(?:Llamar)?\\[Cómo llegar\\]\\(")',
     '_LINEA_TARJETA = re.compile(r"(?m)^Llamar\\[Cómo llegar\\]\\(")',
     "una tarjeta sin «Llamar» deja de contarse en el texto"),
    ("T3", AM, "        out.extend(_bloques(b.get(\"list\")))",
     "        pass",
     "no se aplanan los bloques anidados"),
    ("T4", AM, "    if not lineas or len(lineas) != len(enlaces):",
     "    if not lineas:",
     "se atribuye sin que el número de tarjetas cuadre"),
    ("T5", AM, "        if (m is None) != (enlace is None):\n            return []",
     "        if m is None and enlace is not None:\n            return []",
     "una tarjeta del texto con link y sin link en el crudo se acepta"),
    ("T6", AM, "        ini = m.start() + 1                     # tras el «[»",
     "        ini = m.start()                     # tras el «[»",
     "la aparición empieza en el «[»"),
    ("T7", AM, "    cuerpo = texto if corte is None else texto[:corte]\n    out = []\n    for m in _LINEA_TARJETA",
     "    cuerpo = texto\n    out = []\n    for m in _LINEA_TARJETA",
     "se buscan tarjetas dentro de las fuentes"),
    ("T8", AM, "                       and l.get(\"text\") == TEXTO_SITIO_WEB and l.get(\"link\")),",
     "                       and l.get(\"link\")),",
     "se toma el primer link de la tarjeta («Cómo llegar»)"),
    ("T9", MEN, "            dudosas.pop(b, None)\n            tipos.pop(b, None)",
     "            pass",
     "la tarjeta no quita la duda"),
    ("T11", MEN, "        if raw_item is _OMITIDA:\n            raise ValueError(",
     "        if raw_item is _OMITIDA:\n            return todos\n            raise ValueError(",
     "omitir el crudo no levanta"),
    ("T12", MEN, "        for ms in nuevas.values():\n            ms.sort(key=lambda m: m.start())",
     "        for ms in nuevas.values():\n            pass",
     "la tarjeta no se ordena con las demás apariciones"),
    ("T13", MEN, "        if self._config.ai_mode_fuentes and plataforma == AM.PLATAFORMA:\n            todos = self._con_tarjetas",
     "        if self._config.ai_mode_fuentes:\n            todos = self._con_tarjetas",
     "las tarjetas se buscan en todas las plataformas"),
    ("T14", REJ, "        extra = ({\"raw_item\": (crudos or {}).get(rid)}",
     "        extra = ({\"raw_item\": None}",
     "el re-juicio no pasa el crudo"),
    # ── catálogo ────────────────────────────────────────────────────────
    ("C1", AM, '                   if host == d or host.endswith("." + d)]',
     '                   if host == d or host.endswith(d)]',
     "un sufijo de texto cuenta como subdominio (mallplaza.cl ~ plaza.cl)"),
    ("C2", AM, "            largo = max(n for n, _ in exactas)\n            mejores = sorted(b for n, b in exactas if n == largo)",
     "            largo = min(n for n, _ in exactas)\n            mejores = sorted(b for n, b in exactas if n == largo)",
     "gana el dominio más corto"),
    ("C3", AM, "            if cands:\n                return None, REGLA_AMBIGUA",
     "            if cands:\n                return sorted(cands)[0], regla",
     "una ambigüedad atribuye a la primera marca"),
    ("C4", AM, "            if cands:\n                return None, REGLA_AMBIGUA",
     "            if False:\n                return None, REGLA_AMBIGUA",
     "una ambigüedad pasa a la regla siguiente"),
    ("C5", AM, "                (REGLA_SUBDOMINIO, subetiquetas(host))):",
     "                (REGLA_SUBDOMINIO, [])):",
     "se apaga la regla de subdominio"),
    ("C6", AM, "                (REGLA_OTRO_SUFIJO, [nombre_de_dominio(host)]),",
     "                (REGLA_OTRO_SUFIJO, []),",
     "se apaga la regla de otro sufijo"),
    ("C7", AM, "    if len(p) >= 3 and p[-2] in SEGUNDO_NIVEL_GENERICO and len(p[-1]) == 2:",
     "    if len(p) >= 3 and p[-2] in SEGUNDO_NIVEL_GENERICO:",
     "cualquier TLD admite segundo nivel genérico"),
    ("C8", AM, "    if len(p) >= 3 and p[-2] in SEGUNDO_NIVEL_GENERICO and len(p[-1]) == 2:",
     "    if False:",
     "sin segundo nivel genérico"),
    ("C9", AM, '    return h.lower().removeprefix("www.")',
     '    return h.lower()',
     "el host conserva «www.»"),
    ("C10", MEN, '                {b: d for b, d in dominios.items() if b in ids})',
     '                dict(dominios))',
     "el catálogo no se recorta al universo"),
    ("C11", MEN, "            if huella != DOMINIOS_DE_ALIAS_V10:",
     "            if False:",
     "el catálogo no se contrasta con la huella fijada"),
    # ── captura ─────────────────────────────────────────────────────────
    ("A1", AM, "    texto = (markdown if corte is None else markdown[:corte]).rstrip()",
     "    texto = markdown",
     "la captura guarda el bloque de fuentes"),
    ("A2", AM, "        texto = texto[:m.start(1)] + enlace + texto[m.end(1):]",
     "        pass",
     "la captura no reemplaza el link de la tarjeta"),
    ("A3", AM, "    for t in reversed(ts):",
     "    for t in ts:",
     "los reemplazos corren los offsets de las siguientes"),
    # ── rótulo ──────────────────────────────────────────────────────────
    ("R1", MEN, '                               parientes_cuentan_ambas=True,\n                               ai_mode_fuentes=True),',
     '                               parientes_cuentan_ambas=True,\n                               ai_mode_fuentes=False),',
     "alias-v10 sin la regla 11"),
    ("R2", MEN, '            ai_mode_fuentes="aimode" in tokens,',
     '            ai_mode_fuentes=False,',
     "el token exp no prende la regla"),
    ("R3", MEN, 'MATCHER_VERSION = "alias-v10"', 'MATCHER_VERSION = "alias-v9"',
     "el default sigue en v9"),
]

_reloj = [int(time.time()) + 10]


def escribir(ruta: Path, texto: str) -> None:
    """Fecha de modificación nueva cada vez: sin esto un mutante del mismo
    tamaño reutiliza el `.pyc` viejo."""
    ruta.write_text(texto, encoding="utf-8")
    _reloj[0] += 1
    os.utime(ruta, (_reloj[0], _reloj[0]))


def correr(todos: bool = False) -> tuple[bool, str]:
    r = subprocess.run(
        [sys.executable, "-m", "pytest", *TESTS, *([] if todos else ["-x"]),
         "-q", "--tb=no", "-rf", "-p", "no:cacheprovider"],
        cwd=RAIZ, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(RAIZ),
             "PYTHONDONTWRITEBYTECODE": "1"})
    return r.returncode == 0, r.stdout or ""


def main() -> int:
    solo = sys.argv[sys.argv.index("--solo") + 1] if "--solo" in sys.argv else None
    base_ok, salida = correr()
    if not base_ok:
        print("La línea base NO está en verde; un mutante «muerto» no diría nada.\n",
              salida)
        return 2
    sobreviven, sin_aplicar = [], []
    vistos_fallar: set[str] = set()
    informe = "--informe" in sys.argv
    elegidos = [m for m in MUTANTES if not solo or m[0] == solo]
    for ident, ruta, antes, despues, por_que in elegidos:
        original = ruta.read_text(encoding="utf-8")
        if original.count(antes) != 1:
            print(f"{ident:4} SIN APLICAR (aparece {original.count(antes)} veces)")
            sin_aplicar.append(ident)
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
        if ok:
            sobreviven.append(ident)
        print(f"{ident:4} {'SOBREVIVE' if ok else 'muerto':9} {por_que}",
              flush=True)
    n = len(elegidos) - len(sin_aplicar)
    print(f"\n{n - len(sobreviven)} de {n} aplicados muertos; sobreviven: "
          f"{sobreviven or 'ninguno'}; sin aplicar: {sin_aplicar or 'ninguno'}")
    if informe:
        total = subprocess.run(
            [sys.executable, "-m", "pytest", *TESTS, "--collect-only", "-q",
             "-p", "no:cacheprovider"], cwd=RAIZ, capture_output=True, text=True,
            env={**os.environ, "PYTHONPATH": str(RAIZ)}).stdout
        ids = {l for l in total.splitlines() if "::" in l}
        print(f"tests: {len(ids)}; vistos fallar con algún mutante: "
              f"{len(vistos_fallar & ids)}; nacidos verdes: "
              f"{len(ids - vistos_fallar)}")
        for nombre in sorted(ids - vistos_fallar):
            print("  nacido verde:", nombre)
    return 1 if (sobreviven or sin_aplicar) else 0


if __name__ == "__main__":
    raise SystemExit(main())
