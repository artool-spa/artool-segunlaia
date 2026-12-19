"""Mutación de «Fuentes citadas» (orígenes de las citas de una marca, C17).

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_origenes.py          # corre todo
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_origenes.py --seco   # solo cuenta cuántos se aplican
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_origenes.py --solo 7

Muta en sitio `origenes.py`, el método de la consulta en `store.py`, la ruta en
`app.py`, `jerarquia.py` (`del_grupo`), el arranque en `__main__.py` y la sección de `static/app.js`; corre
`test_origenes.py` y restaura cada archivo SIEMPRE. Corre en serie y en primer
plano: no lo lances junto a nada que lea esos archivos.

Informa por separado: APLICADOS (el texto cambió y se corrieron los tests),
MUERTOS (algún test falló), SOBREVIVIENTES (ninguno falló) y «APLICADO 0 VECES»
(el texto a mutar no está exactamente una vez: es un hueco del arnés, no un
muerto). Sale con 1 si hay sobrevivientes o mutantes aplicados 0 veces.
`--solo ID` imprime cuántas veces quedó el texto mutado.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
P = "segunlaia/api/panel/"
ORI, STO, APP, MAIN = P + "origenes.py", P + "store.py", P + "app.py", P + "__main__.py"
JS = P + "static/app.js"
JER = P + "jerarquia.py"
TESTS = ["tests/api/panel/test_origenes.py"]

# Reparados, no retirados: «la ficha no incluye la sección» muta dónde
# `pintarFichaComparada` pone las fuentes (una vez por ficha); «una
# respuesta tardía pisa a la nueva» muta juntas sus dos compuertas; «la
# tabla no se pliega» lleva el `soloDeLaMarca` de hoy. Ninguno se retiró.
MUTANTES = [
    ("la etiqueta de Gremios cambia", ORI, '(cf.GREMIOS, "Gremios y asociaciones",', '(cf.GREMIOS, "Gremios",'),
    ("Gremios se presenta antes de gobierno", ORI,
     '    (cf.GOBIERNO, "Reguladores y gobierno",\n     "Organismos públicos, reguladores y sitios del Estado."),\n    (cf.GREMIOS, "Gremios y asociaciones",\n     "Cámaras de comercio, federaciones gremiales, asociaciones de empresas "\n     "y organizaciones de consumidores."),\n', '    (cf.GREMIOS, "Gremios y asociaciones",\n     "Cámaras de comercio, federaciones gremiales, asociaciones de empresas "\n     "y organizaciones de consumidores."),\n    (cf.GOBIERNO, "Reguladores y gobierno",\n     "Organismos públicos, reguladores y sitios del Estado."),\n'),
    ("la etiqueta de Otras fuentes cambia", ORI, '(cf.SIN_CLASIFICAR, "Otras fuentes",', '(cf.SIN_CLASIFICAR, "Otras",'),
    ("el detalle de propias no usa el host de una cita sin URL", ORI,
     'documentos if dueña == brand_id else del_grupo,\n                                       host=f.get("dominio_real"))',
     'documentos if dueña == brand_id else del_grupo)'),
    # ── sitios que no se comparten con el grupo (uchile.cl no es del hospital) ──
    ("el detalle de propias usa lo del grupo sin filtrar", ORI,
     "documentos if dueña == brand_id else del_grupo,", "documentos,"),
    ("los registrados del grupo incluyen los sitios sin grupo", ORI,
     "or (d.get(\"brand_id\") in grupo and cf.vale_para_el_grupo(d)))",
     "or d.get(\"brand_id\") in grupo)"),
    ("del grupo cuenta los sitios sin grupo", ORI,
     "oficiales_de(a, para_el_grupo)", "oficiales_de(a, documentos)"),
    ("oficiales por marca del grupo cuenta los sitios sin grupo", ORI,
     "ofi = oficiales_de(otra, del_grupo)", "ofi = oficiales_de(otra, documentos)"),
    # ── la copia de los sitios y cuentas oficiales ──
    ("el plazo de la copia pasa a 60 s", ORI, "SEGUNDOS_DE_CACHE = 600", "SEGUNDOS_DE_CACHE = 60"),
    ("la copia vence un instante tarde", ORI,
     "self._reloj() - self._desde < self._segundos", "self._reloj() - self._desde <= self._segundos"),
    ("la copia nunca vence", ORI,
     "self._reloj() - self._desde < self._segundos", "True"),
    ("la copia no recuerda cuándo se leyó", ORI,
     "self._copia = self._cargar()\n                    self._desde = self._reloj()",
     "self._copia = self._cargar()"),
    ("si falla la lectura no se usa la copia vieja", ORI,
     "                    if self._copia is None:\n                        raise", "                    if True:\n                        raise"),
    ("la copia se entrega sin duplicar", ORI,
     "return list(self._copia or [])", "return self._copia or []"),
    ("la lectura no usa candado", ORI, "        with self._candado:\n            vigente", "        if True:\n            vigente"),
    ("se leen todos los tipos de documento", ORI,
     'and d.get("tipo") in (TIPO_SITIO, TIPO_RED)', "and True"),
    ("se leen documentos sin marca", ORI, 'if isinstance(d.get("brand_id"), str) and d.get("tipo")', 'if d.get("tipo")'),
    ("se leen documentos sin clave", ORI,
     'and isinstance(d.get("clave"), str) and d["clave"]:', ":"),
    ("se lee otra colección", ORI, 'cliente.collection(coleccion).stream()', 'cliente.collection("otra").stream()'),
    # ── cuántos sitios y cuentas tiene la marca ──
    ("los sitios se cuentan como cuentas", ORI,
     'if d.get("tipo") == TIPO_SITIO:\n            out["sitios"] += 1',
     'if d.get("tipo") == TIPO_RED:\n            out["sitios"] += 1'),
    ("se cuentan los de otras marcas", ORI,
     'if d.get("brand_id") != brand_id:\n            continue\n', ""),
    ("sin registrar al revés", ORI,
     '"sin_registrar": not hay_registro,', '"sin_registrar": hay_registro,'),
    ("el aviso sale siempre", ORI,
     '"aviso": None if hay_registro else TEXTO_SIN_OFICIALES,', '"aviso": TEXTO_SIN_OFICIALES,'),
    # ── la clasificación y las cifras ──
    ("se cuentan filas y no citas", ORI, 'n = int(f.get("citas") or 0)', "n = 1"),
    ("la marca de la ficha no llega a la regla", ORI,
     'f.get("url_final"), brand_id, dominio=', 'f.get("url_final"), None, dominio='),
    ("grupo: la ficha no hereda de sus ancestros", ORI, "cf.regla_de_oficiales(documentos, {brand_id: tuple(grupo)})", "cf.regla_de_oficiales(documentos)"),
    ("grupo: la herencia va con la marca equivocada", ORI, "{brand_id: tuple(grupo)}", "{'x': tuple(grupo)}"),
    ("grupo: la ruta no pasa los ancestros", ORI, "getattr(store, \"run_id\", None), grupo, nombre_de)", "getattr(store, \"run_id\", None), (), nombre_de)"),
    ("grupo: el grupo sin jerarquía se inventa", ORI, "jerarquia.del_grupo(brand_id) if jerarquia is not None else ()", "jerarquia.del_grupo(brand_id) if jerarquia is not None else (\"madre\",)"),
    ("grupo: el aviso ignora lo del grupo", ORI, "                    + del_grupo[\"sitios\"] + del_grupo[\"cuentas\"]) > 0", "                    ) > 0"),
    ("grupo: del_grupo cuenta solo sitios", ORI, "            del_grupo[k] += n", "            del_grupo[\"sitios\"] += n if k == \"sitios\" else 0"),
    ("grupo: del_grupo no suma, pisa", ORI, "            del_grupo[k] += n", "            del_grupo[k] = n"),
    ("grupo: del_grupo cuenta los propios también", ORI, "    for a in grupo:\n        for k", "    for a in (brand_id, *grupo):\n        for k"),
    ("grupo: la ruta no pasa la jerarquía", APP, "origenes_o_error(brand_id, store, oficiales, jer)", "origenes_o_error(brand_id, store, oficiales)"),
    ("grupo: el grupo es solo la madre", ORI, "    grupo = jerarquia.del_grupo(brand_id)", "    grupo = jerarquia.del_grupo(brand_id)[:1]"),
    ("grupo: del_grupo incluye la propia marca", JER, "        grupo.discard(brand_id)\n", ""),
    ("grupo: del_grupo sin las hijas directas", JER, "grupo = set(self._hijas.get(brand_id, ()))", "grupo = set()"),
    ("grupo: del_grupo sin la madre directa", JER, "            grupo.add(b.marca_madre)\n", ""),
    ("grupo: del_grupo sin las hermanas", JER, "            grupo.update(self._hijas.get(b.marca_madre, ()))\n", ""),
    ("grupo: del_grupo suma a la abuela", JER, "            grupo.add(b.marca_madre)\n", "            grupo.add(b.marca_madre)\n            grupo.update(filter(None, (self._por_id[b.marca_madre].marca_madre,)))\n"),
    ("grupo: del_grupo suma a las nietas", JER, "grupo = set(self._hijas.get(brand_id, ()))", "grupo = set(scoring_grupos.descendientes(brand_id, self._hijas))"),
    ("grupo: del_grupo suma a las primas", JER, "            grupo.update(self._hijas.get(b.marca_madre, ()))\n", "            grupo.update(self._hijas.get(b.marca_madre, ()))\n            grupo.update(self._hijas.get(self._por_id[b.marca_madre].marca_madre, ()))\n"),
    ("grupo: del_grupo de una desconocida se inventa", JER, "        if b is None:\n            return ()", "        if b is None:\n            return (\"x\",)"),
    ("grupo: del_grupo en orden inverso", JER, "return tuple(sorted(grupo))", "return tuple(sorted(grupo, reverse=True))"),
    ("se clasifica sin la regla de oficiales", ORI, "reglas_previas=[regla])\n        por_cat[cat] += n", "reglas_previas=[])\n        por_cat[cat] += n"),
    ("el porcentaje sin decimal", ORI, "round(100 * parte / total, 1)", "round(100 * parte / total)"),
    ("el porcentaje con punto decimal", ORI, '.replace(".", ",") + " %"', ' + " %"'),
    ("los miles sin punto", ORI, 'f"{n:,}".replace(",", ".")', 'f"{n:,}"'),
    ("una cita en plural", ORI, "return singular if n == 1 else plural", "return singular if n == 0 else plural"),
    ("hay datos con cero citas", ORI, '"hay_datos": total > 0,', '"hay_datos": total >= 0,'),
    ("las superficies van por nombre y no por citas", ORI,
     "key=lambda x: (-x[1], x[0])", "key=lambda x: (x[1], x[0])"),
    ("la superficie sale con el identificador", ORI,
     'vocabulario.nombre_de_plataforma(p) or p', "p"),
    ("el total no suma la categoría de terceros", ORI,
     "total = sum(por_cat.values())", "total = sum(v for k, v in por_cat.items() if k != 'corp_terceros')"),
    ("propias se presenta con el nombre de terceros", ORI,
     '"Fuentes corporativas propias"', '"Fuentes corporativas de terceros"'),
    ("las redes no oficiales con jerga", ORI,
     '"Redes sociales, foros y reseñas"', '"RRSS / Foros / UGC"'),
    ("el alcance no dice de qué preguntas son", ORI,
     "Cuentan solo las fuentes que citan las respuestas a preguntas sobre esta ", "Cuentan las fuentes que citan las respuestas a preguntas de esta "),
    ("el texto del total sin la unidad", ORI,
     '"texto": f"{_numero(total)} {_plural(total, \'cita\', \'citas\')} en las respuestas "',
     '"texto": f"{_numero(total)} en las respuestas "'),
    # ── los errores ──
    ("sin copia de C16 no es 404", ORI,
     'raise ApiError("not_found", TEXTO_NO_DISPONIBLE)', 'raise ApiError("internal", TEXTO_NO_DISPONIBLE)'),
    ("el fallo de Firestore no es 500", ORI,
     'raise ApiError("internal", TEXTO_NO_DISPONIBLE) from None', 'raise ApiError("not_found", TEXTO_NO_DISPONIBLE) from None'),
    ("el fallo de Firestore muestra su texto", ORI,
     "    except LecturaDeOficialesFallida:\n        raise ApiError(\"internal\", TEXTO_NO_DISPONIBLE) from None",
     "    except LecturaDeOficialesFallida as e:\n        raise ApiError(\"internal\", str(e)) from None"),
    ("la corrida no viaja", ORI, 'getattr(store, "run_id", None), grupo, nombre_de)', "None, grupo, nombre_de)"),
    # ── la consulta ──
    ("la consulta mira preguntas de categoría", STO, "AND f.level = 'brand'", "AND f.level = 'category'"),
    ("la consulta no filtra el nivel", STO, "AND f.level = 'brand'", "AND f.level IS NOT NULL"),
    ("la consulta no filtra la marca", STO, "\n          AND f.brand_id = @brand_id", ""),
    ("la consulta no filtra la corrida", STO, "WHERE f.run_id = @run_id AND f.level", "WHERE f.level"),
    ("la consulta lee las respuestas crudas", STO, "FROM `{TABLA_FUENTES}` f\n        WHERE f.run_id", "FROM `{TABLA_RESPUESTAS}` f\n        WHERE f.run_id"),
    ("la consulta cuenta una fila por URL", STO, "COUNT(*) AS citas", "COUNT(DISTINCT f.url_final) AS citas"),
    ("la consulta no agrupa por superficie", STO, "GROUP BY 1, 2, 3\n        ORDER BY citas DESC", "GROUP BY 2, 3\n        ORDER BY citas DESC"),
    ("las citas no se guardan en memoria", STO,
     "            if self._vigente(self._citas.get(brand_id)):\n                return self._citas[brand_id][1]\n", ""),
    ("la copia de citas no tiene tope", STO,
     "if len(self._citas) >= MARCAS_EN_CACHE_DE_CITAS:", "if False:"),
    ("el tope de la copia de citas es estricto", STO,
     "if len(self._citas) >= MARCAS_EN_CACHE_DE_CITAS:", "if len(self._citas) > MARCAS_EN_CACHE_DE_CITAS:"),
    ("el store estático entrega su propia lista", STO,
     'return list(self._d.get("citas", {}).get(brand_id, []))', 'return self._d.get("citas", {}).get(brand_id, [])'),
    # ── la ruta y el arranque ──
    ("la ruta no pasa la copia de C16", APP, "origenes_mod.origenes_o_error(brand_id, store, oficiales, jer)",
     "origenes_mod.origenes_o_error(brand_id, store, None, jer)"),
    ("la ruta usa el store de Confiabilidad", APP, "origenes_mod.origenes_o_error(brand_id, store, oficiales, jer)",
     "origenes_mod.origenes_o_error(brand_id, store_confiabilidad, oficiales, jer)"),
    ("el arranque no conecta la copia de C16", MAIN, "oficiales=_oficiales_del_entorno(os.environ, cliente=firestore_cli),", "oficiales=None,"),
    ("el arranque se cae sin Firestore", MAIN, "    except Exception as e:  # noqa: BLE001 - degradar, no caerse al arrancar",
     "    except KeyError as e:  # noqa: BLE001 - degradar, no caerse al arrancar"),
    ("el arranque usa otro proyecto", MAIN, 'return _entorno.firestore_de_datos(env)', 'return None'),
    # ── la pantalla ──
    ("la sección no se titula", JS,
     "  const cab = (hijos) => seccion(\"Fuentes citadas\", \"De dónde sacan",
     "  const cab = (hijos) => seccion(\"Fuentes\", \"De dónde sacan"),
    ('la ficha no incluye la sección', JS,
     '    nodos.fuentes.replaceChildren(E.fuentes);\n',
     '    nodos.fuentes.replaceChildren();\n'),
    ("la sección no codifica el identificador", JS,
     "`/api/marca/${encodeURIComponent(bid)}/fuentes`", "`/api/marca/${bid}/fuentes`"),
    # Las dos compuertas juntas (la de después de pedir las fuentes y la de
    # después de pedir lo comparado): cada una sola deja a la otra parar la
    # pintura vieja, así que se mutan juntas.
    ('una respuesta tardía pisa a la nueva', JS,
     '    if (miFicha !== FICHA_DE_FUENTES) return;\n    if (falla) {\n      sec.replaceChildren(seccion("Fuentes citadas", "De dónde sacan las IA lo que dicen", null,\n        nodo("div", "f-sub", nodo("p", "nota aviso", falla), boton("chip", "Intentar de nuevo", cargar))));\n      return;\n    }\n    /* Lo comparado se pinta junto con la marca; si la comparación cambió\n     * mientras llegaba, se pinta la última. */\n    let cmp, mio;\n    do {\n      mio = turno;\n      cmp = await deLaComparacion(pedido);\n      if (miFicha !== FICHA_DE_FUENTES) return;\n',
     '    if (falla) {\n      sec.replaceChildren(seccion("Fuentes citadas", "De dónde sacan las IA lo que dicen", null,\n        nodo("div", "f-sub", nodo("p", "nota aviso", falla), boton("chip", "Intentar de nuevo", cargar))));\n      return;\n    }\n    /* Lo comparado se pinta junto con la marca; si la comparación cambió\n     * mientras llegaba, se pinta la última. */\n    let cmp, mio;\n    do {\n      mio = turno;\n      cmp = await deLaComparacion(pedido);\n'),
    ("las fichas no se distinguen", JS, "const miFicha = ++FICHA_DE_FUENTES;", "const miFicha = FICHA_DE_FUENTES;"),
    ("el corte de red muestra el texto del navegador", JS, "falla = (e && e.codigo && e.message) ||", "falla = (e && e.message) ||"),
    ("el reintento no hace nada", JS,
     "boton(\"chip\", \"Intentar de nuevo\", cargar)",
     "boton(\"chip\", \"Intentar de nuevo\", null)"),
    ("el reintento cambia de texto", JS,
     "boton(\"chip\", \"Intentar de nuevo\", cargar)",
     "boton(\"chip\", \"Reintentar\", cargar)"),
    ("sin datos se dibujan las barras igual", JS,
     "  if (!F.hay_datos || !F.total) {",
     "  if (false) {"),
    ("el aviso de oficiales no sale", JS,
     "  const sinNada = (o.sitios + o.cuentas + g.sitios + g.cuentas) === 0 || o.sin_registrar;",
     "  const sinNada = false;"),
    ("el peso de cada tramo de la barra no son sus citas", JS,
     "    tramoQueSeMueve(i, `${clave}|${t.id}`, t.citas, tot);",
     "    tramoQueSeMueve(i, `${clave}|${t.id}`, 1, tot);"),
    ("la cifra no lleva el porcentaje", JS,
     "nodo(\"span\", \"c\", `${entero(t.citas)} · ${pct(porcentaje(t.citas, total))}`)",
     "nodo(\"span\", \"c\", `${entero(t.citas)}`)"),
    ("las categorías en cero entran a la barra", JS,
     "  const conCitas = orden.filter((t) => t.citas > 0);",
     "  const conCitas = orden;"),
    ("la descripción no va a un hover", JS,
     "    l.title = t.descripcion;\n",
     ""),
    ("la tabla no trae la columna de tipo", JS,
     "nodo(\"th\", null, \"Tipo\"), sups.map(",
     "sups.map("),
    ('la tabla no se pliega', JS,
     'const cifras = soloDeLaMarca(nodo("details", "mas",',
     'const cifras = soloDeLaMarca(nodo("div", "mas",'),
    ("la tabla sin el nombre de la superficie", JS,
     "sups.map((s) => nodo(\"th\", \"der\", s.nombre))",
     "sups.map((s) => nodo(\"th\", \"der\", s.id))"),
    ("la sección usa innerHTML", JS,
     "  const sec = nodo(\"div\", \"fuentes-citadas\");",
     "  const sec = nodo(\"div\", \"fuentes-citadas\");\n  sec.innerHTML = \"x\";"),
]


def _correr() -> tuple[int, set[str], set[str]]:
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rA", *TESTS],
        cwd=RAIZ, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(RAIZ), "PYTHONDONTWRITEBYTECODE": "1",
             "PANEL_DIMENSION_VIVA": "", "GOOGLE_APPLICATION_CREDENTIALS": "/nonexistente"})
    salida = r.stdout + r.stderr
    fallados = set(re.findall(r"^(?:FAILED|ERROR) (\S+)", salida, re.M))
    pasados = set(re.findall(r"^PASSED (\S+)", salida, re.M))
    return r.returncode, fallados, pasados


def main(argv: list[str]) -> int:
    solo = int(argv[argv.index("--solo") + 1]) if "--solo" in argv else None
    ceros = []
    for i, (nombre, archivo, original, _m) in enumerate(MUTANTES, 1):
        n = (RAIZ / archivo).read_text(encoding="utf-8").count(original)
        if n != 1:
            ceros.append((i, nombre, n))
    print(f"{len(MUTANTES)} mutantes: {len(MUTANTES) - len(ceros)} aplican, "
          f"{len(ceros)} aplicados 0 veces (o más de una)")
    for i, nombre, n in ceros:
        print(f"APLICADO 0 VECES [{i}] {nombre}: el texto aparece {n} veces")
    if "--seco" in argv or ceros:
        return 1 if ceros else 0
    codigo, fallados, todos = _correr()
    if codigo != 0:
        print("La suite de base no está verde; no se muta sobre rojo:")
        print("\n".join(sorted(fallados)))
        return 2
    if not any("pantalla" in t for t in todos):
        print("!! los tests de la pantalla no corrieron (¿falta node?)")
        return 2
    vistos: set[str] = set()
    vivos, muertos = [], []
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
                print(f"[{i}] el archivo {'cambió' if nuevo != texto else 'NO cambió'}; "
                      f"el texto mutado aparece {veces} veces")
            codigo, fallados, _ = _correr()
        finally:
            ruta.write_text(texto, encoding="utf-8")
        if codigo != 0:
            muertos.append(nombre)
            vistos |= fallados
            print(f"muerto  [{i}] {nombre}  ({len(fallados)} tests en rojo)", flush=True)
        else:
            vivos.append(nombre)
            print(f"VIVO    [{i}] {nombre}", flush=True)
    nacidos = sorted(todos - vistos)
    print(f"\nAPLICADOS {len(muertos) + len(vivos)} · MUERTOS {len(muertos)} · "
          f"SOBREVIVIENTES {len(vivos)} · APLICADOS 0 VECES {len(ceros)}")
    print(f"tests: {len(todos)}; vistos fallar {len(todos & vistos)}; nacidos verdes {len(nacidos)}")
    for t in nacidos:
        print(f"  nacido verde: {t}")
    return 1 if vivos else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
