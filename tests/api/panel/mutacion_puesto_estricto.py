"""Mutación del puesto estricto y el pin sin margen (C22 §5).

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_puesto_estricto.py
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_puesto_estricto.py --solo 7
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_puesto_estricto.py --seco

Aplica cada mutante sobre el archivo real, corre `test_puesto_estricto.py` y
`test_alimentos.py` y restaura el archivo SIEMPRE. `--solo ID` confirma que un
vivo se aplicó (las veces que aparece el texto mutado tiene que ser > 0). Un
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
P = "segunlaia/api/panel/"
STORE, VIS, APP, VOC, MAIN = (P + "store.py", P + "vistas.py", P + "app.py",
                              P + "vocabulario.py", P + "__main__.py")
TESTS = ["tests/api/panel/test_puesto_estricto.py", "tests/api/panel/test_alimentos.py"]

MUTANTES = [
    # ── el pin sin margen ──
    ("pin: la fórmula de Visibilidad sin margen es otra", STORE,
     '"visibilidad": "vis-f5+f-f3f850d2ce1f",', '"visibilidad": "vis-f5+f-000000000000",'),
    ("pin: la de Confiabilidad sin margen es otra", STORE,
     '"confiabilidad": "conf-f8+f-10338ebfc000",', '"confiabilidad": "conf-f8+f-000000000000",'),
    ("pin: la de Recomendación sin margen es otra", STORE,
     'FORMULA_VERSION_RECOMENDACION: str | None = "rec-f7+f-60580d6dcac4"',
     'FORMULA_VERSION_RECOMENDACION: str | None = "rec-f7+f-000000000000"'),
    ("pin: el nombre del nivel sin margen", STORE,
     'CONFIANZA_SIN_MARGEN = "sin_margen"', 'CONFIANZA_SIN_MARGEN = "sin-margen"'),
    ("pin: el interruptor vuelve al pin anterior", STORE,
     'CONFIANZA_UMBRAL = CONFIANZA_SIN_MARGEN', 'CONFIANZA_UMBRAL = CONFIANZA_CON_MARGEN'),
    ("pin: sin margen pide la fórmula anterior", STORE,
     "        fijadas = dict(FORMULA_VERSION)\n        if FORMULA_VERSION_RECOMENDACION:",
     "        fijadas = dict(FORMULA_VERSION_CON_MARGEN)\n        if FORMULA_VERSION_RECOMENDACION:"),
    ("pin: el almacén no pasa la confianza a la fórmula", STORE,
     "            dimension, escenario_pesos, confianza_umbral)\n        self.reactivos = reactivos_de(dimension)",
     "            dimension, escenario_pesos)\n        self.reactivos = reactivos_de(dimension)"),
    ("pin: el arranque no mira el pin de la confianza", MAIN,
     "            store_mod.DIMENSION_RECOMENDACION, base.escenario_pesos,\n            base.confianza_umbral)",
     "            store_mod.DIMENSION_RECOMENDACION, base.escenario_pesos)"),
    # ── la posición ──
    ("posición: vuelve el umbral", VIS,
     '        "hay_empate": bool(empatadas),\n        "de_texto": SM.de_texto(de) if de else None,',
     '        "hay_empate": bool(empatadas),\n        "umbral": fila.get("umbral_empate_categoria"),\n        "de_texto": SM.de_texto(de) if de else None,'),
    ("posición: el empate se dice con margen", VIS,
     'f"Comparte el puesto {puesto} con {con}: tienen exactamente el mismo "\n        "puntaje."',
     'f"Comparte el puesto {puesto} con {con}: las separa menos que el margen "\n        "de ruido."'),
    ("posición: el hay_empate siempre falso", VIS,
     '        "hay_empate": bool(empatadas),', '        "hay_empate": False,'),
    ("posición: el texto de empate sin concordancia", VIS,
     '            "empatada con " + _plural(len(empatadas), "marca", "marcas")',
     '            "empatada con " + str(len(empatadas)) + " marcas"'),
    ("posición: el puesto sin tamaño", VIS,
     '        "texto": SM.texto_del_puesto(puesto, de) if puesto and de else None,',
     '        "texto": f"{puesto}º" if puesto and de else None,'),
    # ── bandas, cabecera y podio ──
    ("bandas: no agrupan por puesto", VIS,
     '        por_puesto.setdefault(f.get("posicion_categoria"), []).append(f)',
     '        por_puesto.setdefault(f.get("brand_id"), []).append(f)'),
    ("bandas: el empate se dice con margen", VIS,
     '                    "puntaje, por eso comparten puesto."',
     '                    "puntaje y por eso no se distinguen."'),
    ("bandas: la banda de una marca dice empate", VIS,
     '                "hay_empate": len(grupo) > 1,', '                "hay_empate": len(grupo) >= 1,'),
    ("cabecera: vuelve el margen", VIS,
     '        "comparten puesto las que tienen exactamente el mismo."',
     '        "comparten puesto las que están dentro del margen de ruido."'),
    ("podio: el casillero parte una banda con margen", VIS,
     'f"El {puesto}º puesto lo comparten {cuantas} marcas con el mismo "\n        "puntaje.',
     'f"El {puesto}º puesto lo comparten {cuantas} marcas que no se distinguen "\n        "por margen.'),
    ("podio: el texto del casillero no cuenta las marcas", VIS,
     '                    "texto": f"{cuantas} marcas con el mismo puntaje",',
     '                    "texto": "marcas con el mismo puntaje",'),
    ("araña: la comparación habla de orden sin sentido", VIS,
     'f"{frase} Comparte el puesto con {fila.get(\'nombre\')}: tienen el "\n            "mismo puntaje."',
     'f"{frase} Comparte el puesto con {fila.get(\'nombre\')}: el orden "\n            "no significa nada."'),
    # ── payload sin margen ni sensibilidad ──
    ("fila: vuelve la sensibilidad", VIS,
     '        "percentil": percentil(f),\n', '        "percentil": percentil(f),\n        "sensibilidad": {"alta": False},\n'),
    ("categoría: vuelve el umbral de la ficha", APP,
     '            "marcas": len(filas),\n            # La bajada',
     '            "marcas": len(filas),\n            "umbral_empate": 5.0,\n            # La bajada'),
    ("tarjeta: vuelve el umbral", VIS,
     '        "texto_marcas": _plural(cuantas, "marca", "marcas"),',
     '        "texto_marcas": _plural(cuantas, "marca", "marcas"),\n        "umbral_empate": 5.0,'),
    ("selector: vuelven las marcas sensibles", STORE,
     "               COUNTIF(puntaje = 0) AS marcas_en_cero",
     "               COUNTIF(puntaje = 0) AS marcas_en_cero, 0 AS marcas_sensibles"),
    # ── la franja ──
    ("franja: el ranking de la ficha va de menor a mayor", "segunlaia/api/panel/sin_menciones.py",
     "        0 if f.get(\"sin_menciones\") else -(f.get(\"puntaje\") or 0),",
     "        0 if f.get(\"sin_menciones\") else (f.get(\"puntaje\") or 0),"),
    ("franja: el ranking no trae el puesto", VIS,
     '"puntaje": f.get("puntaje"), "puesto": f.get("posicion_categoria")}\n        for f in SM.ordenar(list(filas or []))',
     '"puntaje": f.get("puntaje"), "puesto": None}\n        for f in SM.ordenar(list(filas or []))'),
    ("franja: la ficha no trae el ranking", APP,
     '            "ranking": vistas.ranking_de_categoria(filas_cat, f),',
     '            "ranking": [],'),
    # ── el tramo por signo ──
    ("tramo: el cero cuenta como positivo", VIS,
     "    if v > 0:\n        tramo, frase = \"positivo\", FRASE_POSITIVA",
     "    if v >= 0:\n        tramo, frase = \"positivo\", FRASE_POSITIVA"),
    ("tramo: vuelve la frase del medio", VIS,
     'FRASE_CERO = "Ni a favor ni en contra"', 'FRASE_CERO = "Sin una tendencia clara"'),
    ("tramo: el negativo exige un margen", VIS,
     "    elif v < 0:\n        tramo, frase = \"negativo\", FRASE_NEGATIVA",
     "    elif v < -10.18:\n        tramo, frase = \"negativo\", FRASE_NEGATIVA"),
    ("tramo: la Recomendación tiene tramo medio", VIS,
     "    elif v < 0:\n        tramo, frase = \"negativo\", FRASE_DESACONSEJADA",
     "    elif v < -10.18:\n        tramo, frase = \"negativo\", FRASE_DESACONSEJADA"),
    ("tramo: la ayuda de la Recomendación habla de tendencia", VIS,
     '        "desaconsejan más de lo que la recomiendan.")',
     '        "desaconsejan más de lo que la recomiendan. Sin tendencia entre -10 y 10.")'),
]


def _correr(tests):
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rA", *tests],
        cwd=RAIZ, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(RAIZ), "PYTHONDONTWRITEBYTECODE": "1",
             "PANEL_DIMENSION_VIVA": "", "GOOGLE_APPLICATION_CREDENTIALS": "/nonexistente"})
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
                veces = nuevo.count(mutado) if mutado else int(nuevo != texto)
                print(f"[{i}] aplicado: el archivo {'cambió' if nuevo != texto else 'NO cambió'}; "
                      f"el texto mutado aparece {veces} veces en {archivo}")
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
    verdes = sorted(todos - vistos)
    print(f"\nmutantes: {len(muertos)} muertos de {len(MUTANTES)}; vivos: {len(vivos)}")
    print(f"tests: {len(todos)} en total; vistos fallar {len(todos & vistos)}; "
          f"nacidos verdes {len(verdes)}")
    for t in verdes:
        print(f"  nacido verde: {t}")
    return 1 if vivos else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
