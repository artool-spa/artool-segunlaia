"""Mutación del panel bajo prefijo y en modo interno.

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_panel_interno.py [--seco|--contar] [--solo 1,3]

Aplica cada mutante, corre `test_panel_interno.py` y
`test_panel_interno_navegador.py` (Chrome) y restaura el archivo SIEMPRE.
Modifica el árbol: al terminar, `git status` limpio.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
P = "segunlaia/api/panel/"
JS = P + "static/app.js"
PY = P + "app.py"
CSS = P + "static/rubros.css"
RUBROS_JS = P + "static/rubros.js"
RESP = P + "static/respuestas.js"
UNIDAD = ["tests/api/panel/test_panel_interno.py"]
NAV = ["tests/api/panel/test_panel_interno_navegador.py"]
TODOS = [*UNIDAD, *NAV]

MUTANTES = [
    ("front: el prefijo no se antepone", JS,
     "  return BASE + ruta;\n}", "  return ruta;\n}", NAV),
    ("front: un fetch directo a la raíz", JS,
     'const rc = await pedirCrudo("/auth/config");', 'const rc = await fetch("/auth/config");', TODOS),
    ("front: la figura de las plataformas sin prefijo", RESP,
     "href: aBase(`/static/iconos.svg#${ICONO_DE_PLATAFORMA[id] || \"generico\"}`) }", "href: `/static/iconos.svg#${ICONO_DE_PLATAFORMA[id] || \"generico\"}` }", TODOS),
    ("front: no completa el rubro de la ficha en el cambio de medición", JS,
     "  return { rubro: r.categoria || deLaFicha || null, marca };", "  return { rubro: r.categoria || null, marca };", NAV),
    ("front: no escucha el cambio de medición", JS,
     "    if (d.marca == null) d.marca = p.marca;\n", "", NAV),
    ("front: la cabecera común no se marca montada", JS,
     '    document.documentElement.setAttribute("data-cabecera", "comun");\n', "", NAV),
    ("css: la columna extra desde 1500 px", CSS,
     "@media (min-width: 1440px) {\n  :root[data-modo=\"interno\"] .cg-lista { --cg-cols: 5; }",
     "@media (min-width: 1500px) {\n  :root[data-modo=\"interno\"] .cg-lista { --cg-cols: 5; }", NAV),
    ("css: la grilla compacta alcanza al sitio público", CSS,
     ':root[data-modo="interno"] .cg-lista { grid-template-columns: repeat(var(--cg-cols, 1)', ".cg-lista { grid-template-columns: repeat(var(--cg-cols, 2)", NAV),
    ("rubros: el público también dice cuántas marcas", RUBROS_JS,
     "      if (interno()) {\n        /* Compacta", "      if (true) {\n        /* Compacta", NAV),
    ("servidor: el HTML no lleva el prefijo", PY,
     "        pagina = _DIRECCION_DE_RAIZ.sub(\n", "        pagina = (lambda *_a: pagina)(\n", TODOS),
    ("servidor: el HTML público se marca interno", PY,
     "    if modo_interno:\n        pagina = _a_modo_interno(pagina)\n",
     "    pagina = _a_modo_interno(pagina)\n", UNIDAD),
    ("servidor: la cabecera común se pide bajo el prefijo", PY,
     "    if prefijo_base or modo_interno:\n        # Después del prefijo",
     "    if False:\n        # Después del prefijo", TODOS),
    ("servidor: el modo interno deja entrar a externos con rol", PY,
     "admite_externo=None if modo_interno else tiene_rol_panel,", "admite_externo=tiene_rol_panel,", UNIDAD),
    ("servidor: el modo interno conserva la puerta y la portada", PY,
     "            if getattr(r, \"path\", None) not in RUTAS_FUERA_DEL_MODO_INTERNO]",
     "            if True]", UNIDAD),
    ("universo: la marca en varios rubros se queda con el último", PY,
     "                por_marca.setdefault(f[\"brand_id\"], set()).add(f[\"category_id\"])",
     "                por_marca[f[\"brand_id\"]] = {f[\"category_id\"]}", UNIDAD),
    ("universo: los rubros de una marca sin ordenar", PY,
     "            marcas = {b: sorted(cs) for b, cs in sorted(por_marca.items())}",
     "            marcas = {b: sorted(cs, reverse=True) for b, cs in sorted(por_marca.items())}", UNIDAD),
    ("universo: incluye las marcas ocultas", PY,
     "            filas = [f for f in _visibles(store.ranking())", "            filas = [f for f in (store.ranking())", UNIDAD),
    ("universo: también fuera del modo interno", PY,
     "    if modo_interno:\n        @api.get(\"/universo\")", "    if True:\n        @api.get(\"/universo\")", UNIDAD),
]


def _correr(tests):
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rA", *tests],
        cwd=RAIZ, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(RAIZ), "PYTHONDONTWRITEBYTECODE": "1",
             "PANEL_INTERNO_NAV": "exigir"})
    salida = r.stdout + r.stderr
    return (r.returncode, set(re.findall(r"^(?:FAILED|ERROR) (\S+)", salida, re.M)),
            set(re.findall(r"^PASSED (\S+)", salida, re.M)))


def main(argv):
    solo = {int(x) for x in argv[argv.index("--solo") + 1].split(",")} if "--solo" in argv else None
    for nombre, archivo, original, _m, _t in MUTANTES:
        n = (RAIZ / archivo).read_text(encoding="utf-8").count(original)
        if n != 1:
            print(f"!! {nombre}: el texto a mutar aparece {n} veces")
            return 2
    if "--seco" in argv or "--contar" in argv:
        print(f"{len(MUTANTES)} mutantes, todos con su texto único. No se escribió nada.")
        return 0
    codigo, fallados, todos = _correr(TODOS)
    if codigo != 0:
        print("La suite de base no está verde; no se muta sobre rojo:")
        print("\n".join(sorted(fallados)))
        return 2
    vistos, vivos, muertos = set(), [], []
    for i, (nombre, archivo, original, mutado, tests) in enumerate(MUTANTES, 1):
        if solo is not None and i not in solo:
            continue
        ruta = RAIZ / archivo
        texto = ruta.read_text(encoding="utf-8")
        try:
            ruta.write_text(texto.replace(original, mutado), encoding="utf-8")
            codigo, fallados, _ = _correr(tests)
        finally:
            ruta.write_text(texto, encoding="utf-8")
        if codigo != 0:
            muertos.append(nombre)
            vistos |= fallados
            print(f"muerto  [{i}] {nombre}  ({len(fallados)} en rojo: "
                  f"{', '.join(sorted(f.split('::')[-1] for f in fallados)[:4])})", flush=True)
        else:
            vivos.append(nombre)
            print(f"VIVO    [{i}] {nombre}", flush=True)
    print(f"\nmutantes: {len(muertos)} muertos de {len(muertos) + len(vivos)}; vivos: {len(vivos)}")
    print(f"tests: {len(todos)} en total; vistos fallar {len(todos & vistos)}")
    nunca = sorted(t.split("::", 1)[-1] for t in todos - vistos)
    if nunca:
        print("nunca vistos fallar (guardas, no prueba):\n  " + "\n  ".join(nunca))
    return 1 if vivos else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
