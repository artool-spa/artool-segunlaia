"""Mutación de la ficha de marca: marcadores de promedio, radar y barras.

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_ficha_pantalla.py
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_ficha_pantalla.py --solo 7

Aplica cada mutante sobre el archivo real, corre `test_ficha_pintada.py` y
`test_arana_pintada.py` (navegador real; ~1 min por mutante), y restaura el archivo SIEMPRE (también ante
Ctrl-C). Reporta muertos y vivos, y tests VISTOS FALLAR contra NACIDOS
VERDES. `--solo 3,7,9` corre solo esos mutantes (la base, una vez); `--contar` (o `--seco`)
solo comprueba que todos aplican, sin escribir nada.

**`--solo ID` sirve para confirmar que un vivo se aplicó.** Imprime cuántas
veces aparece el texto mutado en el archivo mientras el mutante está puesto
(tiene que ser > 0) y si el archivo cambió. Un «vivo» con 0 veces no es un
sobreviviente: es un mutante que no llegó a aplicarse.

Un mutante cuyo texto original no aparece EXACTAMENTE una vez no se aplica y
aborta la corrida. No es un test de la suite: modifica el árbol.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
P = "segunlaia/api/panel/"
VIS, APP, MAIN = P + "vistas.py", P + "app.py", P + "__main__.py"
JS, CSS = P + "static/app.js", P + "static/styles.css"
TESTS = ["tests/api/panel/test_ficha_pintada.py",
         "tests/api/panel/test_arana_pintada.py",
         "tests/api/panel/test_confiabilidad.py",
         "tests/api/panel/test_front_ejecutado.py"]
#: `MUTACION_TESTS="ruta1 ruta2"` acota la corrida (los mutantes de la zona
#: cualitativa los matan los tests de `test_front_ejecutado.py`, sin navegador).
if os.environ.get("MUTACION_TESTS"):
    TESTS = os.environ["MUTACION_TESTS"].split()

# (nombre, archivo, texto original, texto mutado). El ID es el número (1…).
# Reparados, no retirados: el marcador del promedio y los anillos de la
# franja mutan su punto de movimiento; el orden de las series del radar, su
# tabla y su leyenda, las barras (leyenda y ayuda) y el índice del grupo
# apuntan al código de hoy (comparación, rótulo del promedio, fuentes una
# vez por ficha). La cifra de la leyenda de series, que solo existe
# comparando, la muta `mutacion_comparador.py`. «css: las tablas anchas desbordan la
# página» sobrevive, y ya sobrevivía en `939f89f`: es un hueco de los tests.
MUTANTES = [
    # La raya del promedio se pinta en su punto de movimiento (`enMovimiento`): ahí se muta.
    ("reloj: la raya cae en el valor de la marca y no en el del promedio", JS,
     "      const a = angulo(fraccion(x, signo));\n      const [x0, y0] = enArco(MED.r - MED.grosor / 2 - 3, a)",
     "      const a = angulo(fraccion(v, signo));\n      const [x0, y0] = enArco(MED.r - MED.grosor / 2 - 3, a)"),
    ("reloj: la raya no entra al arco", JS,
     "enArco(MED.r - MED.grosor / 2 - 3, a)",
     "enArco(MED.r - MED.grosor / 2 + 3, a)"),
    ("reloj: sin raya de promedio", JS,
     "  if (conProm) {\n    const halo",
     "  if (false) {\n    const halo"),
    ('reloj: el tooltip de la raya no dice la cifra', JS,
     'conAyuda(raya, textoPromedio(prom.puntaje, signo, rotuloDe(prom)))',
     'conAyuda(raya, rotuloDe(prom))'),
    ("datos: la Recomendación toma el promedio de la Confiabilidad", JS,
     "rec: dimensionConSigno(d.recomendacion, prom.recomendacion),",
     "rec: dimensionConSigno(d.recomendacion, prom.confiabilidad),"),
    ("datos: la Visibilidad toma el promedio de la Confiabilidad", JS,
     "promedio: promedioDeFicha(prom.visibilidad),",
     "promedio: promedioDeFicha(prom.confiabilidad),"),
    ('radar: la serie de referencia se pinta después de la de la marca', JS,
     '  pintarSeriesDelRadar(svg, [\n    detras ? { valores: detras.superficies.map((s) => s.puntaje), clase: "arana-tenue", cuadrado: true } : null,\n    comparada ? { valores: comparada.superficies.map((s) => s.puntaje), clase: "arana-comparada", cuadrado: true } : null,\n    { valores: ejes.map((e) => e.valor), clase: "arana-propia", cuadrado: false,\n      titulos: ejes.map((e) => (e.noAparecio ? "No apareció en ninguna respuesta de esta plataforma." : null)) },\n',
     '  pintarSeriesDelRadar(svg, [\n    comparada ? { valores: comparada.superficies.map((s) => s.puntaje), clase: "arana-comparada", cuadrado: true } : null,\n    { valores: ejes.map((e) => e.valor), clase: "arana-propia", cuadrado: false,\n      titulos: ejes.map((e) => (e.noAparecio ? "No apareció en ninguna respuesta de esta plataforma." : null)) },\n    detras ? { valores: detras.superficies.map((s) => s.puntaje), clase: "arana-tenue", cuadrado: true } : null,\n'),
    ("radar: el promedio de cada plataforma se corre un eje", JS,
     "superficies: ejes.map((e) => ({ puntaje: porId[e.id] })) } : null;",
     "superficies: ejes.map((e, i) => ({ puntaje: porId[ejes[(i + 1) % ejes.length].id] })) } : null;"),
    ('radar: la tabla no trae la columna del promedio', JS,
     'pie.append(tablaDeArana(ejes, { nombre: nombreMarca }, detras, comparada));',
     'pie.append(tablaDeArana(ejes, { nombre: nombreMarca }, null, comparada));'),
    ('radar: la leyenda no nombra al promedio', JS,
     '  if (detras) ley.append(entrada("arana-tenue", true, detras.nombre));',
     '  if (false) ley.append(entrada("arana-tenue", true, detras.nombre));'),
    ("radar: el promedio de una categoría de una sola marca se dibuja", JS,
     "  if (p.marcas !== null && p.marcas !== undefined && p.marcas < 2) return null;",
     "  if (false) return null;"),
    ("barras: sin marca de promedio en la barra", JS,
     "    if (prom !== null && prom !== undefined) {\n      const m = nodo(",
     "    if (false) {\n      const m = nodo("),
    ('barras: sin leyenda de la marca', JS,
     '    hay ? nodo("p", "f-ley-prom", muestraDeMarcaEnBarra(), nodo("span", null, `${rotuloDe(promedio)} en cada plataforma`)) : null, globo);',
     '    null, globo);'),
    ('barras: el globo de la fila dice el valor de la marca y no el del promedio', JS,
     '      if (!nada(p)) filas.push(linea(nodo("i", "ag-prom"), rotuloDe(promedio), p, false));',
     '      if (!nada(p)) filas.push(linea(nodo("i", "ag-prom"), rotuloDe(promedio), s.puntaje, false));'),
    ('barras: el globo de la fila no dice el promedio', JS,
     '      if (!nada(p)) filas.push(linea(nodo("i", "ag-prom"), rotuloDe(promedio), p, false));', ''),
    ("recomendación: el aviso no dice En preparación", JS,
     "nodo(\"div\", \"en-preparacion\", nodo(\"b\", null, \"En preparación\"),",
     "nodo(\"div\", \"en-preparacion\", nodo(\"b\", null, \"Sin datos\"),"),
    ("recomendación: sin publicar se dibuja un reloj igual", JS,
     "  if (!c) return null;\n  return {\n    sin_dato: !!c.sin_dato,",
     "  if (!c) return { sin_dato: true, puntaje: null, texto: \"—\", superficies: [], promedio: null };\n  return {\n    sin_dato: !!c.sin_dato,"),
    ("recomendación: no se dibuja el conteo de menciones", JS,
     "    conteoDeMenciones(x.conteo),\n",
     "    null,\n"),
    ("recomendación: las pendientes salen aunque no haya", JS,
     "c.pendientes > 0 ? nodo(",
     "true ? nodo("),
    ('franja: los anillos no están en proporción a su puntaje', JS,
     '(n, v) => n.setAttribute("cx", sx(v)));',
     '(n, v) => n.setAttribute("cx", sx(v) + 3));'),
    ("franja: la marca de la ficha no se destaca", JS,
     "  if (yo) {\n    const p = svgEl(\"circle\", { cx: sx(yo.puntaje)",
     "  if (false) {\n    const p = svgEl(\"circle\", { cx: sx(yo.puntaje)"),
    ('franja: la marca de la ficha también va como anillo', JS,
     '  const otras = ranking.filter((f) => f.id !== bid && f.id !== vs);',
     '  const otras = ranking.filter((f) => f.id !== vs);'),
    ("reloj: el rótulo del promedio dice «Categoría» y no su nombre", JS,
     '  CATEGORIA_DE_LA_FICHA = (d.categoria && d.categoria.nombre) || null;',
     '  CATEGORIA_DE_LA_FICHA = null;'),
    ("reloj: el rótulo del promedio sin la cifra", JS,
     'svgEl("tspan", null, "prom-etq-v", signo ? conSigno(prom.puntaje) : fmt(prom.puntaje))]',
     'svgEl("tspan", null, "prom-etq-v", "")]'),
    ("reloj: la leyenda no lleva la raya", JS,
     '  s.append(svgEl("line", { x1: L / 2, y1: 1, x2: L / 2, y2: L - 1 }, "cuna prom-raya"));\n',
     ''),
    ("reloj: las puntas redondas pasan del valor", JS,
     "  if (a1 - a0 >= 2 * p) return { d: trazo(r, a0 + p, a1 - p), ini: a0 + p, fin: a1 - p };",
     "  if (a1 - a0 >= 2 * p) return { d: trazo(r, a0, a1), ini: a0 + p, fin: a1 - p };"),
    ("reloj: la cifra central sin pts", JS,
     '  const fila = nodo("span", "n-fila", cifra, sinDato ? null : nodo("span", "unidad", "pts"));',
     '  const fila = nodo("span", "n-fila", cifra, null);'),
    ("reloj: la diferencia con el signo al revés", JS,
     "    const d = difVisible(v, ref.valor);",
     "    const d = difVisible(ref.valor, v);"),
    ("reloj: sin la diferencia con el promedio", JS,
     "  if (!sinDato && ref) {",
     "  if (false) {"),
    ("tarjetas: vuelve la presencia a Visibilidad", JS,
     '      puestoDeFicha(x.posicion),\n      franjaDeFicha(x.ranking, bid, false, cmp, "vis"),',
     '      puestoDeFicha(x.posicion),\n      nodo("p", null, `Presencia ${pct(x.presencia)}`),\n      franjaDeFicha(x.ranking, bid, false, cmp, "vis"),'),
    ("tarjetas: vuelve el enlace al detalle de respuestas", JS,
     '      aranaDeFicha(x, d.nombre, d, otra),\n',
     '      aranaDeFicha(x, d.nombre, d, otra),\n      detalleDeRespuestas(d),\n'),
    ("ayuda: un puesto vale otros puntos", JS,
     '["2.ª", 80]', '["2.ª", 75]'),
    ("ayuda: vuelve la ayuda vieja de Visibilidad", JS,
     "      ayudaDeVisibilidad(),", '      ayudaDe("Cada respuesta da más puntos mientras más arriba aparece la marca. La presencia es el porcentaje de respuestas."),'),
    ("franja: la rueda sola acerca", JS,
     "    if (!e.ctrlKey && !e.metaKey) return;", "    if (false) return;"),
    ("franja: el doble clic no repone el zoom", JS,
     "if (window.matchMedia && window.matchMedia(\"(hover: hover) and (pointer: fine)\").matches) reponer(); });",
     "void 0; });"),
    ("franja: el globo no sugiere el zoom", JS,
     "      if (cerca.length > 2) globo.append(", "      if (false) globo.append("),
    ("franja: el rótulo no sigue a su círculo", JS,
     '      n.setAttribute("x", dos(x));\n      n.setAttribute("text-anchor", r.ancla || anclaDe(x));',
     '      n.setAttribute("x", dos(x + 9));\n      n.setAttribute("text-anchor", r.ancla || anclaDe(x));'),
    ("franja: la leyenda dice «esta marca»", JS,
     'el punto de color es ${yo ? yo.nombre : "esta marca"}.', "el punto de color es esta marca."),
    ("radar: el globo no dice el promedio", JS,
     "      if (detras) filas.push(fila(", "      if (false) filas.push(fila("),
    ("radar: el globo deja pasar un null", JS,
     '        e.noAparecio ? nodo("div", "fg-nota", "No apareció en ninguna respuesta de esta plataforma.") : null].filter(Boolean));',
     '        e.noAparecio ? nodo("div", "fg-nota", "No apareció en ninguna respuesta de esta plataforma.") : null]);'),
    ("radar: la muestra de la leyenda vuelve a ser cuadrada", JS,
     "  const m = ARANA.muestra, L = 2 * m;", "  const m = ARANA.muestra, L = m;"),
    ("fuentes: vuelve el orden viejo de la sección", JS,
     '  const raiz = cab([nodo("div", "cg-fuentes-din", porTipo, lleva, porPlataforma), oficiales]);',
     '  const raiz = cab([nodo("div", "cg-fuentes-din", porTipo, porPlataforma, lleva), oficiales]);'),
    ("fuentes: el filtro no filtra los sitios", JS,
     "  const sitiosDe = () => (filtro", "  const sitiosDe = () => (false"),
    ("fuentes: el filtro no reordena las plataformas", JS,
     '    const clave = filtro || "corp_propia";', '    const clave = "corp_propia";'),
    ("fuentes: el segundo clic no quita el filtro", JS,
     "    filtro = filtro === id ? null : id;", "    filtro = id;"),
    ("radar: la escala no deja holgura", JS,
     "ESCALAS_DEL_RADAR.find((c) => c >= m * 1.1)",
     "ESCALAS_DEL_RADAR.find((c) => c >= m)"),
    ("radar: la escala nunca se ajusta", JS,
     "  return ESCALAS_DEL_RADAR.find((c) => c >= m * 1.1) || 100;",
     "  return 100;"),
    ("radar: los anillos se rotulan con el valor de la escala completa", JS,
     "fmt(valor, 0)));",
     "fmt((valor / escala) * 100, 0)));"),
    ("radar: los vértices ignoran la escala ajustada", JS,
     "(v === null || v === undefined ? 0 : v) / max));",
     "(v === null || v === undefined ? 0 : v) / 100));"),
    ("radar: no se avisa que la escala se ajustó", JS,
     "  if (escala !== 100) {\n    caja.append(",
     "  if (false) {\n    caja.append("),
    ('grupo: el índice del grupo vuelve a la ficha de una marca con categoría propia', JS,
     '    nodos.fuentes.replaceChildren(E.fuentes);\n',
     '    nodos.fuentes.replaceChildren(...(d.grupo ? [bloqueDeGrupo(d.grupo)] : []), E.fuentes);\n'),
    ("categoría: una categoría que no está en la grilla vuelve a dar enlace roto", JS,
     "  return verCategoriaSinTarjeta(cid);\n}",
     "  return verGrilla(cid);\n}"),
    ("categoría: la ficha sin tarjeta no lista las marcas", JS,
     "  d.bandas.forEach((b) => b.marcas.forEach((m) => barras.append(filaMarca(m))));\n  t.append(barras);\n  v.replaceChildren(t);",
     "  t.append(barras);\n  v.replaceChildren(t);"),
    ("cualitativa: la zona no se pide al servidor", JS,
     "    return await pedir(`/api/marca/${encodeURIComponent(bid)}/cualitativa` +\n      (cat ? `?categoria=${encodeURIComponent(cat)}` : \"\"));",
     "    return null;"),
    ("cualitativa: el modal no pide las menciones de la marca de la ficha", JS,
     "      (MARCA_DE_LA_FICHA ? `?marca=${encodeURIComponent(MARCA_DE_LA_FICHA)}` : \"\"));",
     "      \"\");"),
    ("cualitativa: el tema se escribe con el identificador y no con el nombre del servidor", JS,
     "const nombreDeTema = (x) => mayuscula(x.tema_nombre || x.tema_libre || x.tema);",
     "const nombreDeTema = (x) => mayuscula(x.tema);"),
    ("cualitativa: las plataformas se muestran con su identificador", JS,
     "const nomSup = (id) => (CUALI.nombres_de_superficie || {})[id] || id;",
     "const nomSup = (id) => id;"),
    ("cualitativa: la zona privada se dibuja aunque no llegue (invitado)", JS,
     "  if (datos.privada) {\n    out.push(conAtributo(",
     "  if (datos.privada || datos.publica) {\n    out.push(conAtributo("),
    ("cualitativa: la ficha según las IA vuelve debajo del separador", JS,
     "seccionAtributos(datos.publica), seccionFicha(datos.publica));",
     "seccionAtributos(datos.publica));"),
    ("cualitativa: la ficha según las IA solo se dibuja con la zona privada", JS,
     "seccionAtributos(datos.publica), seccionFicha(datos.publica));",
     "seccionAtributos(datos.publica), datos.privada ? seccionFicha(datos.publica) : null);"),
    ("cualitativa: la columna vacía ignora el texto del servidor", JS,
     'vacio(textoVacio || "Las IA no coinciden en ninguno.")',
     'vacio("Las IA no coinciden en ninguno.")'),
    ("cualitativa: los defectos vacíos dicen el texto de las fortalezas", JS,
     'bloque("Defectos", def, ["defecto", "defectos"], vacios.defectos)',
     'bloque("Defectos", def, ["defecto", "defectos"], vacios.fortalezas)'),
    ("cualitativa: la columna con filas no se dibuja", JS,
     "  const bloque = (t, ys, nombre, textoVacio) => (ys.length\n",
     "  const bloque = (t, ys, nombre, textoVacio) => (false\n"),
    ("cualitativa: las pestañas llevan el identificador del perfil", JS,
     "const b = nodo(\"button\", null, nomPerfil(k));",
     "const b = nodo(\"button\", null, k);"),
    ("css: las tablas anchas desbordan la página", CSS,
     ".ficha .tbl-wrap { overflow-x: auto; }",
     ".ficha .tbl-wrap { overflow-x: visible; }"),
    ("logo: se ignora la url que manda el servidor", JS,
     "    direccion: aBase(logo.url || `/static/logos/${encodeURIComponent(logo.archivo)}`),",
     "    direccion: aBase(`/static/logos/${encodeURIComponent(logo.archivo)}`),"),
    ("franja del rótulo: vuelve su elemento a la pantalla", P + "static/index.html",
     "<div id=\"globo\" class=\"globo\" role=\"tooltip\" hidden></div>",
     "<div id=\"globo\" class=\"globo\" role=\"tooltip\" hidden></div>\n<div class=\"rotulo\" id=\"rotulo\" role=\"note\"></div>"),
    ("episodios: la clave del grupo vuelve a ser «del grupo» y el servidor manda del_grupo", JS,
     'directa: "Directa", del_grupo: "Del grupo", indeterminada: "Sin precisar"',
     'directa: "Directa", "del grupo": "Del grupo", indeterminada: "Sin precisar"'),
    ("episodios: la atribución indeterminada pierde su etiqueta", JS,
     'directa: "Directa", del_grupo: "Del grupo", indeterminada: "Sin precisar"',
     'directa: "Directa", del_grupo: "Del grupo"'),
    ("episodios: la atribución directa pierde su etiqueta", JS,
     'directa: "Directa", del_grupo: "Del grupo", indeterminada: "Sin precisar"',
     'del_grupo: "Del grupo", indeterminada: "Sin precisar"'),
    ("episodios: «no corresponde» pierde su etiqueta", JS,
     ', no_corresponde: "No corresponde" };', ' };'),
    ("episodios: «no corresponde» no va al final", JS,
     ".sort((a, b) => (noCorr(a) - noCorr(b)) || (a.atenuado - b.atenuado)",
     ".sort((a, b) => (a.atenuado - b.atenuado)"),
    ("ocultos: el aviso no se pinta", JS,
     '  return o && o.texto ? nodo("p", "nota-ocultos", o.texto) : null;',
     '  return null;'),
    ("ocultos: la pantalla no guarda el aviso del servidor", JS,
     ", ocultos: datos.ocultos || {} };", ", ocultos: {} };"),
    ("ocultos: el aviso de episodios va en otra sección", JS,
     '    notaOcultos("episodios"));', '    notaOcultos("quejas"));'),
    ("ocultos: el aviso de atributos no se pinta", JS,
     '    notaOcultos("atributos_y_defectos"));', '    null);'),
]


def _correr(tests) -> tuple[int, set[str], set[str]]:
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "-rA", *tests],
        cwd=RAIZ, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(RAIZ),
             "PYTHONDONTWRITEBYTECODE": "1", "PANEL_DIMENSION_VIVA": "",
             # Sin credenciales: ningún test sale a BigQuery.
             "GOOGLE_APPLICATION_CREDENTIALS": "/nonexistente",
             "PANEL_PINTURA": "exigir"})
    salida = r.stdout + r.stderr
    fallados = set(re.findall(r"^(?:FAILED|ERROR) (\S+)", salida, re.M))
    pasados = set(re.findall(r"^PASSED (\S+)", salida, re.M))
    return r.returncode, fallados, pasados


def main(argv: list[str]) -> int:
    solo = None
    if "--solo" in argv:
        solo = {int(x) for x in argv[argv.index("--solo") + 1].split(",")}
        if not all(1 <= i <= len(MUTANTES) for i in solo):
            print(f"ID fuera de rango (1…{len(MUTANTES)})")
            return 2
    for nombre, archivo, original, _ in MUTANTES:
        n = (RAIZ / archivo).read_text(encoding="utf-8").count(original)
        if n != 1:
            print(f"!! {nombre}: el texto a mutar aparece {n} veces")
            return 2
    if "--contar" in argv or "--seco" in argv:
        print(f"{len(MUTANTES)} mutantes, todos con su texto único. No se escribió nada.")
        return 0
    codigo, fallados, todos = _correr(TESTS)
    if codigo != 0:
        print("La suite de base no está verde; no se muta sobre rojo:")
        print("\n".join(sorted(fallados)))
        return 2
    if not os.environ.get("MUTACION_TESTS") and not any("pintada" in t for t in todos):
        print("!! los tests de pintura no corrieron (¿falta node o Chrome?)")
        return 2
    vistos_fallar: set[str] = set()
    vivos, muertos = [], []
    for i, (nombre, archivo, original, mutado) in enumerate(MUTANTES, 1):
        if solo is not None and i not in solo:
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
            vistos_fallar |= fallados
            print(f"muerto  [{i}] {nombre}  ({len(fallados)} tests en rojo)")
        else:
            vivos.append(nombre)
            print(f"VIVO    [{i}] {nombre}")
    if solo is not None:
        return 1 if vivos else 0
    nacidos_verdes = sorted(todos - vistos_fallar)
    print(f"\nmutantes: {len(muertos)} muertos de {len(MUTANTES)}; "
          f"vivos: {len(vivos)}")
    print(f"tests: {len(todos)} en total; vistos fallar "
          f"{len(todos & vistos_fallar)}; nacidos verdes {len(nacidos_verdes)}")
    for t in nacidos_verdes:
        print(f"  nacido verde: {t}")
    return 1 if vivos else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
