"""Mutación del formulario «Ayúdanos a mejorar Según la IA» (`app.js` y `styles.css`).

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_que_viste.py
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_que_viste.py --solo 3
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_que_viste.py --seco

Aplica cada mutante, corre `test_opinar_en_pantalla.py` con Chrome
(`PANEL_OPINAR=exigir`, para que «no pude mirar» no cuente como muerto) y
restaura el archivo SIEMPRE. Un mutante cuyo texto original no aparece
EXACTAMENTE una vez aborta la corrida, y cada uno comprueba que el archivo
cambió antes de correr. Al final separa los tests que se vieron fallar de los
que nunca fallaron. Modifica el árbol: no correr en un checkout compartido.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
CSS = "segunlaia/api/panel/static/styles.css"
JS = "segunlaia/api/panel/static/app.js"
TESTS = ["tests/api/panel/test_opinar_en_pantalla.py"]

# (nombre, archivo, original, mutado) — `original` con texto único.
MUTANTES = [
    ("texto: la bajada ya no admite que está en desarrollo", JS,
     "Según la IA está en desarrollo y todavía tiene errores.",
     "Según la IA está listo."),
    ("texto: otro título", JS,
     'titulo: "Ayúdanos a mejorar Según la IA",', 'titulo: "Opinar",'),
    ("texto: vuelve el rótulo largo de clasificación", JS,
     '["clasificacion", "Una clasificación",', '["clasificacion", "Una decisión de clasificación",'),
    ("contrato: cambia el valor de un tipo", JS,
     '["clasificacion", "Una clasificación",', '["clasif", "Una clasificación",'),
    ("texto: el botón vuelve a decir solo «Enviar»", JS,
     'enviar: "Enviar comentario",', 'enviar: "Enviar",'),
    ("a11y: el diálogo no se nombra por su título", JS,
     'caja.setAttribute("aria-labelledby", "opinar-titulo");',
     'caja.setAttribute("aria-label", "Opinar sobre esta pantalla");'),
    ("foco: no entra al formulario al abrir", JS,
     """  ($("input[name='opinar-tipo']:checked") || $("#opinar-caja")).focus({ preventScroll: true });\n""",
     ""),
    ("foco: no vuelve al botón al cerrar", JS,
     "  boton.focus({ preventScroll: true });\n", ""),
    ("teclado: Escape no cierra", JS,
     'if (e.key === "Escape") { e.preventDefault(); cerrarOpinar(); return; }',
     'if (false) { e.preventDefault(); cerrarOpinar(); return; }'),
    ("teclado: el Tab se escapa", JS,
     '    if (e.key === "Tab") encerrarElFoco(e, caja);\n', ""),
    ("teclado: Shift+Tab desde el primero va al primero", JS,
     "e.preventDefault(); ultimo.focus();", "e.preventDefault(); primero.focus();"),
    ("fondo: el clic afuera no cierra", JS,
     'fondo.addEventListener("click", () => cerrarOpinar());', ""),
    ("animación: no parte del botón", JS,
     "{ clipPath: recorteDelBoton(caja),", '{ clipPath: "inset(0px 0px 0px 0px)",'),
    ("animación: cerrar no vuelve al botón (no se invierte)", JS,
     "const ida = (cuadros) => (abrir ? cuadros :", "const ida = (cuadros) => (true ? cuadros :"),
    ("animación: el recorte mide mal la izquierda", JS,
     "const izquierda = Math.max(0, b.left - c.left);", "const izquierda = 0;"),
    ("animación: el último cuadro queda pegado", JS,
     "    animaciones.forEach((a) => a.cancel());\n  });\n", "  });\n"),
    ("reduced-motion: se ignora", JS,
     'return window.matchMedia("(prefers-reduced-motion: reduce)").matches;', "return false;"),
    ("reduced-motion: sin fundido de la caja", JS,
     "      animaciones.push(caja.animate(ida([{ opacity: 0 }, { opacity: 1 }]), opciones));\n    } else {",
     "    } else {"),
    ("400 px: la caja no ocupa la pantalla", CSS,
     "    inset: 0; width: auto; max-height: none; border: 0; border-radius: 0;",
     "    width: auto; max-height: none; border: 0; border-radius: 0;"),
    ("400 px: las tarjetas siguen de a dos", CSS,
     "  .opinar-tarjetas { grid-template-columns: 1fr; gap: 8px; }\n", ""),
    ("oscuro: blanco sobre el acento", CSS,
     ".opinar-btn, .btn-opinar { --sobre-acento: var(--papel); }",
     ".opinar-btn, .btn-opinar { --sobre-acento: #fff; }"),
    ("aviso: vuelve al final del contenido", JS,
     '  const pie = el("div", "opinar-pie");\n  pie.append(aviso);',
     '  cuerpo.append(aviso);\n  const pie = el("div", "opinar-pie");'),
    ("pie: deja de estar pegado abajo", CSS,
     "  position: sticky; bottom: 0; z-index: 1;\n  display: flex; flex-wrap: wrap;",
     "  position: static;\n  display: flex; flex-wrap: wrap;"),
    ("envío: sin tope de 4000", JS,
     "if (comentario.length > TOPE_DEL_COMENTARIO) {", "if (false) {"),
    ("envío: el tipo elegido no viaja", JS,
     """tipo: ($("input[name='opinar-tipo']:checked") || {}).value || "otro",""", 'tipo: "otro",'),
    ("cita: se vuelve a leer al cambiar la selección", JS,
     "  document.body.append(boton, panel);\n  contar();",
     "  document.body.append(boton, panel);\n"
     '  document.addEventListener("selectionchange", () => { if (!panel.hidden) ponerCita(seleccionActual()); });\n'
     "  contar();"),
    ("tarjeta: no es un label, el clic no elige", JS,
     'const lab = el("label", "opinar-tipo");', 'const lab = el("div", "opinar-tipo");'),
    ("texto: vuelve «calce»", JS,
     "lo que no encaje en lo anterior.", "lo que no calce en lo anterior."),
    ("texto: el botón vuelve a decir «pantallazo»", JS,
     'pantallazo: "Agregar una captura de pantalla",', 'pantallazo: "Agregar un pantallazo",'),
    ("texto: la ayuda pierde la concordancia («enviarlo»)", JS,
     "Antes de enviarla vas a ver la imagen.", "Antes de enviarlo vas a ver la imagen."),
    ("texto: con la captura puesta, «Cambiar el pantallazo»", JS,
     '"Cambiar la captura de pantalla"', '"Cambiar el pantallazo"'),
    ("texto: «Descartar el pantallazo»", JS,
     '"Descartar la captura de pantalla"', '"Descartar el pantallazo"'),
    ("texto: la vista previa dice «pantallazo»", JS,
     '"Vista previa de la captura de pantalla que se va a enviar"',
     '"Vista previa del pantallazo que se va a enviar"'),
    ("texto: vuelve el aviso de tope que dice «entra»", JS,
     'return { motivo: "La captura es demasiado grande, incluso reducida. Envía el comentario sin la imagen." };',
     'return { motivo: `Ni reescalada, la captura entra en ${TOPE_DEL_PANTALLAZO} bytes. Envía el comentario sin foto.` };'),
    ("captura: la que no entra se adjunta igual", JS,
     "if (png && png.size <= TOPE_DEL_PANTALLAZO) return png;",
     "if (png) return png;"),
    ("gracias: el acuse ya no agradece", JS,
     ': "Gracias por tu aporte. Ya nos llegó y lo vamos a revisar."));',
     ': "Listo. Ya nos llegó y lo vamos a revisar."));'),
]


def _correr(tests):
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rA", *tests],
        cwd=RAIZ, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(RAIZ), "PYTHONDONTWRITEBYTECODE": "1",
             "PANEL_OPINAR": "exigir"})
    salida = r.stdout + r.stderr
    return (r.returncode, set(re.findall(r"^(?:FAILED|ERROR) (\S+)", salida, re.M)),
            set(re.findall(r"^PASSED (\S+)", salida, re.M)), salida)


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
    codigo, fallados, todos, _ = _correr(TESTS)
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
            if nuevo == texto:
                print(f"!! [{i}] {nombre}: el mutante NO cambió el archivo")
                return 2
            ruta.write_text(nuevo, encoding="utf-8")
            codigo, fallados, _, salida = _correr(TESTS)
        finally:
            ruta.write_text(texto, encoding="utf-8")
        if codigo != 0:
            muertos.append(nombre)
            vistos |= fallados
            print(f"muerto  [{i}] {nombre}  ({len(fallados)} en rojo)", flush=True)
            for f in sorted(fallados):
                m = re.search(r"^E\s+(.*)$", salida.split(f.split("::")[-1], 1)[-1], re.M)
                print(f"          {f.split('::', 1)[-1]}  ·  {m.group(1)[:110] if m else ''}")
        else:
            vivos.append(nombre)
            print(f"VIVO    [{i}] {nombre}", flush=True)
    if solo is not None:
        return 1 if vivos else 0
    print(f"\nmutantes: {len(muertos)} muertos de {len(MUTANTES)}; vivos: {len(vivos)}")
    print(f"tests: {len(todos)} en total; vistos fallar {len(todos & vistos)}; "
          f"nunca fallaron {len(todos - vistos)}:")
    for t in sorted(todos - vistos):
        print(f"  · {t.split('::', 1)[-1]}")
    return 1 if vivos else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
