"""Mutación de la vista previa por rubro (`/rubro/<id>`, `og_rubro.py`).

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_og_por_rubro.py
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_og_por_rubro.py --solo 3
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_og_por_rubro.py --seco

Aplica cada mutante sobre el archivo real, corre los tests de abajo y restaura
el archivo SIEMPRE. `--solo ID` confirma que un vivo se aplicó. Un mutante
cuyo texto original no aparece EXACTAMENTE una vez aborta la corrida. Lanza
Chrome a través de `test_og_por_rubro_navegador.py` (el arnés lo cierra
siempre). Modifica el árbol: no correr en un checkout compartido.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
P = "segunlaia/api/panel/"
OG, APP, JS = P + "og_rubro.py", P + "app.py", P + "static/app.js"
TESTS = ["tests/api/panel/test_og_por_rubro.py",
         "tests/api/panel/test_og_por_rubro_navegador.py",
         "tests/api/panel/test_app.py"]

MUTANTES = [
    # La frase fija.
    ("frase: nombra una marca", OG,
     '    return (f"¿Qué marcas de {nombre_rubro} recomiendan las IA en Chile? "',
     '    return (f"¿Qué marcas de {nombre_rubro} (LATAM) recomiendan las IA en Chile? "'),
    ("frase: lleva una cifra", OG,
     '            f"Míralo en {nombre_panel}.")', '            f"Míralo en {nombre_panel} (3 marcas).")'),
    ("frase: sin el nombre del panel", OG,
     '            f"Míralo en {nombre_panel}.")', '            f"Míralo en el panel.")'),
    ("frase: sin signos de interrogación", OG,
     '    return (f"¿Qué marcas de {nombre_rubro} recomiendan las IA en Chile? "',
     '    return (f"Qué marcas de {nombre_rubro} recomiendan las IA en Chile. "'),
    ("frase: «dicen» en vez de «recomiendan»", OG,
     "recomiendan las IA en Chile? ", "dicen las IA en Chile? "),
    ("ruta: vuelve a consultar el ranking", APP,
     "                nombre_rubro = vocabulario.nombre_de_categoria(category_id)\n                pagina",
     "                _para_ordenar(category_id)\n"
     "                nombre_rubro = vocabulario.nombre_de_categoria(category_id)\n                pagina"),
    # El filtro de publicados y la frontera del sitio público.
    ("publicados: no se mira la lista", APP,
     "                        or category_id not in orden):\n", "                        ):\n"),
    ("publicados: sin lista se sirve todo", APP,
     "                if (not _es_publica(request) or orden is None\n",
     "                if (not _es_publica(request)\n"),
    ("publicados: también fuera del sitio público", APP,
     "                if (not _es_publica(request) or orden is None\n",
     "                if (orden is None\n"),
    ("404: distinto del de una ruta desconocida", APP,
     "                        or category_id not in orden):\n"
     "                    raise StarletteHTTPException(status_code=404)",
     "                        or category_id not in orden):\n"
     "                    raise ApiError(\"not_found\", f\"No hay rubro {category_id!r}\")"),
    # Escape.
    ("escape: la descripción entra cruda", OG,
     "    d = html.escape(descripcion_og, quote=True)", "    d = descripcion_og"),
    ("escape: sin comillas", OG,
     "    d = html.escape(descripcion_og, quote=True)", "    d = html.escape(descripcion_og, quote=False)"),
    ("url: la del panel de siempre", OG,
     "    return f\"{origen}/rubro/{quote(category_id, safe='')}\"",
     "    return f\"{origen}/panel\""),
    ("twitter: sin título propio", OG,
     "                  + f'\\n<meta name=\"twitter:title\" content=\"{t}\">'\n", ""),
    # El rubro a mitad de frase.
    ("en frase: sin la excepción de holdings", OG, '    "grupos-holdings": "grupos o holdings",\n', ""),
    ("en frase: la inicial no se baja", OG,
     "    return nombre[0].lower() + nombre[1:]", "    return nombre"),
    ("en frase: se baja aunque haya otra mayúscula", OG,
     "    if not nombre or any(c.isupper() for c in nombre[1:]):", "    if not nombre:"),
    ("en frase: la descripción no la usa", APP,
     "                        og_rubro_mod.en_frase(category_id, nombre_rubro),\n",
     "                        nombre_rubro,\n"),
    ("en frase: el título también en minúscula", OG,
     '    return f"{nombre_rubro} · {nombre_panel}"',
     '    return f"{en_frase(\'\', nombre_rubro)} · {nombre_panel}"'),
    # El front.
    ("front: /rubro no abre el rubro", JS,
     "\nrubroDeLaDireccion();\n", "\n"),
    ("front: el fragmento propio se pisa", JS,
     '  const hash = location.hash && location.hash !== "#" ? location.hash : `#/categoria/${m[1]}`;',
     '  const hash = `#/categoria/${m[1]}`;'),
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
