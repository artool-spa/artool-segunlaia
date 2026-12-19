"""Mutación de la Confiabilidad en el panel.

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_confiabilidad.py
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_confiabilidad.py --solo 7

Aplica cada mutante sobre el archivo real, corre `test_confiabilidad.py` y
`test_fichas_de_grupo.py`, y restaura el archivo SIEMPRE (también ante
Ctrl-C). Reporta muertos y vivos, y tests VISTOS FALLAR contra NACIDOS
VERDES.

**`--solo ID` sirve para confirmar que un vivo se aplicó.** Imprime cuántas
veces aparece el texto mutado en el archivo mientras el mutante está puesto
(tiene que ser > 0) y si el archivo cambió. Un «vivo» con 0 veces no es un
sobreviviente: es un mutante que no llegó a aplicarse.

Un mutante cuyo texto original no aparece EXACTAMENTE una vez no se aplica y
aborta la corrida. No es un test de la suite: modifica el árbol.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
P = "segunlaia/api/panel/"
VIS, APP, MAIN = P + "vistas.py", P + "app.py", P + "__main__.py"
JS, CSS = P + "static/app.js", P + "static/styles.css"
TESTS = ["tests/api/panel/test_confiabilidad.py",
         "tests/api/panel/test_fichas_de_grupo.py"]

# (nombre, archivo, texto original, texto mutado). El ID es el número (1…).
# Reparados, no retirados (apuntaban a código que ya no existe): «la barra
# negativa empieza en el cero» y «la barra mide el valor entero» mutan la
# pintura de la barra en `pintarSerieDeBarra` (motor de movimiento); «la
# ficha no pinta la tarjeta de Confiabilidad» lleva la firma de hoy de
# `tarjetaConSigno` (con la comparación). Ninguno se retiró.
MUTANTES = [
    # ── los tramos y la cifra ──
    ("tramo: el borde superior pasa a positivo", VIS,
     "    if v > 0:\n        tramo, frase = \"positivo\", FRASE_POSITIVA",
     "    if v >= 0:\n        tramo, frase = \"positivo\", FRASE_POSITIVA"),
    ("tramo: el borde inferior pasa a negativo", VIS,
     "    elif v < 0:\n        tramo, frase = \"negativo\", FRASE_NEGATIVA",
     "    elif v <= 0:\n        tramo, frase = \"negativo\", FRASE_NEGATIVA"),
    ("tramo: frases cambiadas", VIS,
     'tramo, frase = "positivo", FRASE_POSITIVA',
     'tramo, frase = "positivo", FRASE_NEGATIVA'),
    ("tramo: vuelve un margen alrededor del cero", VIS,
     "    if v > 0:\n        tramo, frase = \"positivo\", FRASE_POSITIVA",
     "    if v > 10.18:\n        tramo, frase = \"positivo\", FRASE_POSITIVA"),
    ("tramo: se decide con el valor redondeado", VIS,
     "    v = float(valor)\n    if v >",
     "    v = round(float(valor))\n    if v >"),
    ("tramo: sin dato lleva frase de tendencia", VIS,
     '"frase": SIN_DATO_CONFIABILIDAD, "tramo": None}',
     '"frase": FRASE_SIN_TENDENCIA, "tramo": None}'),
    ("texto: la frase del medio cambia de redacción", VIS,
     'FRASE_CERO = "Ni a favor ni en contra"',
     'FRASE_CERO = "Sin tendencia"'),
    ("texto: la ayuda nombra la fórmula", VIS,
     '"derecha del cero) quiere decir que a la marca',
     '"derecha del cero, conf-f2) quiere decir que a la marca'),
    ("cifra: el positivo pierde el +", VIS,
     '("+" if v > 0 else _MENOS) + cifra',
     '("" if v > 0 else _MENOS) + cifra'),
    ("cifra: el menos es un guion", VIS,
     '("+" if v > 0 else _MENOS) + cifra',
     '("+" if v > 0 else "-") + cifra'),
    ("cifra: el cero lleva signo", VIS,
     "    if cifra == _cifra(0):",
     "    if False:"),
    ("ayuda: vuelve el párrafo del margen", VIS,
     '        "tono negativo que positivo.")\n\n\ndef confiabilidad(valor',
     '        "tono negativo que positivo. Entre -10 y 10 no hay una tendencia clara.")\n\n\ndef confiabilidad(valor'),
    ("ayuda: la escala dice 0 a 100", VIS,
     'f"La Confiabilidad va de {_MENOS}100 a 100. Un valor',
     'f"La Confiabilidad va de 0 a 100. Un valor'),
    # ── el grupo (servidor) ──
    ("grupo: las hijas de Confiabilidad sin frase", VIS,
     "            puntaje = (confiabilidad(p) if con_signo else",
     "            puntaje = (confiabilidad(p) if False else"),
    ("grupo: la hija negativa va primero", VIS,
     "sorted(r.marcas, key=lambda m: (-m[1], nombre_de(m[0])))",
     "sorted(r.marcas, key=lambda m: (m[1], nombre_de(m[0])))"),
    ("grupo: el promedio sin signo", VIS,
     '            "puntaje": (confiabilidad(r.puntaje) if con_signo else',
     '            "puntaje": (confiabilidad(abs(r.puntaje or 0)) if con_signo else'),
    ("grupo: sin datos sigue reclamando marca por marca", VIS,
     '                dim["parcial"], dim["aviso"] = False, None',
     '                pass'),
    ("grupo: no trae la ayuda", VIS,
     '            dim["ayuda"] = _ayuda_confiabilidad()\n',
     '            pass\n'),
    # ── app ──
    ("app: la ficha pide la Confiabilidad sin categoría", APP,
     "                store_confiabilidad.marca(brand_id, cid),\n",
     "                store_confiabilidad.marca(brand_id),\n"),
    ("app: la ficha no trae la Confiabilidad", APP,
     "        if store_confiabilidad is not None:\n"
     "            ficha[\"confiabilidad\"]",
     "        if False:\n"
     "            ficha[\"confiabilidad\"]"),
    ("app: el grupo no suma la Confiabilidad", APP,
     "            dims.append(vistas.DIMENSION_CONFIABILIDAD)\n",
     "            pass\n"),
    ("app: la dimensión sin filas revienta", APP,
     "        except SeleccionVacia:\n            return []\n        return [{**f, \"dimension\"",
     "        except ZeroDivisionError:\n            return []\n        return [{**f, \"dimension\""),
    ("app: las filas de Confiabilidad se marcan como Visibilidad", APP,
     '        return [{**f, "dimension": vistas.DIMENSION_CONFIABILIDAD}',
     '        return [{**f, "dimension": "visibilidad"}'),
    ("app: la Visibilidad no se marca y toma la del store", APP,
     '            filas = [*({**f, "dimension": dim} for f in filas),',
     '            filas = [*({**f, "dimension": "confiabilidad"} for f in filas),'),
    # ── arranque ──
    ("arranque: no se pasa el store de Confiabilidad", MAIN,
     "        store_confiabilidad=store_conf,\n", ""),
    ("arranque: el store de Confiabilidad con otro pin", MAIN,
     "        run_id=store.run_id,\n        matcher_version=store.matcher_version,",
     "        run_id=RUN_ID,\n        matcher_version=store.matcher_version,"),
    # ── front ──
    ('front: la barra negativa empieza en el cero', JS,
     '    n.style.left = `${x < 0 ? MITAD - w : MITAD}%`;\n    n.style.width = `${w}%`;\n  }, 0);',
     '    n.style.left = `${MITAD}%`;\n    n.style.width = `${w}%`;\n  }, 0);'),
    ('front: la barra mide el valor entero', JS,
     '    const w = acotar(Math.abs(x), 0, 100) / 2;\n    n.style.left',
     '    const w = acotar(Math.abs(x), 0, 100) / 1;\n    n.style.left'),
    ("front: la marca del promedio no se mueve con su valor", JS,
     "n.style.left = `${MITAD + acotar(x, -100, 100) / 2}%`; });",
     "n.style.left = `${MITAD}%`; });"),
    ("front: la tarjeta no trae la ayuda", JS,
     "    x.ayuda || ayudaPropia ? ayudaDe(x.ayuda || ayudaPropia) : null,",
     "    null,"),
    ("front: la cifra va sin signo", JS,
     "  const texto = x.sin_dato ? \"—\" : conSigno(x.puntaje);",
     "  const texto = x.sin_dato ? \"—\" : fmt(Math.abs(x.puntaje));"),
    ("front: la frase no se muestra", JS,
     "    x.frase ? nodo(\"p\", \"frase\", x.frase) : null,",
     "    null,"),
    ('front: la ficha no pinta la tarjeta de Confiabilidad', JS,
     '      f.conf ? tarjetaConSigno("Confiabilidad", DEFINICION_CONFIABILIDAD, f.conf, bid, null, null, cmp, "conf", d.nombre) : null,',
     '      null,'),
    ("front: las hijas del grupo vuelven a la forma de Visibilidad", JS,
     "  const conSignoEscala = dim.escala === \"con_signo\";",
     "  const conSignoEscala = false;"),
    ("front: el promedio del grupo sin signo", JS,
     "  const texto = v === null ? \"—\" : (conSignoEscala ? dim.puntaje.texto : fmt(v));",
     "  const texto = v === null ? \"—\" : fmt(v);"),
    ("front: las hijas del grupo no dibujan la barra con el cero al medio", JS,
     "      barra = nodo(\"div\", \"pista signo-p\");\n      if (p !== 0",
     "      barra = nodo(\"div\", \"pista\");\n      if (p !== 0"),
    ("front: el grupo no trae la ayuda", JS,
     "    conSignoEscala && dim.ayuda ? ayudaDe(dim.ayuda) : null);",
     "    null);"),
    # ── estilos ──
    ("css: el cero de la barra a la izquierda", CSS,
     '.ficha .pista.signo-p::after { content: ""; position: absolute; left: 50%;',
     '.ficha .pista.signo-p::after { content: ""; position: absolute; left: 0;'),
]


def _correr(tests) -> tuple[int, set[str], set[str]]:
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "-rA", *tests],
        cwd=RAIZ, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(RAIZ),
             "PYTHONDONTWRITEBYTECODE": "1", "PANEL_DIMENSION_VIVA": "",
             # Sin credenciales: ningún test sale a BigQuery.
             "GOOGLE_APPLICATION_CREDENTIALS": "/nonexistente"})
    salida = r.stdout + r.stderr
    fallados = set(re.findall(r"^(?:FAILED|ERROR) (\S+)", salida, re.M))
    pasados = set(re.findall(r"^PASSED (\S+)", salida, re.M))
    return r.returncode, fallados, pasados


def main(argv: list[str]) -> int:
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
    codigo, fallados, todos = _correr(TESTS)
    if codigo != 0:
        print("La suite de base no está verde; no se muta sobre rojo:")
        print("\n".join(sorted(fallados)))
        return 2
    if not any("front" in t for t in todos):
        print("!! los tests del front no corrieron (¿falta node?)")
        return 2
    vistos_fallar: set[str] = set()
    vivos, muertos = [], []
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
            vistos_fallar |= fallados
            print(f"muerto  [{i}] {nombre}  ({len(fallados)} tests en rojo)")
        else:
            vivos.append(nombre)
            print(f"VIVO    [{i}] {nombre}")
    if solo is not None:
        return 1 if vivos else 0
    nacidos_verdes = sorted(todos - vistos_fallar)
    print(f"\nmutantes: {len(muertos)} muertos de {len(MUTANTES)}; "
          f"vivos: {len(vivos)}")
    print(f"tests: {len(todos)} en total; vistos fallar "
          f"{len(todos & vistos_fallar)}; nacidos verdes {len(nacidos_verdes)}")
    for t in nacidos_verdes:
        print(f"  nacido verde: {t}")
    return 1 if vivos else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
