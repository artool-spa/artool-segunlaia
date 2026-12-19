"""Arnés de mutación de `alias-v11` (`menciones.py` y `ai_mode.py`): URL
hasta el paréntesis, «Red» como sustantivo común (también al inicio de
oración) y tarjetas con título.

NO es un test (el nombre no empieza con `test_`): se corre a mano, en un
worktree aislado y con el árbol commiteado,

    PYTHONPATH=. python tests/scoring/mutacion_matcher_v11.py [--solo ID] [--informe]

Aplica, de a uno, cada mutante de `MUTANTES` sobre su archivo, corre
`TESTS` y restaura el archivo SIEMPRE (`finally`). Un mutante «SOBREVIVE» si
todos los tests siguen en verde: ahí falta un test. Un mutante cuyo texto no
aparece exactamente una vez no se aplica y se reporta aparte (no está vivo).

`--informe` corre cada mutante sin `-x` y cuenta los tests que vieron fallar
a algún mutante («vistos fallar») y los que no («nacidos verdes»).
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
TESTS = ["tests/scoring/test_matcher_v11.py",
         "tests/scoring/test_ai_mode_fuentes.py"]

# (id, archivo, antes, después, por qué). `antes` aparece EXACTAMENTE una vez.
MUTANTES = [
    # ── URL hasta el paréntesis ─────────────────────────────────────────
    ("U1", MEN, "        return normalizar_con_mapa(crudo,\n                                   self._config.url_cierra_parentesis)",
     "        return normalizar_con_mapa(crudo,\n                                   False)",
     "el matcher ignora la perilla de la URL"),
    ("U2", MEN, 'r"https?://(?:[^\\s()]|\\([^\\s()]*\\))+", 1))',
     'r"https?://(?:[^\\s(]|\\([^\\s()]*\\))+", 1))',
     "la URL vuelve a comerse el `)` y lo que sigue"),
    ("U3", MEN, 'r"https?://(?:[^\\s()]|\\([^\\s()]*\\))+", 1))',
     'r"https?://(?:[^\\s()])+", 1))',
     "la URL corta en el primer paréntesis de un par"),
    ("U4", MEN, "    patron = _URL_HASTA_PARENTESIS if hasta_parentesis else _URL",
     "    patron = _URL",
     "enmascarar_urls ignora el argumento"),
    ("U5", MEN, "    patron = _URL_HASTA_PARENTESIS if hasta_parentesis else _URL",
     "    patron = _URL_HASTA_PARENTESIS",
     "v10 también corta en el paréntesis"),
    # ── «Red» como sustantivo común ─────────────────────────────────────
    ("R1", MEN, "        if (self._config.alias_sustantivo_comun\n                and _es_sustantivo_comun(brand_id, m, texto)):",
     "        if (False\n                and _es_sustantivo_comun(brand_id, m, texto)):",
     "la regla no se aplica"),
    ("R2", MEN, "        if (self._config.alias_sustantivo_comun\n                and _es_sustantivo_comun(brand_id, m, texto)):",
     "        if (True\n                and _es_sustantivo_comun(brand_id, m, texto)):",
     "la regla se aplica también en v10"),
    ("R3", MEN, '_PREPOSICIONES_DE_SUSTANTIVO = frozenset({"de", "del"})',
     '_PREPOSICIONES_DE_SUSTANTIVO = frozenset({"de"})',
     "«Red del…» cuenta"),
    ("R4", MEN, "    if palabra.lower() in _PREPOSICIONES_DE_SUSTANTIVO:\n        return True",
     "    if palabra.lower() in _PREPOSICIONES_DE_SUSTANTIVO:\n        return False",
     "«Red de…» cuenta"),
    ("R5", MEN, "    return palabra[:1].isupper() and palabra.lower() not in permitidas",
     "    return False",
     "«Red» + otro nombre propio cuenta"),
    ("R6", MEN, "    return palabra[:1].isupper() and palabra.lower() not in permitidas",
     "    return palabra[:1].isupper()",
     "«Red Metropolitana» deja de contar"),
    ("R7", MEN, '_PALABRA_SIGUIENTE = re.compile(r"[ \\t]{1,3}([0-9A-Za-z]+)")',
     '_PALABRA_SIGUIENTE = re.compile(r"\\s{1,3}([0-9A-Za-z]+)")',
     "la palabra siguiente puede estar en otra línea"),
    ("R8", MEN, "        m.group(0).lower())\n    if permitidas is None:",
     "        m.group(0))\n    if permitidas is None:",
     "«RED» en mayúsculas escapa a la regla"),
    ("R9", MEN, '"metropolitana", "metropolitano", "movilidad", "mobility", "app"})}',
     '"metropolitana", "metropolitano", "movilidad", "mobility"})}',
     "«Red App» deja de contar"),
    ("R10", MEN, '"metropolitana", "metropolitano", "movilidad", "mobility", "app"})}',
     '"metropolitana", "movilidad", "mobility", "app"})}',
     "«Red Metropolitano» deja de contar"),
    ("R11", MEN, "    siguiente = _PALABRA_SIGUIENTE.match(texto, m.end())\n    if siguiente is None:\n",
     "    siguiente = _PALABRA_SIGUIENTE.match(texto, m.start())\n    if siguiente is None:\n",
     "mira la palabra equivocada"),
    # ── tarjetas con título ─────────────────────────────────────────────
    ("T1", MEN, "                intervalos += AM.colas_de_tarjetas(crudo, raw_item)",
     "                intervalos += []",
     "el matcher no enmascara las colas"),
    ("T2", MEN, "                if raw_item is _OMITIDA:\n                    raise ValueError(\n                        f\"{self._matcher_version!r} enmascara la cola",
     "                if False:\n                    raise ValueError(\n                        f\"{self._matcher_version!r} enmascara la cola",
     "sin crudo no levanta"),
    ("T3", MEN, "            if cfg.ai_mode_tarjetas_con_titulo:\n                if raw_item",
     "            if True:\n                if raw_item",
     "v10 también enmascara colas"),
    ("T4", AM, "        out.append((m.start(1), m.end(1), TIPO_COLA_TARJETA))",
     "        out.append((m.start(1), cuerpo.find(\"\\n\", m.end(1)), TIPO_COLA_TARJETA))",
     "la cola se come la descripción"),
    ("T5", AM, "        out.append((m.start(1), m.end(1), TIPO_COLA_TARJETA))",
     "        out.append((m.start(), m.end(1), TIPO_COLA_TARJETA))",
     "la cola se come el título"),
    ("T6", AM, "    if lugar.get(\"rating\") is not None:\n        campos.append(_CALIFICACION)",
     "    if False:\n        campos.append(_CALIFICACION)",
     "la calificación no se espera"),
    ("T7", AM, '_CALIFICACION = r"[\\d.,]+★(?:[ \\t]+\\\\?\\([^()\\n]*?\\\\?\\))?"',
     '_CALIFICACION = r"[\\d.,]+★(?:[ \\t]+\\\\?\\([^()\\n]*?\\\\?\\))"',
     "las reseñas son obligatorias"),
    ("T8", AM, 'CAMPOS_DE_COLA = ("type", "address", "open_state")',
     'CAMPOS_DE_COLA = ("type", "address")',
     "el estado no se enmascara"),
    ("T9", AM, "        desde = m.end()\n    return out",
     "        desde = 0\n    return out",
     "dos tarjetas iguales enmascaran la misma línea"),
    ("T10", AM, "    corte = corte_referencias(texto)\n    cuerpo = texto if corte is None else texto[:corte]\n    out: list[Intervalo] = []",
     "    corte = corte_referencias(texto)\n    cuerpo = texto\n    out: list[Intervalo] = []",
     "las colas entran en el bloque de fuentes"),
    ("T11", AM, "    return \"\".join((r\"\\\\?\" + re.escape(c)) if c in _ESCAPABLES_MD",
     "    return \"\".join((r\"\\\\?\" + re.escape(c)) if False",
     "el título escapado no calza"),
    ("T12", AM, '    return re.compile(r"(?m)^[ \\t]*[-*][ \\t]+" + _literal_md(titulo)',
     '    return re.compile(r"(?m)^[ \\t]*[*][ \\t]+" + _literal_md(titulo)',
     "la viñeta `-` no se reconoce"),
    ("T13", MEN, "        if cfg.ai_mode_fuentes and plataforma == AM.PLATAFORMA:\n            intervalos",
     "        if cfg.ai_mode_fuentes:\n            intervalos",
     "las colas se enmascaran en todas las plataformas"),
    ("T14", MEN, '        if config.ai_mode_tarjetas_con_titulo and not config.ai_mode_fuentes:',
     '        if False:',
     "la perilla sin la regla 11 no levanta"),
    # ── «Red» al inicio de oración ──────────────────────────────────────
    ("I1", MEN, "        if (self._config.sustantivo_al_inicio\n                and _sustantivo_al_inicio(brand_id, m, texto)):",
     "        if (False\n                and _sustantivo_al_inicio(brand_id, m, texto)):",
     "la regla del inicio no se aplica"),
    ("I2", MEN, "        if (self._config.sustantivo_al_inicio\n                and _sustantivo_al_inicio(brand_id, m, texto)):",
     "        if (True\n                and _sustantivo_al_inicio(brand_id, m, texto)):",
     "la regla del inicio se aplica también en v10"),
    ("I3", MEN, "    if siguiente is None or not siguiente.group(1)[:1].islower():",
     "    if siguiente is None:",
     "al inicio no cuenta aunque siga un número"),
    ("I4", MEN, "    return not antes or antes[-1] in _ABRE_ORACION",
     "    return True",
     "no cuenta tampoco en medio de la oración"),
    ("I5", MEN, "    return not antes or antes[-1] in _ABRE_ORACION",
     "    return bool(antes) and antes[-1] in _ABRE_ORACION",
     "el comienzo del texto no abre oración"),
    ("I6", MEN, '_ANTES_DE_PALABRA = " \\t\\"\'“‘«([¿¡"',
     '_ANTES_DE_PALABRA = " \\t\\"\'“‘([¿¡"',
     "la comilla « no se salta"),
    ("I7", MEN, '_ABRE_ORACION = frozenset("\\n.!?:-|#>•")',
     '_ABRE_ORACION = frozenset("\\n.!?:-#>•")',
     "la celda de tabla no abre oración"),
    ("I8", MEN, '_ABRE_ORACION = frozenset("\\n.!?:-|#>•")',
     '_ABRE_ORACION = frozenset(".!?:-|#>•")',
     "el salto de línea no abre oración"),
    ("I9", MEN, '_ABRE_ORACION = frozenset("\\n.!?:-|#>•")',
     '_ABRE_ORACION = frozenset("\\n.!?:-|#>")',
     "la viñeta • no abre oración"),
    ("I10", MEN, '_ABRE_ORACION = frozenset("\\n.!?:-|#>•")',
     '_ABRE_ORACION = frozenset("\\n.!?:|#>•")',
     "la viñeta - no abre oración"),
    ("I11", MEN, '_ABRE_ORACION = frozenset("\\n.!?:-|#>•")',
     '_ABRE_ORACION = frozenset("\\n!?:-|#>•")',
     "el punto no abre oración"),
    ("I12", MEN, '_ABRE_ORACION = frozenset("\\n.!?:-|#>•")',
     '_ABRE_ORACION = frozenset("\\n.!?-|#>•")',
     "los dos puntos no abren oración"),
    ("I13", MEN, '_ABRE_ORACION = frozenset("\\n.!?:-|#>•")',
     '_ABRE_ORACION = frozenset("\\n.!?:-|>•")',
     "el encabezado no abre oración"),
    ("I14", MEN, "    if m.group(0).lower() not in ALIAS_SUSTANTIVO_COMUN.get(brand_id, {}):\n        return False\n    siguiente",
     "    if m.group(0).lower() not in ALIAS_SUSTANTIVO_COMUN.get(brand_id, {}):\n        pass\n    siguiente",
     "la regla del inicio se aplica a toda marca"),
    ("I15", MEN, "    siguiente = _PALABRA_SIGUIENTE.match(texto, m.end())\n    if siguiente is None or",
     "    siguiente = _PALABRA_SIGUIENTE.match(texto, m.start())\n    if siguiente is None or",
     "la regla del inicio mira la palabra equivocada"),
    # ── bloque de tarjeta estricto ──────────────────────────────────────
    ("E1", AM, "    return not estricta or any(",
     "    return True or any(",
     "la prosa «Cómo llegar» vuelve a ser tarjeta"),
    ("E2", MEN, "        estricta = self._config.ai_mode_tarjetas_con_titulo",
     "        estricta = False",
     "el matcher no usa el bloque estricto"),
    ("E3", AM, "        isinstance(l, dict) and l.get(\"text\") == TEXTO_COMO_LLEGAR",
     "        isinstance(l, dict) and l.get(\"text\") == TEXTO_SITIO_WEB",
     "exige «Sitio web» en vez de «Cómo llegar»"),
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
