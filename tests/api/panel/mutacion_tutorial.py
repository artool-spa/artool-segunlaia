"""Mutación del tutorial con cursor de la ficha (`static/tutorial.js`).

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_tutorial.py
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_tutorial.py --seco
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_tutorial.py --rango 1-8

Aplica cada mutante, corre `test_tutorial_cursor.py` (con Chrome, `PANEL_TUTORIAL=exigir`:
«no pude mirar» no cuenta como muerto) hasta el primer rojo y restaura el archivo SIEMPRE.
Un mutante cuyo texto original no aparece EXACTAMENTE una vez aborta la corrida. Modifica
el árbol: no correr en un checkout compartido.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
JS = "segunlaia/api/panel/static/tutorial.js"
HTML = "segunlaia/api/panel/static/index.html"
APP = "segunlaia/api/panel/app.py"
TESTS = ["tests/api/panel/test_tutorial_cursor.py"]

# (nombre, archivo, original, mutado) — `original` con texto único.
MUTANTES = [
    ("movimiento reducido: igual crea tutoriales", JS, "if (sin) return;", "void 0;"),
    ("comparación: se crean tutoriales en la comparación", JS,
     "if (registradas.has(caja) || comparando(caja)) continue;", "if (registradas.has(caja)) continue;"),
    ("comparación: no se detiene al pasar a comparar", JS,
     'else if (comparando(caja)) t.parar("comparando");', 'else if (false) t.parar("comparando");'),
    ("navegación: no detecta el gráfico desconectado", JS,
     'if (!caja.isConnected) t.parar("desconectada");', 'if (false) t.parar("desconectada");'),
    ("huella: el gráfico no vuelve a como estaba", JS, "deshacer(huella);", "void 0;"),
    ("limpieza: el cursor sigue en la página al parar", JS, "cursor.remove();", ""),
    ("limpieza: al parar no se limpian los temporizadores", JS,
     "clearTimeout(reloj); clearTimeout(espera);\n      cancelarAnimaciones();", "cancelarAnimaciones();"),
    ("limpieza: al parar siguen los cuadros de animación", JS,
     "clearTimeout(reloj); clearTimeout(espera);\n      cancelarAnimaciones();", "clearTimeout(reloj); clearTimeout(espera);"),
    ("persona: un clic no lo detiene", JS,
     'for (const tipo of ["pointerdown", "touchstart", "keydown"]) {', 'for (const tipo of ["touchstart", "keydown"]) {'),
    ("persona: pasar de largo ya lo detiene", JS, "const ESPERA_PARAR_MS = 600;", "const ESPERA_PARAR_MS = 0;"),
    ("persona: el mouse quieto no lo detiene", JS,
     "espera = setTimeout(() => aprender(), ESPERA_PARAR_MS);", "void 0;"),
    ("persona: mover el mouse sobre el gráfico no lo corta", JS,
     "if (e.isTrusted && (e.pointerType !== \"mouse\" || e.movementX || e.movementY)) aprender();", "void e;"),
    ("persona: un pointermove sin desplazamiento también lo corta", JS,
     "(e.pointerType !== \"mouse\" || e.movementX || e.movementY)", "true"),
    ("aprendido: solo se apaga la tarjeta usada, no las de su tipo", JS,
     "if (t.tipo === tipo) t.parar(", "if (t.tipo === tipo && (caja === enUso || enUso === true)) t.parar("),
    ("aprendido: vuelve al repintar la ficha", JS, "if (aprendidos.has(p.tipo)) continue;", "void 0;"),
    ("franja: toca anillos que no se ven en la pista", JS,
     "return !vent || (x > vent.left + 10 && x < vent.right - 10);", "return true;"),
    ("franja: no se desliza", JS, "demo.fijar(t < 1 ? inicio + dir * amp * s : inicio);", "void 0;"),
    ("franja: usar el zoom o la pista no la apaga", JS,
     'document.addEventListener("cg-franja-uso", alUsarFranja);', "void 0;"),
    ("franja: al usarla se repone bajo el dedo", JS, 'if (motivo !== "en uso") reponer();', "reponer();"),
    ("frase: no se ve junto al cursor", JS, 'txt.style.display = o && o.texto ? "" : "none";', 'txt.style.display = "none";'),
    ("carrusel: en escritorio dice «toca»", JS, '"Haz clic en un color para filtrar"', '"Toca un color para filtrar"'),
    ("carrusel: en escritorio no muestra un tipo", JS,
     'antes: mostrar(-1), accion: mostrar(0) },\n      { punto: ts[0], texto: "Otro clic',
     'antes: mostrar(-1), accion: mostrar(-1) },\n      { punto: ts[0], texto: "Otro clic'),
    ("carrusel: pasar el mouse lo corta", JS, "if (pista.corta) {", "if (false) {"),
    ("carrusel: su flecha no lo corta", JS, '".cg-car-flecha, .apilada > i[data-tipo]', '".cg-car-flechaX, .apilada > i[data-tipo]'),
    ("araña: toma el vértice de la leyenda", JS,
     'const vert = svg ? [...svg.querySelectorAll(".arana-propia .arana-vertice")] : [];',
     'const vert = [...caja.querySelectorAll(".arana-propia .arana-vertice")];'),
    ("araña: toca un solo punto", JS,
     "return [...new Set([max, min])].map((k) => ({ punto: vert[k], disparar: cunas[k] }));",
     "return [...new Set([max, min])].slice(0, 1).map((k) => ({ punto: vert[k], disparar: cunas[k] }));"),
    ("toque: no abre el globo del gráfico", JS, 'actual.dispatchEvent(evento("pointerenter"));', "void 0;"),
    ("toque: no cierra el globo del gráfico", JS, 'actual.dispatchEvent(evento("pointerleave"));', "void 0;"),
    ("cursor: vive dentro de la vista, no en su capa", JS,
     "document.body.append(capa);", 'document.querySelector("#vista").append(capa);'),
    ("cursor: la capa no está oculta a lectores", JS, 'capa.setAttribute("aria-hidden", "true");', ""),
    ("estilos: el CSS usa transiciones", JS, ".tuto-cursor{position:absolute;left:0;top:0;width:0;height:0;opacity:0;pointer-events:none}",
     ".tuto-cursor{position:absolute;left:0;top:0;width:0;height:0;opacity:0;pointer-events:none;transition:opacity .4s}"),
    ("memoria: no lee lo aprendido al cargar", JS, "  recordarAprendidos();\n", ""),
    ("memoria: no escribe lo aprendido", JS, "    guardarMarca(tipo);\n", ""),
    ("memoria: 24 horas valen 0", JS, "const VIGENCIA_MS = 24 * 60 * 60 * 1000;", "const VIGENCIA_MS = 0;"),
    ("memoria: 24 horas valen para siempre", JS,
     "const VIGENCIA_MS = 24 * 60 * 60 * 1000;", "const VIGENCIA_MS = Infinity;"),
    ("memoria: al escribir no se limpia lo vencido o inválido", JS,
     "const ahora = Date.now(), m = marcasVigentes(ahora);", "const ahora = Date.now(), m = leerMarcas();"),
    ("memoria: no renueva la marca de un tipo vigente", JS, "      m[tipo] = ahora;", "      if (!(tipo in m)) m[tipo] = ahora;"),
    ("memoria: leer del almacenamiento fallido lanza", JS, "} catch (e) { return {}; }", "} catch (e) { throw e; }"),
    ("memoria: escribir en el almacenamiento fallido lanza", JS,
     "} catch (e) { /* sin almacenamiento: queda solo la visita */ }", "} catch (e) { throw e; }"),
    ("turno: no espera su turno", JS, "if (turno !== yo && !libre) {", "if (false) {"),
    ("turno: no lo suelta al terminar la vuelta", JS,
     "ocultar(); decir(null); reponer(); soltarTurno();", "ocultar(); decir(null); reponer();"),
    ("turno: no lo suelta al salir de pantalla", JS, "if (turno === yo) { soltarTurno(); reponer(); paso = 0; }", "void 0;"),
    ("turno: no lo suelta sin puntos que tocar", JS,
     "if (turno === yo) { soltarTurno(); ocultar(); decir(null); reponer(); paso = 0; }", "void 0;"),
    ("turno: no lo suelta al apagarse", JS, "      soltarTurno(); dejarFila();\n", "      dejarFila();\n"),
    ("fila: sin orden de llegada", JS, "const libre = !turno && (!fila.length || fila[0] === yo);", "const libre = !turno;"),
    ("fila: no la deja al salir de pantalla", JS, "paso = 0; }\n          dejarFila();", "paso = 0; }"),
    ("pulso: sin vencimiento", JS,
     "if (turno && turno !== yo && performance.now() - pulso > VENCE_MS) { turno.ocultar(); turno = null; }", "void 0;"),
    ("pulso: no oculta el cursor trabado", JS, "{ turno.ocultar(); turno = null; }", "{ turno = null; }"),
    ("scroll: corta todas las animaciones", JS, "if (viaje) viaje(); poner(q.x, q.y);", "cancelarAnimaciones(); poner(q.x, q.y);"),
    ("scroll: el cursor que se oculta sigue a su punto", JS,
     "const ocultar = () => { objetivoActual = null; opacidad(", "const ocultar = () => { opacidad("),
    ("carga: el HTML no pide el tutorial", HTML, '<script src="/static/tutorial.js"></script>\n', ""),
    ("carga: sin huella de contenido", APP,
     '"rubros.js", "rubros.css", "tutorial.js", "precarga.js",', '"rubros.js", "rubros.css", "precarga.js",'),
]


def _correr(tests):
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rA", "-x", *tests],
        cwd=RAIZ, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(RAIZ), "PYTHONDONTWRITEBYTECODE": "1", "PANEL_TUTORIAL": "exigir"})
    salida = r.stdout + r.stderr
    return r.returncode, set(re.findall(r"^(?:FAILED|ERROR) (\S+)", salida, re.M)), set(re.findall(r"^PASSED (\S+)", salida, re.M))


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
    codigo, fallados, _ = _correr(["tests/api/panel/test_tutorial_cursor.py"])
    if codigo != 0:
        print("La suite de base no está verde; no se muta sobre rojo:", *sorted(fallados), sep="\n")
        return 2
    vivos, muertos = [], []
    for i, (nombre, archivo, original, mutado) in enumerate(MUTANTES, 1):
        if not desde <= i <= hasta:
            continue
        ruta = RAIZ / archivo
        texto = ruta.read_text(encoding="utf-8")
        try:
            ruta.write_text(texto.replace(original, mutado), encoding="utf-8")
            codigo, fallados, _ = _correr(TESTS)
        finally:
            ruta.write_text(texto, encoding="utf-8")
        if codigo != 0:
            muertos.append(nombre)
            print(f"muerto  [{i}] {nombre}  ({', '.join(sorted(fallados))[:90]})", flush=True)
        else:
            vivos.append(nombre)
            print(f"VIVO    [{i}] {nombre}", flush=True)
    print(f"\nmutantes {desde}-{hasta}: {len(muertos)} muertos de {hasta - desde + 1}; vivos: {len(vivos)}")
    return 1 if vivos else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
