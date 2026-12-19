"""Mutación del comparador y la cartera (C22 §8): `cartera.py`, las rutas de
`app.py`, `store.promedio_de_marcas` y la pantalla (`app.js`, `styles.css`).

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_comparador.py
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_comparador.py --solo 3
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_comparador.py --contar

Aplica cada mutante (un cambio por mutante), corre sus tests y restaura el
archivo SIEMPRE. Los del servidor corren `test_comparador.py`; los de la
pantalla, además, `test_comparador_pintado.py` en Chrome con
`PANEL_PINTURA=exigir` (≈ 2 min por mutante), para que «no pude mirar» no
cuente como muerto. Un mutante cuyo texto original no aparece EXACTAMENTE una
vez aborta la corrida antes de tocar nada; `--contar` (o `--seco`) solo verifica eso y no
escribe ningún archivo. `--solo ID[,ID…]` dice si el archivo cambió. Modifica el
árbol: no correr en un checkout compartido, y al terminar `git status` limpio.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
CARTERA = "segunlaia/api/panel/cartera.py"
APP = "segunlaia/api/panel/app.py"
STORE = "segunlaia/api/panel/store.py"
JS = "segunlaia/api/panel/static/app.js"
CSS = "segunlaia/api/panel/static/styles.css"
RAPIDOS = ["tests/api/panel/test_comparador.py"]
PANTALLA = [*RAPIDOS, "tests/api/panel/test_comparador_pintado.py"]

# (nombre, archivo, original, mutado, tests). Con `original=None`, `mutado` es
# una función texto → texto (para mutar dos compuertas a la vez).
MUTANTES = [
    # ── servidor ──
    ("cartera: entra una marca de otra categoría", CARTERA,
     "if (b == brand_id or b not in validas or len(b) > LARGO_MAXIMO_DE_ID",
     "if (b == brand_id or len(b) > LARGO_MAXIMO_DE_ID", RAPIDOS),
    ("cartera: la propia entra dos veces", CARTERA,
     "if (b == brand_id or b not in validas", "if (b not in validas", RAPIDOS),
    ("cartera: el tope deja pasar una de más", CARTERA,
     "or len(miembros) - 1 >= TOPE_DE_CARTERA):", "or len(miembros) - 1 > TOPE_DE_CARTERA):", RAPIDOS),
    ("cartera: la lista repite marcas", CARTERA,
     "if b and b not in vistas:", "if b:", RAPIDOS),
    ("fuentes: el promedio divide también por las marcas sin citas", CARTERA,
     "for m in con_datos) / len(con_datos)", "for m in con_datos) / len(marcas)", RAPIDOS),
    ("fuentes: el porcentaje sale del total equivocado", CARTERA,
     '100.0 * int(c["citas"]) / int(o["total"])', '100.0 * int(c["citas"]) / (int(o["total"]) + 1)', RAPIDOS),
    ("store estático: el promedio de la cartera es el de la categoría", STORE,
     "        return self._promedio(category_id, tuple(marcas))\n\n    def _promedio(self, category_id: str,\n                  marcas: tuple[str, ...] | None) -> dict:\n        filas = [",
     "        return self._promedio(category_id, None)\n\n    def _promedio(self, category_id: str,\n                  marcas: tuple[str, ...] | None) -> dict:\n        filas = [",
     RAPIDOS),
    ("store BigQuery: la consulta no filtra por la cartera", STORE,
     'filtro = " AND brand_id IN UNNEST(@marcas)" if marcas is not None else ""', 'filtro = ""', RAPIDOS),
    ("store BigQuery: cartera vacía consulta igual", STORE,
     "        if marcas is not None and not marcas:\n            return {\"marcas\": 0, \"puntaje\": None, \"superficies\": []}\n        sql",
     "        sql", RAPIDOS),
    ("ruta: el promedio se pide solo con la propia", APP,
     "clave = tuple(sorted(miembros))", "clave = (brand_id,)", RAPIDOS),
    ("ruta: no devuelve las ignoradas", APP,
     '            "ignoradas": ignoradas,\n            "dimensiones": dimensiones,',
     '            "ignoradas": [],\n            "dimensiones": dimensiones,', RAPIDOS),
    ("ruta de fuentes: cada marca recibe las fuentes de otra", APP,
     "for b, o in zip(miembros, leidas)", "for b, o in zip(miembros, leidas[::-1])", RAPIDOS),
    # ── pantalla ──
    ("ruta: una marca que no existe responde en vez de 404", APP,
     '        if not f:\n            raise ApiError("not_found", f"No hay marca {brand_id!r}"\n                           + (f" en la categoría {categoria!r}" if categoria else ""))',
     '        if not f:\n            f = store.marca("banco-de-chile") or {"category_id": "banca"}', RAPIDOS),
    # Los barridos de texto se prueban a sí mismos: un texto con voseo o con
    # jerga tiene que ponerlos rojos.
    ("texto: voseo en el selector", JS,
     "bajada: `La primera que marques se dibuja", "bajada: `La primera que marcás se dibuja", PANTALLA),
    ("texto: jerga de desarrollo en el selector", JS,
     'titulo: "Elige una o más marcas",', 'titulo: "Elige una o más marcas (brand_id)",', PANTALLA),
    ("tope del front distinto del servidor", JS,
     "const TOPE_DE_CARTERA = 10;", "const TOPE_DE_CARTERA = 9;", RAPIDOS),
    ("dirección: no se escribe vs", JS,
     "      extra.push(`vs=${q(r.vs)}`);\n", "", PANTALLA),
    ("dirección: la cartera se escribe sin vs", JS,
     "    if (r.vs) {\n      extra.push(`vs=${q(r.vs)}`);\n      if (r.cartera && r.cartera.length) extra.push(`cartera=${r.cartera.map(q).join(\",\")}`);\n    }",
     "    if (r.vs) extra.push(`vs=${q(r.vs)}`);\n    if (r.cartera && r.cartera.length) extra.push(`cartera=${r.cartera.map(q).join(\",\")}`);",
     PANTALLA),
    ("dirección: la cartera se lee con repetidas", JS,
     'cartera: [...new Set((consulta.get("cartera") || "").split(",").map((x) => x.trim()).filter(Boolean))] };',
     'cartera: (consulta.get("cartera") || "").split(",").map((x) => x.trim()).filter(Boolean) };', RAPIDOS),
    ("validar: se acepta compararse con sí misma", JS,
     "let vs = pedido.vs && pedido.vs !== E.bid ? pedido.vs : null;", "let vs = pedido.vs || null;", PANTALLA),
    # Las dos compuertas de «misma categoría» son redundantes a propósito: el
    # servidor da 404 a una marca pedida con otra categoría y el front compara
    # además `category_id`. Cada una sola debería sobrevivir; juntas, morir.
    ("validar: la comparada se pide sin la categoría de la ficha (sola; redundante)", JS,
     "pedirUnaVez(`/api/marca/${q_(vs)}?categoria=${q_(cid)}`)", "pedirUnaVez(`/api/marca/${q_(vs)}`)", PANTALLA),
    ("validar: no se compara la categoría de la comparada (sola; redundante)", JS,
     "if (!dv || dv.solo_grupo || dv.category_id !== cid)", "if (!dv || dv.solo_grupo)", PANTALLA),
    ("validar: las dos compuertas de categoría juntas", JS, None, lambda t: t.replace(
        "pedirUnaVez(`/api/marca/${q_(vs)}?categoria=${q_(cid)}`)", "pedirUnaVez(`/api/marca/${q_(vs)}`)").replace(
        "if (!dv || dv.solo_grupo || dv.category_id !== cid)", "if (!dv || dv.solo_grupo)"), PANTALLA),
    ("validar: lo inválido no sale de la dirección", JS,
     '  const h = rutaAHash(ruta);\n  if (h !== location.hash) history.replaceState(null, "", h);\n}',
     "}", PANTALLA),
    ("validar: la cartera conserva las marcas que el servidor ignoró", JS,
     "      extras = extras.filter((b) => dentro.has(b));\n", "", PANTALLA),
    ("cartera: la referencia sigue siendo la de la categoría", JS,
     "  if (!E.cartera) return f;\n  const dims", "  if (true) return f;\n  const dims", PANTALLA),
    ("cartera: el panel muestra la cifra de una marca como promedio", JS,
     "const prom = hayPromedio(dim.promedio) ? dim.promedio.puntaje : null;",
     "const prom = hayPromedio(dim.promedio) ? dim.marcas[0].puntaje : null;", PANTALLA),
    ("reloj: no se pinta el arco de la comparada", JS,
     "    if (s.valor === null || s.valor === undefined) return;\n    const r = s.comparada",
     "    if (s.valor === null || s.valor === undefined || s.comparada) return;\n    const r = s.comparada", PANTALLA),
    ("barras: no se pinta la pista de la comparada", JS,
     "  if (otra) {\n    const sinOtra", "  if (false) {\n    const sinOtra", PANTALLA),
    ("radar: la comparada tapa a la marca", JS,
     '''    { valores: ejes.map((e) => e.valor), clase: "arana-propia", cuadrado: false,
      titulos: ejes.map((e) => (e.noAparecio ? "No apareció en ninguna respuesta de esta plataforma." : null)) },
  ], escala);''',
     '''    { valores: ejes.map((e) => e.valor), clase: "arana-propia", cuadrado: false,
      titulos: ejes.map((e) => (e.noAparecio ? "No apareció en ninguna respuesta de esta plataforma." : null)) },
    comparada ? { valores: comparada.superficies.map((s) => s.puntaje), clase: "arana-comparada", cuadrado: true } : null,
  ], escala);''', PANTALLA),
    ("franja: la comparada no se marca", JS,
     "const vs = comp && comp.vs ? comp.vs.id : null;", "const vs = null;", PANTALLA),
    ("fuentes: falta la barra de la comparada", JS,
     '    cmp.vs ? serieApilada(cmp.vs.nombre, "rol-comparada",', '    false ? serieApilada(cmp.vs.nombre, "rol-comparada",', PANTALLA),
    ("privacidad: se pide la zona cualitativa de la comparada", JS,
     "const datos = await cargarCualitativa(bid, d.category_id);",
     "const datos = await cargarCualitativa(E.vs ? E.vs.id : bid, d.category_id);", PANTALLA),
    ("selector: se ofrece la propia marca", JS,
     "excluir: [], fijas: [E.bid], elegidas: previas,", "excluir: [], fijas: [], elegidas: previas,", PANTALLA),
    ("cambiar: no se publica la dirección", JS,
     "  publicar({ ...ruta, vs: pedido.vs || null, cartera: pedido.vs ? (pedido.cartera || []) : [] });\n  E.nodos",
     "  E.nodos", PANTALLA),
    ("resaltar: pasar el puntero no resalta", JS,
     'sec.addEventListener("pointerover", (ev) => { if (!fija) marcar(deEvento(ev)); });', "", PANTALLA),
    ("colores: un dato vuelve a pintarse en morado", CSS,
     ".ficha .medidor .vs-rot { font-family: var(--mono); font-size: 10.5px; }",
     ".ficha .medidor .vs-rot { font-family: var(--mono); font-size: 10.5px; fill: #7a3fd1 !important; }", PANTALLA),
    ("colores: la comparada va a color pleno", JS,
     "    if (s.comparada) { p.style.strokeOpacity = String(OPACIDAD_COMPARADA);",
     "    if (false) { p.style.strokeOpacity = String(OPACIDAD_COMPARADA);", PANTALLA),
    ("colores: la comparada lleva otro color", JS,
     "    const color = colorDelArco(s.valor, signo);",
     '    const color = s.comparada ? "var(--ink-3)" : colorDelArco(s.valor, signo);', PANTALLA),
    ("colores: en la cartera las demás van a color pleno", JS,
     'rol === "propia" ? colorDelArco(v, conSigno_) : colorAlMedio(colorDelArco(v, conSigno_));',
     'colorDelArco(v, conSigno_);', PANTALLA),
    ("franja: los rótulos de la marca y la comparada se montan", JS,
     "      if (b0 < a1 + 6 && a0 < b1 + 6) {", "      if (false) {", PANTALLA),
    # El defecto de antes: sube siempre la comparada y nadie se aparta, así
    # su rayita cruza el rótulo de la marca. Lo miran los tests de la franja
    # con la comparada casi empatada (`VS_CERCANA`): con la de siempre los
    # rótulos quedan lejos y no hay nada que apartar.
    ("franja: la rayita del rótulo de arriba cruza el de abajo", JS,
     "        const par = pares.find(([abajo, arriba]) => anclaLejos(abajo, arriba)) || pares[0];\n        par[0].ancla = anclaLejos(par[0], par[1]);",
     "        const par = pares[0];", PANTALLA),
    ("franja: el rótulo de abajo no se aparta de la rayita del de arriba", JS,
     "        par[0].ancla = anclaLejos(par[0], par[1]);\n", "",
     [*PANTALLA, "tests/api/panel/test_front_ejecutado.py"]),
    ("reloj: la frase de comparación no nombra la dimensión", JS,
     "  const dim = titulo ? titulo.charAt(0).toLowerCase() + titulo.slice(1) : clave;", "  const dim = clave;", PANTALLA),
    ("fuentes: comparando, la plataforma no se agrupa", JS,
     "      if (!Fv) return [f];", "      return [f];", PANTALLA),
    ("cartera: la vista vuelve a mostrar el índice y lo demás", CSS,
     ".ficha.con-cartera > :nth-child(n+3) { display: none !important; }", "", ["tests/api/panel/test_animaciones_pintadas.py"]),
    ("cartera: la raya del promedio no se ubica", JS,
     "      linea.style.left = `${pct_}%`;", '      linea.style.left = "0%";', PANTALLA),
    ("cartera: sin raya del promedio", JS,
     "    cuerpo.append(linea);\n", "", PANTALLA),
    ("cartera: el nombre de la comparada sin el color de su barra", JS,
     '    if ((rol === "propia" || rol === "comparada") && x.v !== null', '    if ((rol === "propia") && x.v !== null', PANTALLA),
    ("barras: el redondeo no sigue al signo", JS,
     '    n.style.borderRadius = x < 0 ? "4px 0 0 4px" : "0 4px 4px 0";', '    n.style.borderRadius = "0 4px 4px 0";',
     # Los datos de los arneses de navegador no traen negativos: lo mira el DOM falso.
     [*PANTALLA, "tests/api/panel/test_front_ejecutado.py"]),
    ("barras: la comparada vuelve a ser delgada", CSS,
     ".ficha .pista.comparada { height: 8px; }", ".ficha .pista.comparada { height: 4px; }", PANTALLA),
    ("barras: sin quién es quién", JS,
     "  if (otra && nombreMarca) {\n    const entrada", "  if (false) {\n    const entrada", PANTALLA),
    ("barras: el globo no dice la comparada", JS,
     "      if (otra) filas.push(linea(muestra(deOtra[s.id], true)", "      if (false) filas.push(linea(muestra(deOtra[s.id], true)", PANTALLA),
    ("radar: con vs el promedio se dibuja", JS,
     "const detras = completa && !otra ?", "const detras = completa ?", PANTALLA),
    ("radar: vuelve el <title> que tapa el globo", JS,
     "  svg.append(rejaDeArana(ejes.length, escala));",
     '  svg.append(svgEl("title", null, null, "Puntaje por plataforma"));\n  svg.append(rejaDeArana(ejes.length, escala));', PANTALLA),
    ("radar: el globo no dice la comparada", JS,
     "      if (comparada) filas.push(fila(", "      if (false) filas.push(fila(", PANTALLA),
    ("reloj: con vs el promedio de la categoría se dibuja", JS,
     "const conProm = hayProm && (!otra || rotuloDe(prom) === ROTULO_CARTERA);", "const conProm = hayProm;", PANTALLA),
    ("reloj: con cartera el promedio no se dibuja", JS,
     "const conProm = hayProm && (!otra || rotuloDe(prom) === ROTULO_CARTERA);", "const conProm = hayProm && !otra;", PANTALLA),
    ("reloj: la comparada va por dentro", JS,
     "const RADIO_COMPARADA = MED.r + MED.grosor / 2 + 2 + MED.grosorc / 2;",
     "const RADIO_COMPARADA = MED.r - MED.grosor / 2 - 2 - MED.grosorc / 2;", PANTALLA),
    ("reloj: sin rótulo de la comparada", JS,
     "    rotVs.append(...lineasVs);\n    svg.append(rotVs);", "    rotVs.append(...lineasVs);", PANTALLA),
    ("reloj: sin el nombre de la marca sobre su cifra", JS,
     "const nomPropia = otra && nombrePropia ?", "const nomPropia = false ?", PANTALLA),
    ("css: el móvil de la cartera no apila", CSS,
     "  .ficha .c-fila > .pista, .ficha .c-fila > .apilada, .ficha .c-fila > .sin { grid-row: 2; grid-column: 1 / -1; }\n",
     "", PANTALLA),
    # La leyenda de series solo existe comparando: la mira este arnés, no el de la ficha.
    ("reloj: la leyenda no dice la cifra", JS,
     'nodo("b", null, cifraDe(v, signo))),', 'nodo("b", null, "")),', PANTALLA),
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
    for nombre, archivo, original, mutado, _t in MUTANTES:
        t = (RAIZ / archivo).read_text(encoding="utf-8")
        n = t.count(original) if original is not None else (1 if mutado(t) != t else 0)
        if n != 1:
            print(f"!! {nombre}: el texto a mutar aparece {n} veces")
            return 2
    if "--contar" in argv or "--seco" in argv:
        print(f"{len(MUTANTES)} mutantes, todos con su texto único. No se escribió nada.")
        return 0
    codigo, fallados, todos = _correr(PANTALLA)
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
            nuevo = mutado(texto) if original is None else texto.replace(original, mutado)
            ruta.write_text(nuevo, encoding="utf-8")
            if solo is not None:
                print(f"[{i}] aplicado: el archivo {'cambió' if nuevo != texto else 'NO cambió'}")
            codigo, fallados, _ = _correr(tests)
        finally:
            ruta.write_text(texto, encoding="utf-8")
        if codigo != 0:
            muertos.append(nombre)
            vistos |= fallados
            print(f"muerto  [{i}] {nombre}  ({len(fallados)} en rojo: {', '.join(sorted(f.split('::')[-1] for f in fallados)[:4])})", flush=True)
        else:
            vivos.append(nombre)
            print(f"VIVO    [{i}] {nombre}", flush=True)
    if solo is not None:
        return 1 if vivos else 0
    print(f"\nmutantes: {len(muertos)} muertos de {len(MUTANTES)}; vivos: {len(vivos)}")
    print(f"tests: {len(todos)} en total; vistos fallar {len(todos & vistos)}")
    nunca = sorted(t.split("::", 1)[-1] for t in todos - vistos)
    if nunca:
        print("nunca vistos fallar (guardas, no prueba):\n  " + "\n  ".join(nunca))
    return 1 if vivos else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
