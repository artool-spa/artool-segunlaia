"""Mutación del rediseño de la ficha y la página de rubros: comparar con un solo
botón, la lista y el desglose de rubros, el vocabulario (rubro, tu selección),
el medidor (pin, diferencia con su detalle, brillo), el zoom de la franja, el
carrusel de fuentes y los avisos por bloque.

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_rediseno.py
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_rediseno.py --solo 3
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_rediseno.py --contar

Aplica cada mutante (un cambio por mutante), corre `test_rubros_pintados.py`
en Chrome con `PANEL_RUBROS=exigir` (≈ 30 s por mutante) y restaura el archivo
SIEMPRE. Un mutante cuyo texto original no aparece EXACTAMENTE una vez aborta
la corrida antes de tocar nada; `--contar` (o `--seco`) solo verifica eso. Modifica el
árbol: no correr en un checkout compartido, y al terminar `git status` limpio.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
JS = "segunlaia/api/panel/static/app.js"
RUBROS = "segunlaia/api/panel/static/rubros.js"
CSS = "segunlaia/api/panel/static/rubros.css"
PANTALLA = ["tests/api/panel/test_rubros_pintados.py"]

MUTANTES = [
    # ── comparar ──
    ("comparar: con dos o más, la primera elegida no es la comparada", JS,
     "cambiarComparacion(E, { vs: r[0], cartera: r.slice(1) });",
     "cambiarComparacion(E, { vs: r[r.length - 1], cartera: r.slice(0, -1) });", PANTALLA),
    ("comparar: sin ninguna elegida no se quita la comparación", JS,
     "  if (!r.length) return cambiarComparacion(E, { vs: null });\n", "  if (!r.length) return;\n", PANTALLA),
    ("comparar: cuenta las marcas sin la comparada", JS,
     "  const total = 1 + extras;", "  const total = extras;", PANTALLA),
    ("comparar: muestra todos los logos y no «+N»", JS,
     "const FOTOS_DE_COMPARADAS = 3;", "const FOTOS_DE_COMPARADAS = 30;", PANTALLA),
    ("comparar: con dos o más dice «promedio del rubro»", JS,
     'extras ? "promedio de tu selección" : "promedio del rubro"', '"promedio del rubro"', PANTALLA),
    ("comparar: el diálogo dice «Comparar» sin marcas elegidas", JS,
     'aplicar.textContent = n === 0 ? "Aplicar" : "Comparar";', 'aplicar.textContent = "Comparar";', PANTALLA),
    ("comparar: el interruptor abre el diálogo en vez de dejar de comparar", JS,
     'e.target.closest(".interruptor") ? cambiarComparacion(E, { vs: null })', 'e.target.closest(".nada") ? cambiarComparacion(E, { vs: null })', PANTALLA),
    ("comparar: «Borrar comparación» no desmarca", JS,
     "    e.elegidas.clear();\n", "", PANTALLA),
    ("comparar: la marca base sigue como opción", JS,
     "!fuera.has(m.brand_id) && !fijas.has(m.brand_id)", "!fuera.has(m.brand_id)", PANTALLA),
    # ── rubros ──
    ("rubros: la lista sale en el orden del servidor y no de la A a la Z", RUBROS,
     "const cats = ((datos && datos.categorias) || []).slice().sort(porNombre);",
     "const cats = ((datos && datos.categorias) || []).slice().reverse();", PANTALLA),
    ("rubros: el buscador no mira las marcas", RUBROS,
     " || f.c.marcas.some((m) => sinTildes(m.nombre).includes(q));", ";", PANTALLA),
    ("rubros: el primer clic ya entra", RUBROS,
     "if (e.detail === 0 || e.target.closest(\".cg-ver\") || marcada === c.category_id)",
     "if (true)", PANTALLA),
    ("desglose: el ranking va de menor a mayor", RUBROS,
     "const con = marcas.filter(tiene).sort((a, b) => b[col.id] - a[col.id] || porNombre(a, b));",
     "const con = marcas.filter(tiene).sort((a, b) => a[col.id] - b[col.id] || porNombre(a, b));", PANTALLA),
    ("desglose: las tres columnas usan la misma dimensión", RUBROS,
     "const rankings = columnas(datos).map((col) => ({ col, filas: rankingDe(c.marcas, col) }));",
     "const rankings = columnas(datos).map((col) => ({ col, filas: rankingDe(c.marcas, columnas(datos)[0]) }));", PANTALLA),
    ("desglose: laurel también al cuarto", RUBROS,
     "if (k <= 3) n.append(laurel());", "if (k <= 4) n.append(laurel());", PANTALLA),
    ("desglose: el resumen da la cifra en vez del puesto", RUBROS,
     'f && f.puesto ? `${f.puesto}º` : "—"', 'f ? cifra(f.v, col.signo) : "—"', PANTALLA),
    # ── vocabulario ──
    ("vocabulario: vuelve «Su categoría»", JS,
     "`Su rubro · ${contar(ranking.length, \"marca\", \"marcas\")}`", "`Su categoría · ${contar(ranking.length, \"marca\", \"marcas\")}`", PANTALLA),
    ("vocabulario: vuelve «Cartera» en la sección", JS,
     'seccion("Tu selección", "Frente a su competencia directa",', 'seccion("Cartera", "Frente a su competencia directa",', PANTALLA),
    ("vocabulario: vuelve el rótulo «Índice · rubro»", JS,
     'seccion("Cómo aparece frente a su rubro", null,', 'seccion(`Índice · ${d.categoria.nombre}`, null,', PANTALLA),
    # ── ficha ──
    ("medidor: la diferencia sin su detalle", JS,
     "    const det = ref.det ? nodo(\"span\", \"dif-det\", ref.det) : null;\n", "    const det = null;\n", PANTALLA),
    ("medidor: el brillo no se apaga con movimiento reducido", CSS,
     "@media (prefers-reduced-motion: reduce) { .ficha .medidor .progreso-brillo { display: none; } }", "", PANTALLA),
    ("franja: el + no acerca", JS,
     "const mas = btn(\"Acercar\", TRAZO.mas, \"cg-mas-zoom\", () => zoomA(Z * FRANJA.pasoDelBoton, centroBoton()));",
     "const mas = btn(\"Acercar\", TRAZO.mas, \"cg-mas-zoom\", () => {});", PANTALLA),
    ("fuentes: la flecha no avanza", JS,
     "    const sig = boton(\"cg-car-flecha\", \"→\", () => mover(1));", "    const sig = boton(\"cg-car-flecha\", \"→\", () => mover(0));", PANTALLA),
    ("robustez: el índice sin su try", JS,
     "  } catch (err) { nodos.indice.replaceChildren(avisoDeError(\"el índice\", err)); }",
     "  } catch (err) { throw err; }", PANTALLA),
    ("cabecera: volver a los rubros visible en la ficha", JS,
     "vc.hidden = r.vista === \"grilla\" || r.vista === \"categoria\" || r.vista === \"marca\";",
     "vc.hidden = r.vista === \"grilla\" || r.vista === \"categoria\";", PANTALLA),
    ("ficha: «Volver al rubro» lleva a la lista", JS,
     "  volver.onclick = () => verCategoria(d.category_id);\n  arriba.append(volver);", "  volver.onclick = () => verGrilla(null);\n  arriba.append(volver);", PANTALLA),
]


def _correr(tests):
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rA", *tests],
        cwd=RAIZ, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(RAIZ), "PYTHONDONTWRITEBYTECODE": "1", "PANEL_PINTURA": "exigir", "PANEL_RUBROS": "exigir"})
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
