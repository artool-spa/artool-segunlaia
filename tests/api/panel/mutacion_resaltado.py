"""Mutación del color de la mención en «Las respuestas de la IA».

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_resaltado.py
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_resaltado.py --seco
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_resaltado.py --solo 7

Aplica cada mutante, corre `test_clase_de_mencion.py` y `test_resaltado_pintado.py`
(este con Chrome y `PANEL_PINTURA=exigir`: «no pude mirar» no cuenta como muerto) y
restaura el archivo SIEMPRE. Imprime los tests que cayeron con cada mutante. Un
mutante cuyo texto original no aparece EXACTAMENTE una vez aborta la corrida, así
que ninguno puede «sobrevivir» por no haberse aplicado. Modifica el árbol: correr
solo en un worktree propio y con todo commiteado.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
CM = "segunlaia/api/panel/clase_de_mencion.py"
ST = "segunlaia/api/panel/store.py"
APP = "segunlaia/api/panel/app.py"
MD = "segunlaia/api/panel/markdown.py"
AIM = "segunlaia/api/panel/vista_ai_mode.py"
JS = "segunlaia/api/panel/static/respuestas.js"
CSS = "segunlaia/api/panel/static/styles.css"
TESTS = ["tests/api/panel/test_clase_de_mencion.py",
         "tests/api/panel/test_resaltado_pintado.py"]

# (nombre, archivo, original, mutado) — `original` con texto único.
MUTANTES = [
    # La traducción valor → clase
    ("clase: en 1.3 positivo se pinta negativa", CM,
     '"1.3": {"positivo": "positiva",', '"1.3": {"positivo": "negativa",'),
    ("clase: en 1.2 recomendada se pinta mixta", CM,
     '"1.2": {"recomendada": "positiva",', '"1.2": {"recomendada": "mixta",'),
    ("clase: en 1.4 evitar se pinta neutra", CM,
     '"1.4": {"considerar": "positiva", "evitar": "negativa",',
     '"1.4": {"considerar": "positiva", "evitar": "neutra",'),
    ("clase: pendiente o sin fila afirma neutra", CM,
     'return CLASE_DE_VALOR[reactivo_id].get(valor or "", SIN_CLASE)',
     'return CLASE_DE_VALOR[reactivo_id].get(valor or "", "neutra")'),
    ("clase: toda pregunta tiene polaridad", CM,
     "return reactivo_id in FUENTE", "return True"),
    ("clase: 1.3 lee la columna del juez y no la efectiva", CM,
     '"1.3": ("polaridad", "polaridad"),', '"1.3": ("polaridad", "polaridad_juez"),'),
    ("rótulo: la positiva no dice su clase", CM,
     '"positiva": "Mención positiva",', '"positiva": "Mención de la marca",'),
    # La leyenda
    ("leyenda: también en las demás preguntas", CM,
     "    if not tiene_polaridad(reactivo_id):\n        return None\n    ids",
     "    ids"),
    # Sin clase no se resalta
    ("sin clase: se considera que resalta", CM,
     "return c != SIN_CLASE", "return True"),
    ("sin clase: el render la resalta igual", APP,
     'if clase is None or clase_de_mencion.resalta(clase) else [])',
     'if True else [])'),
    ("sin clase: AI Mode la resalta igual", APP,
     "        if (clase is None or clase_de_mencion.resalta(clase))\n        and m.get(\"pos_char\")",
     "        if m.get(\"pos_char\")"),
    ("sin clase: la leyenda trae una quinta etiqueta", CM,
     "    ids = list(CLASES)\n", "    ids = [*CLASES, \"neutra\"]\n"),
    # La consulta
    ("consulta: no saca las menciones eliminadas", ST,
     "AND reactivo_id = @reactivo_id AND platform = @plataforma\n          AND NOT mencion_eliminada",
     "AND reactivo_id = @reactivo_id AND platform = @plataforma"),
    ("consulta: no filtra la plataforma", ST,
     "AND reactivo_id = @reactivo_id AND platform = @plataforma\n",
     "AND reactivo_id = @reactivo_id\n"),
    ("consulta: no filtra la marca", ST,
     "WHERE run_id = @run_id AND brand_id = @brand_id\n          AND reactivo_id = @reactivo_id",
     "WHERE run_id = @run_id\n          AND reactivo_id = @reactivo_id"),
    ("consulta: 1.3 lee la vista de recomendación", ST,
     '"polaridad": TABLA_CONSENSO_POLARIDAD,', '"polaridad": TABLA_CONSENSO_RECOMENDACION,'),
    ("store estático: no saca las eliminadas", ST,
     '            and not f.get("mencion_eliminada")}', "            }"),
    ("store estático: no filtra la marca", ST,
     'if f["brand_id"] == brand_id and f["plataforma"] == plataforma',
     'if f["plataforma"] == plataforma'),
    # El endpoint
    ("endpoint: consulta también en preguntas sin polaridad", APP,
     "if clase_de_mencion.tiene_polaridad(pregunta) and crudas", "if crudas"),
    ("endpoint: consulta aunque no haya respuestas", APP,
     "if clase_de_mencion.tiene_polaridad(pregunta) and crudas",
     "if clase_de_mencion.tiene_polaridad(pregunta)"),
    ("endpoint: busca la clase por corrida y no por respuesta", APP,
     'valores.get(r.get("response_id"))', 'valores.get(r.get("run_index"))'),
    ("endpoint: la clase no llega al render", APP,
     'tarjetas.corte(plataforma, r.get("answer_text")), clase)',
     'tarjetas.corte(plataforma, r.get("answer_text")))'),
    ("endpoint: la clase no llega a AI Mode", APP,
     "r, fotos.mostrable if fotos is not None else None, clase)",
     "r, fotos.mostrable if fotos is not None else None)"),
    ("endpoint: el resaltado no lleva su rótulo", APP,
     'return {"tono": clase, "rotulo": clase_de_mencion.ROTULO[clase]}',
     'return {"tono": clase}'),
    ("endpoint: clase aunque la marca no aparezca", APP,
     "if d[\"aparece\"] and clase_de_mencion.resalta(clase)",
     "if clase_de_mencion.resalta(clase)"),
    # El dibujo del <mark>
    ("mark: sin la clase", MD,
     'clase = f"mencion mencion-{r.tono}" if r.tono else "mencion"', 'clase = "mencion"'),
    ("mark: sin title", MD,
     "titulo = f' title=\"{_esc(r.rotulo)}\"' if r.rotulo else \"\"", 'titulo = ""'),
    ("mark: AI Mode dibuja el de siempre", AIM,
     "partes.append(abrir_mencion(self.resaltados[mark[k]]))",
     "partes.append('<mark class=\"mencion\">')"),
    # La pantalla
    ("pantalla: sin leyenda", JS,
    "zona.prepend(nodo(\"div\", \"rsp-nav\", cuenta, nodo(\"span\", \"rsp-flechas\", ant, sig)));\n  if (leyenda) zona.prepend(leyenda);",
     "zona.prepend(nodo(\"div\", \"rsp-nav\", cuenta, nodo(\"span\", \"rsp-flechas\", ant, sig)));"),
    ("pantalla: la leyenda va después de «Respuesta i de n»", JS,
     "zona.prepend(nodo(\"div\", \"rsp-nav\", cuenta, nodo(\"span\", \"rsp-flechas\", ant, sig)));\n  if (leyenda) zona.prepend(leyenda);",
     "if (leyenda) zona.prepend(leyenda);\n  zona.prepend(nodo(\"div\", \"rsp-nav\", cuenta, nodo(\"span\", \"rsp-flechas\", ant, sig)));"),
    ("pantalla: la leyenda vuelve a cada tarjeta", JS,
     "    pregunta,\n    r.aparece === false",
     "    pregunta,\n    leyendaDeColores(d.pregunta && d.pregunta.leyenda),\n    r.aparece === false"),
    ("pantalla: las definiciones se ven", JS,
     "return nodo(\"li\", \"rsp-ley-item\", b);",
     "return nodo(\"li\", \"rsp-ley-item\", b, nodo(\"span\", \"rsp-ley-desc\", texto));"),
    ("pantalla: la muestra de la leyenda sin su color", JS,
     "`rsp-ley-muestra mencion-${i.id}`", '"rsp-ley-muestra"'),
    # El ícono y el globo
    ("globo: la etiqueta sin ícono", JS,
     'nodo("span", null, i.nombre), ICONO_INFO());', 'nodo("span", null, i.nombre));'),
    ("globo: el ícono a la izquierda", JS,
     'nodo("span", null, i.nombre), ICONO_INFO());', 'ICONO_INFO(), nodo("span", null, i.nombre));'),
    ("globo: el ícono con un color fijo", JS,
     'cx: 8, cy: 8, r: 6.6, fill: "none", stroke: "currentColor",', 'cx: 8, cy: 8, r: 6.6, fill: "none", stroke: "#777",'),
    ("globo: vuelve el title", JS,
     '      b.setAttribute("aria-expanded", "false");\n', '      b.setAttribute("aria-expanded", "false");\n      b.title = i.descripcion || "";\n'),
    ("globo: sin role tooltip", JS,
     'tip.setAttribute("role", "tooltip");', "void 0;"),
    ("globo: la etiqueta no dice qué la describe", JS,
     'boton.setAttribute("aria-describedby", tip.id);', "void 0;"),
    ("globo: abrir otro no cierra el anterior", JS,
     "  cerrarLeyenda();\n  tip.textContent = texto;", "  tip.textContent = texto;"),
    ("globo: Escape no cierra", JS,
     'if (e.key === "Escape" && LEY_ABIERTA)', 'if (e.key === "Esc" && LEY_ABIERTA)'),
    ("globo: un toque fuera no cierra", JS,
     "!LEY_ABIERTA.tip.contains(e.target)) cerrarLeyenda();", "!LEY_ABIERTA.tip.contains(e.target)) void 0;"),
    ("globo: un segundo toque no cierra", JS,
     "if (mia && !LEY_ABIERTA.porMouse) cerrarLeyenda();", "if (false) cerrarLeyenda();"),
    ("globo: se sale de la ventana a la derecha", JS,
     "const izq = acotar(b.left, margen, Math.max(margen, window.innerWidth - ancho - margen));",
     "const izq = b.left;"),
    ("color: positiva con el rojo", CSS,
     "background: color-mix(in srgb, var(--div-pos) 35%, var(--rsp-tarjeta));",
     "background: color-mix(in srgb, var(--div-neg) 35%, var(--rsp-tarjeta));"),
    ("color: el general es el amarillo de mixta", CSS,
     "background: var(--mencion-fluor); color: #16191d;",
     "background: var(--marca-mencion); color: #16191d;"),
    ("color: el general sin texto oscuro (AA en oscuro)", CSS,
     "background: var(--mencion-fluor); color: #16191d;",
     "background: var(--mencion-fluor);"),
    ("color: mixta deja de ser el amarillo de siempre", CSS,
     "background: var(--marca-mencion); box-shadow: 0 0 0 1px var(--resalte-borde, #e8d268);",
     "background: #ffe08a; box-shadow: 0 0 0 1px var(--resalte-borde, #e8d268);"),
    ("color: neutra con el gris pleno (AA en oscuro)", CSS,
     "background: color-mix(in srgb, var(--div-0) 55%, var(--rsp-tarjeta));",
     "background: var(--div-0);"),
    ("ancho: etiquetas tan anchas que las cuatro no caben en una fila a 360 px", CSS,
     "border-radius: 3px; padding: 1px 4px 1px 5px;",
     "border-radius: 3px; padding: 1px 16px 1px 16px;"),
    ("ancho: las etiquetas no pasan abajo y desbordan con letra grande", CSS,
     "display: flex; flex-wrap: wrap; gap: 4px 6px; min-width: 0; }",
     "display: flex; flex-wrap: nowrap; gap: 4px 6px; min-width: 0; }"),
    ("ancho: las etiquetas se parten en dos filas aunque quepan", CSS,
     "display: flex; flex-wrap: wrap; gap: 4px 6px; min-width: 0; }",
     "display: flex; flex-wrap: wrap; gap: 4px 6px; min-width: 0; max-width: 260px; }"),
    ("ancho: el rótulo nunca va en la fila de las etiquetas", CSS,
     ".rsp-ley-tit { font-weight: 500; }", ".rsp-ley-tit { font-weight: 500; flex-basis: 100%; }"),
]


def _correr(tests):
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rA", *tests],
        cwd=RAIZ, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(RAIZ), "PYTHONDONTWRITEBYTECODE": "1",
             "PANEL_PINTURA": "exigir"})
    salida = r.stdout + r.stderr
    caidos = set(re.findall(r"^(?:FAILED|ERROR) (\S+)", salida, re.M))
    return r.returncode, {c.split("::")[-1] for c in caidos}


def main(argv):
    solo = int(argv[argv.index("--solo") + 1]) if "--solo" in argv else None
    for nombre, archivo, original, mutado in MUTANTES:
        texto = (RAIZ / archivo).read_text(encoding="utf-8")
        n = texto.count(original)
        if n != 1 or texto.replace(original, mutado) == texto:
            print(f"!! {nombre}: el texto a mutar aparece {n} veces (o no cambia nada)")
            return 2
    if "--seco" in argv:
        print(f"{len(MUTANTES)} mutantes, todos con su texto único.")
        return 0
    codigo, caidos = _correr(TESTS)
    if codigo != 0:
        print("La suite de base no está verde; no se muta sobre rojo:", *sorted(caidos), sep="\n")
        return 2
    vivos, muertos = [], []
    for i, (nombre, archivo, original, mutado) in enumerate(MUTANTES, 1):
        if solo is not None and i != solo:
            continue
        ruta = RAIZ / archivo
        texto = ruta.read_text(encoding="utf-8")
        try:
            ruta.write_text(texto.replace(original, mutado), encoding="utf-8")
            codigo, caidos = _correr(TESTS)
        finally:
            ruta.write_text(texto, encoding="utf-8")
        if codigo != 0:
            muertos.append(nombre)
            print(f"muerto  [{i}] {nombre}\n          {', '.join(sorted(caidos))[:400]}", flush=True)
        else:
            vivos.append(nombre)
            print(f"VIVO    [{i}] {nombre}", flush=True)
    print(f"\n{len(muertos)} muertos de {len(muertos) + len(vivos)}; vivos: {len(vivos)}")
    return 1 if vivos else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
