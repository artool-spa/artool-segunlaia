"""Mutación de las tarjetas de lugar de Google AI Mode en el panel.

Uso: python tests/api/panel/mutacion_tarjetas_de_lugar.py [--solo N]
(muta en sitio y revierte siempre el archivo). Un mutante, un cambio. Cada
uno debe ser matado por al menos un test; imprime el primer test que lo mata
para poder leer POR QUÉ murió. Si alguno sobrevive o no aplica, sale 1.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
PANEL = RAIZ / "segunlaia/api/panel"
TESTS = ["tests/api/panel/test_tarjetas_de_lugar.py",
         "tests/api/panel/test_panel_store.py"]

MUTANTES = [
    # markdown.py: el dibujo de la tarjeta
    ("M1 no lee ninguna tarjeta", "markdown.py",
     "dict(lineas_de_tarjeta(src)) if tarjetas is not None else {})",
     "{})"),
    ("M2 lee tarjetas en toda plataforma", "markdown.py",
     "dict(lineas_de_tarjeta(src)) if tarjetas is not None else {})",
     "dict(lineas_de_tarjeta(src)) if True else {})"),
    ("M3 el párrafo no corta en la tarjeta", "markdown.py",
     "                la in ctx.lineas_de_tarjeta\n                or _H.match(l)",
     "                _H.match(l)"),
    ("M4 no salta «Llamar»", "markdown.py",
     "    i = a + len(_LLAMAR) if src.startswith(_LLAMAR, a) else a",
     "    i = a"),
    ("M5 sin el enlace «Sitio web»", "markdown.py",
     "        enlaces.append(sitio)\n", "        pass\n"),
    ("M6 busca el nombre en otro offset", "markdown.py",
     "(ctx.tarjetas or {}).get(a)", "(ctx.tarjetas or {}).get(a + 1)"),
    ("M7 nunca marca la tarjeta mencionada", "markdown.py",
     '"tarjeta-lugar con-mencion" if con_mencion', '"tarjeta-lugar" if con_mencion'),
    ("M8 marca toda tarjeta anterior a la mención", "markdown.py",
     "t_ini < b and t_fin > a for", "t_ini < b for"),
    ("M9 el nombre se ve como rótulo", "markdown.py",
     '("tarjeta-lugar-nombre" if nombre', '("tarjeta-lugar-nombre sin-nombre" if nombre'),
    ("M10 el encabezado sin escapar", "markdown.py",
     "{_esc(nombre or ROTULO_SIN_NOMBRE)}", "{nombre or ROTULO_SIN_NOMBRE}"),
    ("M11 párrafo vacío sin descripción", "markdown.py",
     "    if d_fin > d_ini:\n        partes.append", "    if True:\n        partes.append"),
    # tarjetas.py: el encabezado
    ("T1 lee tarjetas con cualquier pin", "tarjetas.py",
     "        return MEN.config_de_version(matcher_version).ai_mode_fuentes",
     "        return True"),
    ("T2 otra plataforma también", "tarjetas.py",
     "        if plataforma != AM.PLATAFORMA:\n            return None",
     "        if False:\n            return None"),
    ("T3 no comprueba que el texto sea el leído", "tarjetas.py",
     "            if texto[ini:ini + largo] != AM.TEXTO_SITIO_WEB:\n                return {}",
     "            if False:\n                return {}"),
    ("T6 catálogo sin recortar al panel", "tarjetas.py",
     "\n                 if self._jer.nombre(b)})", "})"),
    ("T7 sin caché", "tarjetas.py",
     "            if self._enlaces is not None:\n                return self._enlaces",
     "            if False:\n                return self._enlaces"),
    ("T8 guarda el error", "tarjetas.py",
     '                log.exception("no se pudieron leer las tarjetas de lugar")\n                return {}',
     '                log.exception("no se pudieron leer las tarjetas de lugar")\n                self._enlaces = {}\n                return {}'),
    # tarjetas.py: el nombre de Google Maps
    ("P3 el archivo que falta tumba la respuesta", "tarjetas.py",
     "    except (OSError, ValueError, LookupError):", "    except ValueError:"),
    ("P4 sin el módulo de lugares tumba la respuesta", "tarjetas.py",
     "    if _LUGARES is None:\n        return None", "    if False:\n        return None"),
    ("P6 el panel no importa el módulo de lugares", "tarjetas.py",
     "    from segunlaia import lugares_ai_mode as _LUGARES\n",
     "    raise ImportError\n"),
    # La nota de un lugar fuera de Chile
    ("N1 sin llamada", "markdown.py",
     "{_esc(nombre or ROTULO_SIN_NOMBRE)}'\n              f'{llamada}</p>']",
     "{_esc(nombre or ROTULO_SIN_NOMBRE)}'\n              f'</p>']"),
    ("N2 sin notas al pie", "markdown.py",
     "    if ctx.notas:\n        # Al pie", "    if False:\n        # Al pie"),
    ("N3 numeración fija", "markdown.py",
     '<sup class="tarjeta-lugar-llamada">{len(ctx.notas)}</sup>',
     '<sup class="tarjeta-lugar-llamada">1</sup>'),
    ("N4 numeración de las notas desde 0", "markdown.py",
     "for k, nota in enumerate(ctx.notas, start=1)", "for k, nota in enumerate(ctx.notas)"),
    ("N5 la nota sin escapar", "markdown.py",
     "f\"<p><sup>{k}</sup> {_esc(nota)}</p>\"", "f\"<p><sup>{k}</sup> {nota}</p>\""),
    ("N6 nota también para Chile", "tarjetas.py",
     "    if nombre and pais and pais != PAIS_DE_LA_MEDICION:",
     "    if nombre and pais:"),
    ("N7 nota sin país", "tarjetas.py",
     "    if nombre and pais and pais != PAIS_DE_LA_MEDICION:",
     "    if nombre and pais != PAIS_DE_LA_MEDICION:"),
    ("N9 sin tolerar la función que falta", "tarjetas.py",
     'pais_de = getattr(_LUGARES, "pais_de_lugar", None)',
     "pais_de = _LUGARES.pais_de_lugar"),
    ("N10 país sin nombre de Maps", "tarjetas.py",
     "pais = pais_de(data_id) if (nombre and pais_de) else None",
     "pais = pais_de(data_id) if pais_de else None"),
    # El orden del encabezado
    ("T4 sin el dominio de respaldo", "tarjetas.py", '            nombre = marcas.get(a) or maps or dominios.get(a)', "            nombre = marcas.get(a) or maps"),
    ("T5 sin el nombre de la marca", "tarjetas.py", '            nombre = marcas.get(a) or maps or dominios.get(a)', "            nombre = maps or dominios.get(a)"),
    ("P1 sin el nombre de Maps", "tarjetas.py", '            nombre = marcas.get(a) or maps or dominios.get(a)', "            nombre = marcas.get(a) or dominios.get(a)"),
    ("P2 Maps gana sobre la marca", "tarjetas.py", '            nombre = marcas.get(a) or maps or dominios.get(a)', "            nombre = maps or marcas.get(a) or dominios.get(a)"),
    ("P7 el dominio gana sobre Maps", "tarjetas.py", '            nombre = marcas.get(a) or maps or dominios.get(a)', "            nombre = marcas.get(a) or dominios.get(a) or maps"),
    ("P5 sin el pin que lee tarjetas", "tarjetas.py",
     "        if not self.activo or not lineas:\n            return {}",
     "        if not lineas:\n            return {}"),
    ("N8 país fijo en la nota", "tarjetas.py", "            pais=pais)", '            pais="Estados Unidos")'),
    ("N11 sin nota cuando gana la marca", "tarjetas.py",
     "            if nombre and nota:", "            if nombre and nota and not marcas.get(a):"),
    ("A6 el modal sin la plataforma", "app.py",
     '            r.get("plataforma"), r.get("response_id"), r.get("answer_text")),',
     '            None, r.get("response_id"), r.get("answer_text")),'),
    # El bloque de fuentes de AI Mode
    ("R1 el render no corta", "markdown.py",
     "    rangos = _lineas(ctx.src if corte is None else ctx.src[:corte])",
     "    rangos = _lineas(ctx.src)"),
    ("R2 corta con cualquier pin", "tarjetas.py",
     "        if plataforma != AM.PLATAFORMA or not self.activo:\n            return None\n        return AM.corte_referencias",
     "        if plataforma != AM.PLATAFORMA:\n            return None\n        return AM.corte_referencias"),
    ("R3 corta en toda plataforma", "tarjetas.py",
     "        if plataforma != AM.PLATAFORMA or not self.activo:\n            return None\n        return AM.corte_referencias",
     "        if not self.activo:\n            return None\n        return AM.corte_referencias"),
    ("R4 la celda no corta", "app.py",
     '                    tarjetas.corte(plataforma, r.get("answer_text")))\n                for r in crudas],',
     '                    None)\n                for r in crudas],'),
    ("R5 la vista de respuestas no corta", "app.py",
     '                tarjetas.corte(plataforma, r.get("answer_text")))\n            respuestas.append',
     '                None)\n            respuestas.append'),
    ("R6 el modal no corta", "app.py",
     '            tarjetas.corte(r.get("plataforma"), r.get("answer_text")))',
     '            None)'),
    ("R7 primera pasada sin corte", "app.py",
     "        tarjetas, corte,\n    )", "        tarjetas, None,\n    )"),
    ("R8 segunda pasada sin corte", "app.py",
     "            tarjetas, corte,\n        )[0]", "            tarjetas, None,\n        )[0]"),
    # app.py: los tres caminos y las dos pasadas
    ("A1 la celda sin tarjetas", "app.py",
     "                _respuesta(r, tarjetas.encabezados(\n                    plataforma,",
     "                _respuesta(r, None and tarjetas.encabezados(\n                    plataforma,"),
    ("A2 la vista de respuestas sin tarjetas", "app.py",
     "            d = _respuesta(r, tarjetas.encabezados(",
     "            d = _respuesta(r, None and tarjetas.encabezados("),
    ("A3 el modal sin tarjetas", "app.py",
     "        return _respuesta_completa(r, marca, jer, tarjetas.encabezados(",
     "        return _respuesta_completa(r, marca, jer, None and tarjetas.encabezados("),
    ("A4 primera pasada sin tarjetas", "app.py",
     "        fuente, [r for i, r in enumerate(resaltados) if i not in desalineadas],\n        tarjetas,",
     "        fuente, [r for i, r in enumerate(resaltados) if i not in desalineadas],\n        None,"),
    ("A5 segunda pasada sin tarjetas", "app.py",
     "             if i not in desalineadas and i not in rotos],\n            tarjetas,",
     "             if i not in desalineadas and i not in rotos],\n            None,"),
    # store.py: la consulta del crudo
    ("S1 el crudo de otra plataforma", "store.py",
     "            plataforma=AM.PLATAFORMA, marca_de_tarjeta=",
     '            plataforma="chatgpt", marca_de_tarjeta='),
    ("S2 el crudo sin el filtro de tarjetas", "store.py",
     "              AND STRPOS(answer_text, @marca_de_tarjeta) > 0\n", ""),
]


#: Vivos esperados, con su porqué. T6: hoy las 424 marcas del catálogo de
#: dominios están todas en la jerarquía del panel, así que recortar el
#: catálogo no cambia nada; el recorte replica el de `MatcherAlias` para el
#: día en que el catálogo traiga una marca que el panel no conoce.
#: N10: sin nombre de Maps la nota no sale de todos modos (la condición final
#: exige `nombre`); el guardia solo ahorra la consulta del país.
EQUIVALENTES = {"T6 catálogo sin recortar al panel",
                "N10 país sin nombre de Maps"}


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
        elif nombre in EQUIVALENTES:
            print(f"VIVO    {nombre}  (equivalente, ver EQUIVALENTES)")
        else:
            print(f"VIVO    {nombre}")
            vivos.append(nombre)
    return 1 if vivos else 0


if __name__ == "__main__":
    sys.exit(main())
