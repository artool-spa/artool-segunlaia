"""Mutación del movimiento de los gráficos de la ficha (`app.js`, `styles.css`).

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_animaciones.py
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_animaciones.py --solo 3
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_animaciones.py --contar

Aplica cada mutante (un cambio por mutante), corre sus tests en Chrome con
`PANEL_PINTURA=exigir` (para que «no pude mirar» no cuente como muerto) y
restaura el archivo SIEMPRE. Un mutante cuyo texto original no aparece
EXACTAMENTE una vez aborta la corrida antes de tocar nada; `--contar` (o `--seco`) solo
verifica eso y no escribe ningún archivo. `--solo ID[,ID…]` dice si el archivo
cambió. Modifica el árbol: no correr en un checkout compartido, y al terminar
`git status` limpio.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
JS = "segunlaia/api/panel/static/app.js"
CSS = "segunlaia/api/panel/static/styles.css"
MOV = ["tests/api/panel/test_animaciones_pintadas.py"]
CON_FICHA = [*MOV, "tests/api/panel/test_ficha_pintada.py", "tests/api/panel/test_comparador_pintado.py"]

# (nombre, archivo, original, mutado, tests). Fuera de la lista, por
# equivalentes: que un nodo que ya salió de la pantalla se siga pintando
# hasta terminar no se ve, y la cifra del reloj termina en su texto con `fin`
# o sin él salvo en la ficha de un grupo, donde el texto lo escribe el servidor.
MUTANTES = [
    # ── el motor ──
    ("con prefers-reduced-motion igual se mueve", JS,
     "if (!raiz || !raiz.querySelectorAll || SIN_MOVIMIENTO() || !hayCuadros()) return;",
     "if (!raiz || !raiz.querySelectorAll || !hayCuadros()) return;", MOV),
    ("al terminar no se pinta el valor final", JS,
     "if (t >= 1) { MOVIENDO.delete(n); terminarMovimiento(n); return; }",
     "if (t >= 1) { MOVIENDO.delete(n); return; }", MOV),
    ("salta al final sin pasos intermedios", JS,
     "const v = mezclar(x.desde, n._mov.valor, curvaSuave(t));",
     "const v = mezclar(x.desde, n._mov.valor, 1);", MOV),
    ("medir lee el destino y no lo que se ve", JS,
     "n._mov.actual !== undefined ? n._mov.actual : n._mov.valor", "n._mov.valor", MOV),
    ('la bandera de movimiento no se quita', JS,
     '  if (!MOVIENDO.size && !FIN_DEL_CAMBIO_DE_TEMA && !SECCIONES_EN_MOVIMIENTO) marcarMovimiento(false);\n',
     '', MOV),
    # ── de dónde parte cada serie ──
    ("el índice no parte de lo que se veía", JS,
     "moverDesde(nodos.indice, previoMov);", "moverDesde(nodos.indice, null);", MOV),
    # Al cambiar la comparación las fuentes no se repintan: parten de lo que
    # se veía en `sec.comparar` (la primera pintura parte de nada).
    ("las fuentes no parten de lo que se veía", JS,
     "    moverDesde(sec, antes);\n", "    moverDesde(sec, null);\n", MOV),
    ("las fuentes de la cartera no parten de lo que se veía", JS,
     "    moverDesde(caja, previo);\n", "    moverDesde(caja, null);\n", MOV),
    ("el arco del reloj no entra desde cero", JS,
     '      if (brillo) brillo.poner(t, r);\n    }, 0);',
     '      if (brillo) brillo.poner(t, r);\n    });', MOV),
    ("la cifra del reloj no cuenta", JS,
     "(n, x) => { n.textContent = cifraDe(x, signo); }, 0,", "(n, x) => { n.textContent = cifraDe(x, signo); }, undefined,", MOV),
    ("la franja no entra desde cero", JS,
     "return enMovimiento(n, k, v, pintar, 0); };", "return enMovimiento(n, k, v, pintar); };", MOV),
    ("el radar no entra desde el centro", JS,
     "  }, fracciones.map(() => 0));", "  });", MOV),
    ("las barras por plataforma no crecen", JS,
     '    n.style.borderRadius = x < 0 ? "4px 0 0 4px" : "0 4px 4px 0";\n  }, 0);\n  i.style.background',
     '    n.style.borderRadius = x < 0 ? "4px 0 0 4px" : "0 4px 4px 0";\n  });\n  i.style.background', MOV),
    ("las barras apiladas no se descubren", JS,
     ': ""; }, 100);', ': ""; });', MOV),
    ("los sitios más citados no crecen", JS,
     "(n, x) => { n.style.width = `${x}%`; }, 0);", "(n, x) => { n.style.width = `${x}%`; });", MOV),
    ("el filtro de fuentes se mueve en la duración común", JS,
     "    DURACION_FORZADA = DURACION_DEL_FILTRO;", "    DURACION_FORZADA = 0;", MOV),
    ("la comparada se mueve en la duración común", JS,
     "dur: DURACION_FORZADA || (esSerieComparada(n.dataset.mueve) ? DURACION_DE_LA_COMPARADA : DURACION_DEL_MOVIMIENTO)",
     "dur: DURACION_FORZADA || DURACION_DEL_MOVIMIENTO", MOV),
    ("todo se mueve en la duración de la comparada", JS,
     "const t = (ts - x.t0) / (x.dur || DURACION_DEL_MOVIMIENTO);",
     "const t = (ts - x.t0) / DURACION_DE_LA_COMPARADA;", MOV),
    ("la raya del promedio no se mueve con su valor", JS,
     "      const a = angulo(fraccion(x, signo));\n      const [x0, y0]",
     "      const a = angulo(fraccion(prom.puntaje, signo));\n      const [x0, y0]", MOV),
    # ── el estado final exacto ──
    ("el recorte de la barra no se limpia al terminar", JS,
     'n.style.clipPath = x > 0 ? `inset(0 ${x}% 0 0)` : "";', "n.style.clipPath = `inset(0 ${x}% 0 0)`;", MOV),
    # La proporción en pantalla sería la misma; lo que cambia es el peso que
    # declara el tramo, y ese lo fija `test_origenes.py` (las citas).
    ("un tramo termina con su porcentaje y no con sus citas", JS,
     "  (n, x) => { n.style.flex = `${x} 0 0`; }, undefined, (n) => { n.style.flex = `${parte} 0 0`; });",
     "  (n, x) => { n.style.flex = `${x} 0 0`; });", [*MOV, "tests/api/panel/test_origenes.py"]),
    ("el radar se mueve en valores y no en fracciones de su escala", JS,
     "const fracciones = valores.map((v) => (v === null || v === undefined ? 0 : v) / escala);",
     "const fracciones = valores.map((v) => (v === null || v === undefined ? 0 : v) / 100);",
     [*MOV, "tests/api/panel/test_arana_pintada.py"]),
    # ── mientras se compara, solo lo que compara; fuentes estables; chips ──
    ("un chip muestra el monograma y el nombre", JS,
     "  if (!logo || !logo.archivo) return soloNombre();",
     '  if (!logo || !logo.archivo) return nodo("span", null, logoDeFicha(logo, nombre, "sm"), soloNombre());', MOV),
    ("al comparar no se oculta nada", JS,
     '  raiz.querySelectorAll("[data-solo-marca]").forEach((n) => mostrarSeccion(n, !comparando, animar));',
     "", MOV),
    ("la zona cualitativa llega a la vista aunque se compare", JS,
     "    if (E.vs || E.cartera) x.hidden = true;\n", "", MOV),
    ("las fuentes llegan con todo a la vista aunque se compare", JS,
     "    if (pedido.vs || pedido.cartera) pintada.soloMarca.forEach((n) => { n.hidden = true; });\n", "", MOV),
    ("cambiar la comparación vuelve a pedir y pintar las fuentes", JS,
     "  if (E.fuentes) E.fuentes.comparar(extras);", "  if (false) E.fuentes.comparar(extras);", MOV),
    ("lo oculto no vuelve al quitar la comparación", JS,
     "    n.hidden = false;\n    if (!conMov()) return;", "    if (!conMov()) return;", MOV),
    # ── el tema ──
    ("cambiar de tema no cruza los colores", JS,
     '  document.addEventListener("tema-panel", cruzarTema);\n', "", MOV),
    ("el cruce de tema ignora prefers-reduced-motion", JS,
     "if (!h || !h.classList || SIN_MOVIMIENTO()) return;", "if (!h || !h.classList) return;", MOV),
    ("el cruce de tema no transiciona nada", CSS,
     "transition: background-color .3s ease, border-color .3s ease, color .3s ease, fill .3s ease, stroke .3s ease !important;",
     "transition: none !important;", MOV),
]


def _correr(tests):
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rA", *tests],
        cwd=RAIZ, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(RAIZ), "PYTHONDONTWRITEBYTECODE": "1", "PANEL_PINTURA": "exigir"})
    salida = r.stdout + r.stderr
    return (r.returncode, set(re.findall(r"^(?:FAILED|ERROR) (\S+)", salida, re.M)),
            set(re.findall(r"^PASSED (\S+)", salida, re.M)))


def main(argv):
    solo = {int(x) for x in argv[argv.index("--solo") + 1].split(",")} if "--solo" in argv else None
    if solo is not None and not all(1 <= i <= len(MUTANTES) for i in solo):
        print(f"ID fuera de rango (1…{len(MUTANTES)})")
        return 2
    for nombre, archivo, original, _m, _t in MUTANTES:
        n = (RAIZ / archivo).read_text(encoding="utf-8").count(original)
        if n != 1:
            print(f"!! {nombre}: el texto a mutar aparece {n} veces")
            return 2
    if "--contar" in argv or "--seco" in argv:
        print(f"{len(MUTANTES)} mutantes, todos con su texto único. No se escribió nada.")
        return 0
    codigo, fallados, todos = _correr(CON_FICHA)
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
            nuevo = texto.replace(original, mutado)
            ruta.write_text(nuevo, encoding="utf-8")
            if solo is not None:
                print(f"[{i}] aplicado: el archivo {'cambió' if nuevo != texto else 'NO cambió'}")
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
    if solo is not None:
        return 1 if vivos else 0
    print(f"\nmutantes: {len(muertos)} muertos de {len(MUTANTES)}; vivos: {len(vivos)}")
    mios = {t for t in todos if "test_animaciones_pintadas" in t}
    print(f"tests del movimiento: {len(mios)}; vistos fallar {len(mios & vistos)}")
    nunca = sorted(t.split("::", 1)[-1] for t in mios - vistos)
    if nunca:
        print("nunca vistos fallar (guardas, no prueba):\n  " + "\n  ".join(nunca))
    return 1 if vivos else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
