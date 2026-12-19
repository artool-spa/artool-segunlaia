"""Mutación de los logos con dos versiones (versión para fondo claro y para fondo oscuro).

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_logos_dos_versiones.py
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_logos_dos_versiones.py --solo 7
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_logos_dos_versiones.py --seco

Aplica cada mutante sobre el archivo real, corre `test_logos_dos_versiones.py` (y los tests vecinos) y
restaura el archivo SIEMPRE. `--solo ID` confirma que un vivo se aplicó. Un mutante cuyo texto original
no aparece EXACTAMENTE una vez aborta la corrida («aplicado 0 veces» no cuenta como muerto ni como vivo).
Modifica el árbol: no correr en un checkout compartido ni con otra suite corriendo.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
P = "segunlaia/api/panel/"
TD, LB, LOGOS, JS, CSS = (P + "tinta_de_logo.py", P + "logos_bucket.py", P + "logos.py",
                          P + "static/app.js", P + "static/styles.css")
TESTS = ["tests/api/panel/test_logos_dos_versiones.py", "tests/api/panel/test_logos_bucket.py",
         "tests/api/panel/test_logos.py", "tests/api/panel/test_tinta_de_logo.py"]

MUTANTES = [
    # ── la regla del papel en el tema oscuro ──
    ("regla: el umbral deja de incluirse", TD,
     "m.noche >= TINTA_MINIMA_NOCHE else CLARO", "m.noche > TINTA_MINIMA_NOCHE else CLARO"),
    ("regla: el umbral baja a 30 %", TD,
     "m.noche >= TINTA_MINIMA_NOCHE else CLARO", "m.noche >= 0.30 else CLARO"),
    ("regla: un activo sin tinta va al papel del tema", TD,
     "m is not None and m.tinta and m.noche", "m is not None and m.noche"),
    ("regla: lo que no está medido va al papel del tema", TD,
     "m.noche >= TINTA_MINIMA_NOCHE else CLARO", "m.noche >= TINTA_MINIMA_NOCHE else TEMA"),
    ("medida: la noche se mide con el contraste invertido", TD,
     "        if contraste(sobre_noche, lum_noche) >= CONTRASTE_MINIMO:",
     "        if contraste(sobre_noche, lum_noche) < CONTRASTE_MINIMO:"),
    ("medida: la noche se mide sobre el tile oscuro", TD,
     "    lum_noche = luminancia(*FONDO_NOCHE)", "    lum_noche = luminancia(*FONDO_OSCURO)"),
    ("medida: el papel de la noche no es el del css", TD,
     "FONDO_NOCHE = (0x0D, 0x12, 0x18)", "FONDO_NOCHE = (0x0D, 0x12, 0x19)"),
    ("tabla: la columna noche no se lee", TD,
     'float(m.get("blanco", 0.0)), float(m.get("noche", 0.0)))', 'float(m.get("blanco", 0.0)), 0.0)'),
    ("tabla: la columna noche no se escribe", TD,
     '                        "noche": round(m.noche, 4)}', '                        "noche": 0.0}'),
    # ── el catálogo ──
    ("catálogo: el objeto oscuro del bucket se ignora", LOGOS,
     "        if propio is not None:", "        if False:"),
    ("catálogo: el archivo oscuro del repo se ignora", LOGOS,
     "        if self._raiz is not None and (self._raiz / nombre).is_file():",
     "        if False:"),
    ("catálogo: el archivo oscuro del repo trae url", LOGOS,
     '            return {"archivo": nombre, "url": None, "fondo": self._fondos.en_oscuro(nombre)}',
     '            return {"archivo": nombre, "url": "", "fondo": self._fondos.en_oscuro(nombre)}'),
    ("catálogo: el archivo oscuro del repo siempre va sobre el papel del tema", LOGOS,
     '            return {"archivo": nombre, "url": None, "fondo": self._fondos.en_oscuro(nombre)}',
     '            return {"archivo": nombre, "url": None, "fondo": "tema"}'),
    ("catálogo: sin imagen también hay versión oscura", LOGOS,
     "        if obj_claro is None and not archivo_claro:\n            return None",
     "        if False:\n            return None"),
    ("catálogo: sin versión propia no se usa el mismo archivo", LOGOS,
     '        return {"archivo": archivo_claro, "url": None,\n                "fondo": self._fondos.en_oscuro(archivo_claro)}',
     '        return None'),
    ("catálogo: el objeto oscuro del bucket sin generación en la url", LOGOS,
     '                "url": f"/static/logos/{propio.nombre}?v={propio.generacion}",',
     '                "url": f"/static/logos/{propio.nombre}",'),
    ("catálogo: el papel de un objeto distinto del repo reutiliza la tabla", LOGOS,
     "        if self._md5_del_repo(obj.nombre) == obj.md5:\n            return self._fondos.en_oscuro(obj.nombre)",
     "        if True:\n            return self._fondos.en_oscuro(obj.nombre)"),
    ("catálogo: el papel oscuro de un objeto se mide como el claro", LOGOS,
     "        return self._bucket.en_oscuro(obj)", "        return self._bucket.fondo(obj)"),
    ("catálogo: el logo del bucket no trae versión oscura", LOGOS,
     '                "oscuro": self._version_oscura(brand_id, obj, None),', '                "oscuro": None,'),
    ("catálogo: el logo del repo no trae versión oscura", LOGOS,
     '            "oscuro": self._version_oscura(brand_id, None, archivo),', '            "oscuro": None,'),
    ("bucket: el papel oscuro se mide cada vez", LB,
     "            if clave in self._medidas:\n                return self._medidas[clave]",
     "            if False:\n                return self._medidas[clave]"),
    ("bucket: un objeto que no se puede medir va al papel del tema", LB,
     "        if medida is None:\n            return T.CLARO\n        return T.FondosDeLogo",
     "        if medida is None:\n            return T.TEMA\n        return T.FondosDeLogo"),
    # ── la pantalla ──
    ("pantalla: el tema oscuro se lee al revés", JS,
     'raiz.getAttribute("data-tema") === "oscuro";', 'raiz.getAttribute("data-tema") === "claro";'),
    ("pantalla: el tema oscuro pinta la versión clara", JS,
     "  if (enOscuro && logo.oscuro) {", "  if (false && logo.oscuro) {"),
    ("pantalla: la versión oscura de papel claro va sobre el tema", JS,
     'papel: v.fondo === "claro" ? "claro" : "",', 'papel: "",'),
    ("pantalla: la versión oscura del bucket pierde su dirección con generación", JS,
     "direccion: aBase(v.url || `/static/logos/${encodeURIComponent(v.archivo)}`),",
     "direccion: aBase(`/static/logos/${encodeURIComponent(v.archivo)}`),"),
    ("pantalla: sin versión oscura el logo queda sobre el papel del tema", JS,
     'papel: logo.fondo === "oscuro" ? "oscuro" : (enOscuro ? "claro" : ""),',
     'papel: logo.fondo === "oscuro" ? "oscuro" : "",'),
    ("pantalla: la variante blanca ya no pide papel oscuro", JS,
     'papel: logo.fondo === "oscuro" ? "oscuro" : (enOscuro ? "claro" : ""),',
     'papel: enOscuro ? "claro" : "",'),
    ("pantalla: el repintado no corre con el cambio de tema", JS,
     '  document.addEventListener("tema-panel", repintarLogos);\n', ""),
    ("pantalla: el repintado no mira los logos de la página", JS,
     'document.querySelectorAll("img.logo")', 'document.querySelectorAll("img.nada")'),
    ("pantalla: un logo del dorso sin pedir se pide al cambiar el tema", JS,
     "  if (diferir || img.dataset.src !== undefined) img.dataset.src = v.direccion;",
     "  if (diferir) img.dataset.src = v.direccion;"),
    ("pantalla: la clase del papel anterior no se quita", JS,
     '    .filter((c) => c && c !== "en-claro" && c !== "en-oscuro")', '    .filter((c) => c)'),
    # ── la hoja ──
    ("css: el papel claro fijo es el del tema", CSS,
     "\n.logo.en-claro {\n  background: var(--papel-logo-claro);", "\n.logo.en-claro {\n  background: var(--papel-2);"),
    ("css: el sin confirmar pierde el papel claro fijo", CSS,
     ".caja-logo.provisorio .logo.en-claro {\n  background: var(--papel-logo-claro);",
     ".caja-logo.provisorio .logo.en-claro {\n  background: var(--papel-2);"),
    ("css: el papel claro fijo cambia de tono", CSS,
     "--papel-logo-claro: #f6f7f9;", "--papel-logo-claro: #e6e7e9;"),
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
