"""Mutación de la vista de Google AI Mode (`vista_ai_mode.py`) y su cableado.

Uso: python tests/api/panel/mutacion_vista_ai_mode.py [--solo N]
(muta en sitio y revierte siempre el archivo). Un mutante, un cambio. Cada
uno debe ser matado por al menos un test; imprime el primer test que lo mata
para poder leer POR QUÉ murió. Si alguno sobrevive o no aplica, sale 1.
Modifica el árbol: correr solo en un worktree propio y con todo commiteado.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
PANEL = RAIZ / "segunlaia/api/panel"
TESTS = ["tests/api/panel/test_vista_ai_mode.py"]
V = "vista_ai_mode.py"

MUTANTES = [
    # Lo que no debe verse
    ("V1 sin escapar el texto", V,
     '            s = _esc("".join(trozo))', '            s = "".join(trozo)'),
    ("V2 sin borrar las citas escritas en el texto", V,
     "        for m in _CITA_EN_TEXTO.finditer(texto):\n            for k in range(m.start(), m.end()):\n                borrar[k] = True",
     "        for m in _CITA_EN_TEXTO.finditer(texto):\n            pass"),
    ("V3 sin quitar los $ de la fórmula", V,
     "            borrar[m.start()] = borrar[m.end() - 1] = True\n    for m in re.finditer(r\"\\\\text",
     "            pass\n    for m in re.finditer(r\"\\\\text"),
    ("V4 sin quitar \\text{}", V,
     "        for k in range(m.start(), m.start(1)):\n            borrar[k] = True\n        borrar[m.end() - 1] = True",
     "        pass"),
    ("V5 el \\n literal se ve", V,
     "            borrar[m.start()] = True\n            cambio[m.start() + 1] = \" \"",
     "            pass"),
    ("V6 el \\n literal en el extracto se ve", V,
     '{_esc(ref["snippet"].replace(chr(92) + "n", " "))}', '{_esc(ref["snippet"])}'),
    # Bloques
    ("B1 titular como párrafo", V,
     '        return f"<h4>{p.bloque_inline(b)}</h4>"', '        return f"<p>{p.bloque_inline(b)}</p>"'),
    ("B2 sin negritas", V,
     "                    neg[k] = True", "                    neg[k] = False"),
    ("B3 la tabla sin encabezado", V,
     '        tag = "th" if n == 0 else "td"', '        tag = "td"'),
    ("B4 enlaces de Google en el texto", V,
     "            if not txt or not _es_publicable(url):", "            if not txt or not url:"),
    ("B5 sin enlaces en el texto", V,
     "                    enl[k] = url", "                    enl[k] = None"),
    # Citas
    ("C1 el chip sin «+N»", V,
     "            if len(idx) > 1 else \"\"", "            if False else \"\""),
    ("C2 el chip con el dominio y no el medio", V,
     '        return (ref.get("source") or dominio_de_referencia(ref)',
     '        return (dominio_de_referencia(ref) or ref.get("source")'),
    ("C3 la URL final se ignora", V,
     '        if _es_publicable(f.get("url")):\n            return f["url"]',
     '        if False:\n            return f["url"]'),
    ("C4 el enlace directo del crudo se ignora", V,
     '        if _es_publicable(ref.get("link")):\n            return ref["link"]',
     '        if False:\n            return ref["link"]'),
    ("C5 la portada de Google como destino", V,
     '        return f"https://{dom}/" if dom and _es_publicable(f"https://{dom}/") else None',
     '        return f"https://{dom}/" if dom else None'),
    ("C6 el dominio no sale del ícono", V,
     '    return _host((q.get("url") or [""])[0])', "    return None"),
    ("C7 Google no se reconoce", V,
     '    return bool(re.fullmatch(r"google\\.[a-z]{2,3}(?:\\.[a-z]{2})?", h))',
     "    return False"),
    # Lugares
    ("L1 sin reseñas", V,
     "        if isinstance(resenas, int):", "        if False:"),
    ("L2 el Sitio web redirector se ofrece", V,
     "        elif texto and _es_publicable(url):", "        elif texto and url:"),
    ("L3 sin Cómo llegar", V,
     '        if texto == AM.TEXTO_COMO_LLEGAR and _es_enlace_de_maps(url):',
     "        if False:"),
    ("L4 sin dirección", V,
     '    donde = [x for x in (lr.get("open_state"), lr.get("address")) if x]',
     '    donde = [x for x in (lr.get("open_state"),) if x]'),
    ("L5 calificación con punto", V,
     """        txt = f'{rating:.1f}'.replace(".", ",")""", """        txt = f'{rating:.1f}'"""),
    # Ubicación y resaltado
    ("U1 sin resolver escapes", V,
     "        if c == \"\\\\\" and i + 1 < n and src[i + 1] in _ESCAPABLES:\n            chars",
     "        if False:\n            chars"),
    ("U2 sin quitar la sintaxis de enlace", V,
     "            m = _ENLACE_MD.match(src, i)\n            if m is not None:",
     "            m = _ENLACE_MD.match(src, i)\n            if False:"),
    ("U3 la fórmula se desescapa", V,
     '            if m is not None and "\\\\" in m.group(1):\n                chars.extend',
     '            if False:\n                chars.extend'),
    ("U4 el cursor no avanza", V,
     "            self.cursor = i + len(texto)\n            return self.offs",
     "            return self.offs"),
    ("U5 la marca parcial se acepta", V,
     "            if any(self.src[o] != \"\\\\\" for o in faltan):\n                continue",
     "            pass"),
    ("U7 no se declara lo no puesto", V,
     "    return Vista(html_, [i for i in range(len(resaltados)) if i not in p.puestos])",
     "    return Vista(html_, [])"),
    # Fuentes
    ("F1 sin lista de fuentes", V,
     "    html_ = f'<div class=\"aim\">{cuerpo}{_fuentes(p)}</div>'",
     "    html_ = f'<div class=\"aim\">{cuerpo}</div>'"),
    ("F2 sin extracto", V,
     "                    if ref.get(\"snippet\") else \"\")", "                    if False else \"\")"),
    ("F3 el dominio de Google se muestra", V,
     "        if dom and _es_de_google(f\"https://{dom}/\"):\n            dom = None",
     "        if False:\n            dom = None"),
    # Cuándo no aplica
    ("N1 sin descartar el formato anterior", V,
     "    if any(AM.es_bloque_de_tarjeta(b) for b in AM._bloques(bloques)):\n        return None",
     "    if False:\n        return None"),
    ("N2 limpiar no quita marcadores", V,
     "    return _MARCADOR.sub(tapar, _URL_DE_GOOGLE.sub(tapar, texto or \"\"))",
     "    return _URL_DE_GOOGLE.sub(tapar, texto or \"\")"),
    ("N3 limpiar no quita las URLs", V,
     "    return _MARCADOR.sub(tapar, _URL_DE_GOOGLE.sub(tapar, texto or \"\"))",
     "    return _MARCADOR.sub(tapar, texto or \"\")"),
    ("N4 limpiar toca los enlaces de tarjeta", V,
     '    r"(?<!\\])[ \\t]*(?<!\\])\\\\?\\(https', '    r"[ \\t]*\\\\?\\(https'),
    # Cableado
    ("A1 la ruta no usa la vista", "app.py",
     '            if r.get("html_ai_mode") is not None:\n                d["html"] = r["html_ai_mode"]',
     '            if False:\n                d["html"] = r["html_ai_mode"]'),
    ("A2 la ruta no limpia sin crudo", "app.py",
     '        return {**r, "answer_text": vista_ai_mode.limpiar_texto(fuente)}',
     "        return r"),
    ("A3 la ruta no pasa la URL final", "app.py",
     "    fuentes = [{**vistas.fuente(s), \"position\": s.get(\"position\")}",
     "    fuentes = [{**vistas.fuente(s), \"position\": None}"),
    ("S1 la consulta no trae el crudo", "store.py",
     "        crudo = plataforma == AM.PLATAFORMA", "        crudo = False"),
    ("S2 la consulta trae el crudo de todas", "store.py",
     "        crudo = plataforma == AM.PLATAFORMA", "        crudo = True"),
]


def main() -> int:
    solo = None
    if "--solo" in sys.argv:
        solo = sys.argv[sys.argv.index("--solo") + 1]
    vivos = []
    for nombre, rel, a, b in MUTANTES:
        if solo and not nombre.startswith(solo + " "):
            continue
        ruta = PANEL / rel
        original = ruta.read_text(encoding="utf-8")
        if original.count(a) != 1:
            print(f"NO APLICA {nombre}: el original aparece {original.count(a)} veces")
            vivos.append(nombre)
            continue
        try:
            ruta.write_text(original.replace(a, b), encoding="utf-8")
            r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x",
                                "-p", "no:cacheprovider", *TESTS],
                               cwd=RAIZ, capture_output=True, text=True)
        finally:
            ruta.write_text(original, encoding="utf-8")
        if r.returncode != 0:
            m = re.search(r"^(?:FAILED|ERROR) (\S+)", r.stdout, re.M)
            print(f"MATADO  {nombre}  ← {m.group(1) if m else r.stdout[-200:]}")
        else:
            print(f"VIVO    {nombre}")
            vivos.append(nombre)
    return 1 if vivos else 0


if __name__ == "__main__":
    sys.exit(main())
