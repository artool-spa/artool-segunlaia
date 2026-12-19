"""Arnés de mutación del detector de ruido de Copilot.

NO es un test (el nombre no empieza con `test_`): se corre a mano,

    PYTHONPATH=. python tests/scoring/mutacion_ruido.py [--solo ID] [--informe]

Aplica, de a uno, cada mutante de `MUTANTES` sobre `segunlaia/scoring/ruido.py`,
corre `tests/scoring/test_ruido.py` y restaura el archivo SIEMPRE (`finally`).
Un mutante «SOBREVIVE» si todos los tests siguen en verde: ahí falta un test.

`--informe` corre cada mutante sin `-x` y cuenta cuántos de los tests vieron
fallar a algún mutante («vistos fallar») y cuántos no («nacidos verdes»: nunca
se les vio fallar; su valor es el de un control, no el de una guardia).

Mutantes que se probaron y se retiraron por EQUIVALENTES (no cambian la salida,
así que ningún test puede verlos): `previo_fin` con `>` en vez de `>=` y la
guarda `inicio >= previo_fin` (la tarjeta que se solapa con la previa se
funde con ella en `_normalizar`), `^` de la plantilla (`re.match` ya ancla),
`search` en vez de `match` con `^`, y `cols <= h` (el `while cols < h` no
entra). Tampoco se mutó `+N` múltiple: no es una regla de la propuesta.

Va en el repo y no en el scratchpad porque la cifra «N de N muertos» que
reporta el PR es un hecho de este archivo: quien quiera comprobarla lo corre.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
RUIDO = RAIZ / "segunlaia" / "scoring" / "ruido.py"
TESTS = ["tests/scoring/test_ruido.py"]

# (id, antes, después, por qué). `antes` tiene que aparecer EXACTAMENTE una vez.
MUTANTES = [
    # ── constantes de la regla ──────────────────────────────────────────
    ("K1", "TITULO_MIN = 8", "TITULO_MIN = 9",
     "un título de 8 caracteres deja de buscarse"),
    ("K2", "TITULO_MIN = 8", "TITULO_MIN = 7",
     "un título de 7 caracteres empieza a buscarse"),
    ("K3", "ETIQUETA_MAX = 80", "ETIQUETA_MAX = 79",
     "la etiqueta duplicada máxima baja a 79"),
    ("K4", "ETIQUETA_MIN = 3", "ETIQUETA_MIN = 4",
     "la etiqueta mínima sube a 4"),
    ("K5", "ETIQUETA_MIN = 3", "ETIQUETA_MIN = 2",
     "una etiqueta de 2 caracteres cuenta como duplicado"),
    ("K6", "ENCADENADA_MAX = 40", "ENCADENADA_MAX = 39",
     "el encadenado se corta a 39"),
    ("K7", "ENCADENADA_MAX = 40", "ENCADENADA_MAX = 41",
     "el encadenado se alarga a 41"),
    ("K8", "HUECO_MAX_LINEAS = 80", "HUECO_MAX_LINEAS = 79",
     "el hueco máximo baja una línea"),
    ("K9", "HUECO_MAX_LINEAS = 80", "HUECO_MAX_LINEAS = 81",
     "el hueco máximo sube una línea"),
    ("K10", "_VENTANA = 160", "_VENTANA = 159",
     "la ventana hacia atrás no alcanza para 80 + 80"),
    ("K11", 'VERSION = "copilot-ruido-v1"', 'VERSION = "copilot-ruido-v2"',
     "la versión cambia sin que cambie la regla"),
    # ── tarjetas ────────────────────────────────────────────────────────
    ("T1", 'if texto[a - 2:a] != ". ":', 'if texto[a - 1:a] != " ":',
     "basta un espacio antes del título (prosa se traga)"),
    ("T2", 'if texto[a - 2:a] != ". ":', 'if False:',
     "cualquier aparición del título es tarjeta"),
    ("T3", "spans.sort(key=lambda s: (s[0], -s[1]))",
     "spans.sort(key=lambda s: (s[0], s[1]))",
     "ante dos títulos con el mismo comienzo gana el corto"),
    ("T4", "        if a >= ultimo:", "        if a > ultimo:",
     "dos títulos que se tocan se descartan"),
    ("T5", "        if a >= ultimo:", "        if True:",
     "los títulos solapados no se resuelven"),
    ("T6", r're.escape(x) + r"(?:\+\d+)?$"', r'x + r"(?:\+\d+)?$"',
     "el patrón de la etiqueta no se escapa («.» comodín)"),
    ("T7", r're.escape(x) + r"(?:\+\d+)?$"', r're.escape(x) + r"$"',
     "la etiqueta con «+N» deja de reconocerse"),
    ("T9", "for largo in range(min(ETIQUETA_MAX, len(seg)), ETIQUETA_MIN - 1, -1):",
     "for largo in range(ETIQUETA_MIN, min(ETIQUETA_MAX, len(seg)) + 1):",
     "se toma la etiqueta más corta en vez de la más larga"),
    ("T12", "elif (previo_fin is not None and previo_fin < fin_etiqueta",
     "elif (previo_fin is not None and previo_fin <= fin_etiqueta",
     "un título pegado al anterior se encadena con etiqueta vacía"),
    ("T13", "and fin_etiqueta - previo_fin <= ENCADENADA_MAX",
     "and fin_etiqueta - previo_fin < ENCADENADA_MAX",
     "el encadenado de exactamente 40 se descarta"),
    ("T14", "and fin_etiqueta - previo_fin <= ENCADENADA_MAX", "",
     "el encadenado no tiene tope de largo"),
    ("T15", 'and not re.search(r"[|\\n]", texto[previo_fin:fin_etiqueta])):',
     'and not re.search(r"[|]", texto[previo_fin:fin_etiqueta])):',
     "el encadenado cruza un salto de línea"),
    ("T16", 'and not re.search(r"[|\\n]", texto[previo_fin:fin_etiqueta])):',
     'and not re.search(r"[\\n]", texto[previo_fin:fin_etiqueta])):',
     "el encadenado cruza una celda de tabla"),
    ("T17", "            sin_resolver.append((a, b))\n            span = None",
     "            span = None",
     "los residuos dejan de señalarse"),
    ("T18", "            span = (previo_fin, b)", "            span = (fin_etiqueta, b)",
     "la tarjeta encadenada empieza en el punto y no tras el título previo"),
    ("T19", "            span = (inicio, b)", "            span = (inicio, a)",
     "la tarjeta termina antes del título"),
    ("T20", "        previo_fin = b\n", "        pass\n",
     "no se recuerda dónde terminó la tarjeta previa"),
    ("T21", "        if isinstance(t, str) and len(t) >= TITULO_MIN:",
     "        if isinstance(t, str):",
     "se aceptan títulos de cualquier largo"),
    # ── pipe de apertura ────────────────────────────────────────────────
    ("P1", "    if m and _CIERRE_CELDA.match(texto, b):", "    if m:",
     "el pipe se incluye aunque la celda siga con texto"),
    ("P2", "        if a - ini <= 3:", "        if a - ini <= 2:",
     "el pipe a tres caracteres ya no se incluye"),
    ("P3", "        if a - ini <= 3:", "        if True:",
     "se incluye un pipe lejano"),
    ("P4", "    ventana_ini = max(0, a - 4)", "    ventana_ini = max(0, a - 2)",
     "la ventana del pipe es demasiado corta"),
    ("P5", 'return a\n\n\n# ----', 'return a - 1\n\n\n# ----',
     "sin pipe, el inicio se corre un carácter"),
    ("P6", r'_CIERRE_CELDA = re.compile(r"[ \t]*(?:\||\n|$)")',
     r'_CIERRE_CELDA = re.compile(r"[ \t]*(?:\||$)")',
     "una celda que cierra con salto de línea no cuenta"),
    # ── widget: plantilla ───────────────────────────────────────────────
    ("W1", r'r"^[ \t]*(?:Use Ctrl \+ scroll to zoom the map"',
     r'r"^[ \t]*(?:Use Ctrl \+ scroll to zoom the maps"',
     "la plantilla de Ctrl + scroll deja de coincidir"),
    ("W2", r'r"|Use two fingers to move the map"', r'r"|Use two fingers to move"',
     "la plantilla de dos dedos acepta solo un prefijo"),
    ("W3", r'r"|© \d{4} TomTom.*"', r'r"|© \d{4} TomTom"',
     "«© AAAA TomTom, …» con cola deja de coincidir"),
    ("W4", r'r"|\[Directions\]\(https://www\.bing\.com/maps/directions.*)[ \t]*$"',
     r'r"|\[Directions\]\(https://www\.bing\.com/maps/directions)[ \t]*$"',
     "la línea de Directions con parámetros deja de coincidir"),
    ("W6", r'.*)[ \t]*$"', r'.*)"',
     "la plantilla ya no exige ser la línea entera"),
    ("W8", "out.append((offs[i], offs[i] + len(ln), TIPO_WIDGET_PLANTILLA))",
     "out.append((offs[i], offs[i] + len(ln) + 1, TIPO_WIDGET_PLANTILLA))",
     "el intervalo de plantilla se come el salto de línea"),
    # ── widget: hueco ───────────────────────────────────────────────────
    ("H1", "            if cols < h and not _SEPARADOR_TABLA.match(ln):",
     "            if cols < h:",
     "la fila de separación se toma como fila incompleta"),
    ("H3", 'if j < len(lineas) and es_fila(j) and "TomTom" in "\\n".join(hueco):',
     'if j < len(lineas) and es_fila(j):',
     "cualquier hueco entre filas es widget"),
    ("H4", 'if j < len(lineas) and es_fila(j) and "TomTom" in "\\n".join(hueco):',
     'if j < len(lineas) and es_fila(j) and "TomTon" in "\\n".join(hueco):',
     "la señal TomTom del hueco se escribe mal"),
    ("H5", "                        cols += _ncols(lineas[j])", "                        cols += 0",
     "una fila ya completada sigue absorbiendo huecos"),
    ("H6", "                        cols += _ncols(lineas[j])", "                        cols += 99",
     "una fila con dos huecos solo cierra el primero"),
    ("H7", "                        out.append((offs[i + 1], offs[j - 1] + len(lineas[j - 1]),",
     "                        out.append((offs[i], offs[j - 1] + len(lineas[j - 1]),",
     "el hueco incluye la fila incompleta"),
    ("H8", "                        out.append((offs[i + 1], offs[j - 1] + len(lineas[j - 1]),",
     "                        out.append((offs[i + 1], offs[j] + len(lineas[j]),",
     "el hueco incluye la fila siguiente"),
    ("H9", "                    while j < len(lineas) and not es_fila(j) and j - i < HUECO_MAX_LINEAS:",
     "                    while j < len(lineas) and not es_fila(j):",
     "el hueco no tiene tope de líneas"),
    ("H10", "        if ln.strip() == \"\" and not (i + 1 < len(lineas) and es_fila(i + 1)):\n            h = None",
     "        if ln.strip() == \"\":\n            h = None",
     "una línea en blanco dentro de la tabla reinicia el ancho"),
    ("H11", "        if ln.strip() == \"\" and not (i + 1 < len(lineas) and es_fila(i + 1)):\n            h = None",
     "        if False:\n            h = None",
     "el ancho de una tabla se hereda a la siguiente"),
    ("H12", "            if h is None:\n                h = _ncols(ln)",
     "            if h is None:\n                h = _ncols(ln) + 1",
     "el ancho de referencia es uno más que el encabezado"),
    ("H13", "    return len(_CELDA.split(s))", "    return len(s.split(\"|\"))",
     "el pipe escapado cuenta como separador de celda"),
    ("H14", '    if s.endswith("|"):\n        s = s[:-1]', '    if False:\n        s = s[:-1]',
     "el pipe de cierre cuenta como celda extra"),
    ("H15", '    if s.startswith("|"):\n        s = s[1:]', '    if False:\n        s = s[1:]',
     "el pipe de apertura cuenta como celda extra"),
    ("H16", "        return lineas[k].lstrip().startswith(\"|\")",
     "        return lineas[k].startswith(\"|\")",
     "una fila con sangría ya no es fila"),
    # ── normalización y enmascarado ─────────────────────────────────────
    ("N1", "        if out and a <= out[-1][1]:", "        if out and a < out[-1][1]:",
     "los intervalos que se tocan no se funden"),
    ("N2", "        if out and a <= out[-1][1]:", "        if False:",
     "los intervalos solapados no se funden"),
    ("N3", "            out[-1] = (pa, max(pb, b), pt)", "            out[-1] = (pa, b, pt)",
     "al fundir, un intervalo contenido acorta al mayor"),
    ("N4", "    for a, b, t in sorted(i for i in intervalos if i[1] > i[0]):",
     "    for a, b, t in (i for i in intervalos if i[1] > i[0]):",
     "los intervalos no se ordenan"),
    ("N5", "    for a, b, t in sorted(i for i in intervalos if i[1] > i[0]):",
     "    for a, b, t in sorted(intervalos):",
     "los intervalos vacíos no se descartan"),
    ("N6", "            if chars[k] != \"\\n\":", "            if True:",
     "el enmascarado borra los saltos de línea"),
    ("N7", '            chars[k] = " "', '            chars[k] = ""',
     "el enmascarado no preserva el largo"),
    ("N8", "    texto = answer_text or \"\"\n    tarjetas, sin_resolver",
     "    texto = answer_text or \"\"\n    sources = None\n    tarjetas, sin_resolver",
     "los sources se ignoran"),
    ("N9", "    intervalos.extend(_widget(texto))", "    pass",
     "el widget deja de detectarse"),
    ("N10", "        intervalos.append((_con_pipe_de_apertura(texto, a, b), b, TIPO_TARJETA))",
     "        intervalos.append((a, b, TIPO_TARJETA))",
     "el pipe de apertura nunca se incluye"),
    ("N11", "        intervalos.append((_con_pipe_de_apertura(texto, a, b), b, TIPO_TARJETA))",
     "        intervalos.append((_con_pipe_de_apertura(texto, a, b), b, TIPO_WIDGET_HUECO))",
     "la tarjeta se etiqueta con el tipo equivocado"),
]


_reloj = [int(time.time()) + 10]


def escribir(texto: str) -> None:
    """Escribe `ruido.py` con una fecha de modificación nueva cada vez. Sin
    esto, un mutante del MISMO tamaño escrito en el mismo segundo que la
    versión restaurada reutiliza el `.pyc` viejo y el test no ve el cambio
    (así «sobrevivió» una constante 80 -> 81 que los tests sí detectan)."""
    RUIDO.write_text(texto, encoding="utf-8")
    _reloj[0] += 1
    os.utime(RUIDO, (_reloj[0], _reloj[0]))


def correr(todos: bool = False) -> tuple[bool, str]:
    """`todos`: sin `-x`, para saber CUÁLES tests vieron fallar al mutante."""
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
    sobreviven = []
    vistos_fallar: set[str] = set()
    informe = "--informe" in sys.argv
    original = RUIDO.read_text(encoding="utf-8")
    elegidos = [m for m in MUTANTES if not solo or m[0] == solo]
    for ident, antes, despues, por_que in elegidos:
        if original.count(antes) != 1:
            print(f"{ident}: el texto a mutar aparece {original.count(antes)} "
                  "veces (tiene que ser 1)")
            sobreviven.append(ident)
            continue
        try:
            escribir(original.replace(antes, despues, 1))
            ok, salida_m = correr(todos=informe)
        finally:
            escribir(original)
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
            [sys.executable, "-m", "pytest", *TESTS, "--collect-only", "-q",
             "-p", "no:cacheprovider"], cwd=RAIZ, capture_output=True, text=True,
            env={**os.environ, "PYTHONPATH": str(RAIZ)}).stdout
        ids = {l for l in total.splitlines() if "::" in l}
        print(f"tests: {len(ids)}; vistos fallar con algún mutante: "
              f"{len(vistos_fallar & ids)}; nacidos verdes: "
              f"{len(ids - vistos_fallar)}")
        for nombre in sorted(ids - vistos_fallar):
            print("  nacido verde:", nombre)
    return 1 if sobreviven else 0


if __name__ == "__main__":
    raise SystemExit(main())
