"""Mutación de la página de las respuestas de una marca (`static/respuestas.js`)
y de su enrutado y su entrada en `app.js`.

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_respuestas.py
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_respuestas.py --seco
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_respuestas.py --rango 1-8

Aplica cada mutante, corre `test_respuestas_pintadas.py` y `test_rutas_del_panel.py`
con Chrome (`PANEL_PINTURA=exigir`, `PANEL_RUTAS=exigir`: «no pude mirar» no cuenta como
muerto) y restaura el archivo SIEMPRE. Imprime los tests que cayeron con cada mutante para
leer POR QUÉ murió, no solo contar. Un mutante cuyo texto original no aparece EXACTAMENTE
una vez aborta la corrida. Modifica el árbol: correr solo en un worktree propio y con todo
commiteado.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
JS = "segunlaia/api/panel/static/respuestas.js"
APP = "segunlaia/api/panel/static/app.js"
HTML = "segunlaia/api/panel/static/index.html"
TESTS = ["tests/api/panel/test_respuestas_pintadas.py", "tests/api/panel/test_rutas_del_panel.py"]

# (nombre, archivo, original, mutado) — `original` con texto único.
MUTANTES = [
    # Selección
    ("selección: la pregunta por defecto no es la primera", JS,
     "const p = pedida.pregunta ? preguntaDe(cat, pedida.pregunta) : pregs[0];",
     "const p = pedida.pregunta ? preguntaDe(cat, pedida.pregunta) : pregs[1];"),
    ("selección: la plataforma por defecto no es la primera con respuestas", JS,
     "const plataforma = pedida.plataforma || plats.find((x) => hayEn(p, x)) || plats[0];",
     "const plataforma = pedida.plataforma || plats[1];"),
    ("selección: una plataforma desconocida se acepta", JS,
     "if (pedida.plataforma && !plats.includes(pedida.plataforma)) return null;", "void 0;"),
    ("selección: el perfil sobrante no se descarta", JS,
     "let perfil = null;", "let perfil = pedida.perfil || null;"),
    ("selección: el perfil por defecto no es el primero", JS,
     "perfil = pedida.perfil || perfiles[0];", "perfil = pedida.perfil || perfiles[1];"),
    ("selección: al cambiar de pregunta queda una plataforma que no la midió", JS,
     "hayEn(p, sel.plataforma) ? sel.plataforma : (plats.find((x) => hayEn(p, x)) || sel.plataforma)",
     "sel.plataforma"),
    ("selección: el selector de perfil no se muestra nunca", JS,
     "per.hidden = !(p.perfiles && p.perfiles.length);", "per.hidden = true;"),
    # Deshabilitado
    ("deshabilitado: la plataforma sin medición queda activa", JS,
     "b.disabled = sin;", "b.disabled = false;"),
    ("deshabilitado: la nota no se muestra", JS,
     'b.classList.toggle("sin", sin);', "void 0;"),
    # Corridas
    ("corridas: no se ordenan por corrida", JS,
     ".sort((a, b) => (a.corrida || 0) - (b.corrida || 0));", ".sort(() => 0);"),
    ("corridas: una sola lleva rótulo y flechas", JS,
     "if (rs.length < 2) {", "if (rs.length < 1) {"),
    ("corridas: el rótulo cuenta desde cero", JS,
     "cuenta.textContent = `Respuesta ${actual + 1} de ${total}`;",
     "cuenta.textContent = `Respuesta ${actual} de ${total}`;"),
    ("corridas: la flecha › sigue activa en la última", JS,
     "sig.disabled = actual === rs.length - 1;", "sig.disabled = false;"),
    ("corridas: se puede pasar del final", JS,
     "actual = acotar(i, 0, rs.length - 1);", "actual = i;"),
    ("corridas: ← avanza en vez de retroceder", JS,
     'RSP.ir(e.key === "ArrowLeft" ? -1 : 1);', "RSP.ir(1);"),
    ("corridas: deslizar no mueve el rótulo", JS,
     "if (pista.clientWidth) marcar(Math.round(pista.scrollLeft / pista.clientWidth));", "void 0;"),
    # Dirección
    ("dirección: la selección no se escribe en la barra", JS,
     'if (h !== location.hash) history.replaceState(null, "", h);', "void h;"),
    ("dirección: el perfil no viaja", APP,
     '[["plataforma", r.plataforma], ["pregunta", r.pregunta], ["perfil", r.perfil]]',
     '[["plataforma", r.plataforma], ["pregunta", r.pregunta]]'),
    ("dirección: la pregunta pegada no se lee", APP,
     'pregunta: consulta.get("pregunta") || null,', "pregunta: null,"),
    ("dirección: la ruta nueva no se reconoce", APP,
     'if (partes.length === 3 && partes[0] === "marca" && partes[2] === "respuestas") {',
     'if (false) {'),
    ("dirección: el enlace roto no nombra la dirección nueva", APP,
     '"#/marca/…/respuestas y #/marca/…/superficie/…."', '"y #/marca/…/superficie/…."'),
    # Estados y tarjeta
    ("estados: un not_found de la pregunta no es enlace roto", JS,
     'if (e && e.codigo === "not_found") {', 'if (false) {'),
    ("estados: un 403 se toma por enlace roto", JS,
     'if (e && e.codigo === "not_found") {', 'if (e && (e.status === 403 || e.codigo === "not_found")) {'),
    ("pedidos: la respuesta se pide sin pasar por pedir", JS,
     "d = await pedir(", "d = await ((u) => fetch(u, { headers: { Authorization: `Bearer ${TOKEN}` } }).then((r) => r.json()))("),
    ("estados: un error del servidor se muestra como enlace roto", JS,
     'zona.replaceChildren(nodo("p", "rsp-error", "No se pudo cargar la respuesta: el servidor no contestó. Intenta de nuevo en unos minutos."));',
     "RSP = null; return enlaceRoto(ENLACE_SIN_RESPUESTA, ENLACE_SIN_RESPUESTA_DETALLE);"),
    ("estados: la carga de una tarjeta tapa la pantalla", JS,
     'el("p", "rsp-cargando", "Cargando la respuesta…")', 'el("p", "cargando", "Cargando la respuesta…")'),
    ("tarjeta: el aviso de que no nombra sale al revés", JS,
     "r.aparece === false ?", "r.aparece === true ?"),
    ("tarjeta: los huecos se pintan como «null»", JS, "poner(t, [", "t.append(...["),
    ("tarjeta: el html del servidor se escribe como texto", JS,
     "txt.innerHTML = r.html;", "txt.textContent = r.html;"),
    # Entrada en la ficha
    ("entrada: va al final aunque haya zona privada", APP,
     "zonas.splice(privada < 0 ? zonas.length : privada, 0,", "zonas.splice(zonas.length, 0,"),
    ("entrada: no se oculta al comparar", APP,
     "    soloDeLaMarca(x);\n    if (E.vs || E.cartera) x.hidden = true;\n    raiz.append(x);",
     '    if (!x.classList.contains("rsp-entrada")) soloDeLaMarca(x);\n    if ((E.vs || E.cartera) && !x.classList.contains("rsp-entrada")) x.hidden = true;\n    raiz.append(x);'),
    ("carga: el HTML no pide la página", HTML, '<script src="/static/respuestas.js"></script>\n', ""),
]


def _correr(tests):
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rA", *tests],
        cwd=RAIZ, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(RAIZ), "PYTHONDONTWRITEBYTECODE": "1",
             "PANEL_PINTURA": "exigir", "PANEL_RUTAS": "exigir"})
    salida = r.stdout + r.stderr
    caidos = set(re.findall(r"^(?:FAILED|ERROR) (\S+)", salida, re.M))
    return r.returncode, {c.split("::")[-1] for c in caidos}


def main(argv):
    desde, hasta = 1, len(MUTANTES)
    if "--rango" in argv:
        desde, hasta = (int(x) for x in argv[argv.index("--rango") + 1].split("-"))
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
        if not desde <= i <= hasta:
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
    print(f"\nmutantes {desde}-{hasta}: {len(muertos)} muertos de {hasta - desde + 1}; vivos: {len(vivos)}")
    return 1 if vivos else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
