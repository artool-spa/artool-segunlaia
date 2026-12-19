"""Mutación de la ficha de marca (contrato C22): promedio, Recomendación,
detalle de fuentes y respuesta completa.

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_ficha_c22.py
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_ficha_c22.py --solo 7
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_ficha_c22.py --seco

Aplica cada mutante sobre el archivo real, corre `test_ficha_c22.py` y
restaura el archivo SIEMPRE (también ante Ctrl-C). Reporta muertos y vivos, y
tests VISTOS FALLAR contra NACIDOS VERDES.

**`--solo ID` confirma que un vivo se aplicó**: imprime cuántas veces aparece
el texto mutado mientras está puesto (tiene que ser > 0). Un «vivo» con 0 veces
es un mutante que no llegó a aplicarse, no un sobreviviente. Un mutante cuyo
texto original no aparece EXACTAMENTE una vez aborta la corrida. No es un test
de la suite: modifica el árbol.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
P = "segunlaia/api/panel/"
STORE, VIS, APP, ORI, MAIN = (P + "store.py", P + "vistas.py", P + "app.py",
                              P + "origenes.py", P + "__main__.py")
TESTS = ["tests/api/panel/test_ficha_c22.py"]

# (nombre, archivo, texto original, texto mutado). El ID es el número (1…).
MUTANTES = [
    # ── el promedio, en el store ──
    ("promedio: el denominador es el de filas de la superficie", STORE,
     'f["suma"], n - int(f.get("sin_dato") or 0))}',
     'f["suma"], int(f.get("marcas") or n) - int(f.get("sin_dato") or 0))}'),
    ("promedio: la propia marca no cuenta", STORE,
     "          WHERE {_C11} AND category_id = @category_id{filtro}\n        )\n        SELECT CAST(NULL",
     "          WHERE {_C11} AND category_id = @category_id AND brand_id != @brand_id{filtro}\n        )\n        SELECT CAST(NULL"),
    ("promedio: sin el predicado completo", STORE,
     "          WHERE {_C11} AND category_id = @category_id{filtro}\n        )\n        SELECT CAST(NULL",
     "          WHERE run_id = @run_id AND category_id = @category_id{filtro}\n        )\n        SELECT CAST(NULL"),
    ("promedio: filas repetidas se promedian en silencio", STORE,
     '        if total and int(total.get("filas") or 0) != n:',
     "        if False:"),
    ("promedio: sin marcas devuelve 0 en vez de nada", STORE,
     '            res = {"marcas": 0, "puntaje": None, "superficies": []}\n        else:',
     '            res = {"marcas": 0, "puntaje": 0.0, "superficies": []}\n        else:'),
    ("promedio: las superficies salen por nombre y no por peso", STORE,
     "key=lambda f: (-(f.get(\"peso\") or 0), f[\"plataforma\"]))",
     "key=lambda f: f[\"plataforma\"])"),
    ("promedio: no se guarda por categoría", STORE,
     "            if self._vigente(self._promedios.get(category_id)):\n                return self._promedios[category_id][1]\n",
     ""),
    ("promedio estático: divide por las filas con superficie", STORE,
     '_promedio_con_huecos(suma[p], n - huecos.get(p, 0))}',
     '_promedio_con_huecos(suma[p], sum(1 for f in filas if self.superficies(f["brand_id"], category_id)) - huecos.get(p, 0))}'),
    # ── el pin de la Recomendación ──
    ("pin: la Recomendación se pide con otra dimensión", STORE,
     'DIMENSION_RECOMENDACION = "recomendacion_espontanea"',
     'DIMENSION_RECOMENDACION = "recomendacion"'),
    ("pin: el pin vacío no impide arrancar", STORE,
     "        if FORMULA_VERSION_RECOMENDACION:\n            fijadas[DIMENSION_RECOMENDACION] = FORMULA_VERSION_RECOMENDACION",
     "        fijadas[DIMENSION_RECOMENDACION] = FORMULA_VERSION_RECOMENDACION or ''"),
    ("pin: el arranque construye el store sin pin", MAIN,
     "    except store_mod.PinSinFormula:\n        return None",
     "    except ZeroDivisionError:\n        return None"),
    ("pin: el store de la Recomendación con otro pin", MAIN,
     "        matcher_version=base.matcher_version,\n        escenario_pesos=base.escenario_pesos,\n        dimension=store_mod.DIMENSION_RECOMENDACION,",
     "        matcher_version=MATCHER_VERSION,\n        escenario_pesos=base.escenario_pesos,\n        dimension=store_mod.DIMENSION_RECOMENDACION,"),
    # ── la forma con signo ──
    ("vistas: la Recomendación no trae la posición", VIS,
     '        "posicion": posicion(fila),',
     '        "posicion": None,'),
    ("vistas: el ranking va de menor a mayor", VIS,
     "        for f in sorted(filas or [],\n                        key=lambda f: (-(f.get(\"puntaje\") or 0),",
     "        for f in sorted(filas or [],\n                        key=lambda f: ((f.get(\"puntaje\") or 0),"),
    ("app: el ranking de la Recomendación sin filas revienta", APP,
     "            return otro.ranking(cid)\n        except SeleccionVacia:",
     "            return otro.ranking(cid)\n        except ZeroDivisionError:"),
    ("app: la Confiabilidad no trae su ranking", APP,
     "                _ranking_de(store_confiabilidad, cid))",
     "                [])"),
    ("vistas: las superficies pierden el signo", VIS,
     '        "puntaje": s.get("puntaje"),\n        "presencia": s.get("presencia"),\n    }',
     '        "puntaje": abs(s.get("puntaje") or 0),\n        "presencia": s.get("presencia"),\n    }'),
    ("vistas: el borde de la Recomendación pasa a positivo", VIS,
     "    if v > 0:\n        tramo, frase = \"positivo\", FRASE_RECOMENDADA",
     "    if v >= 0:\n        tramo, frase = \"positivo\", FRASE_RECOMENDADA"),
    ("vistas: la Recomendación vuelve a tener un margen", VIS,
     "    if v > 0:\n        tramo, frase = \"positivo\", FRASE_RECOMENDADA",
     "    if v > 10.18:\n        tramo, frase = \"positivo\", FRASE_RECOMENDADA"),
    ("vistas: la Recomendación sin fila dibuja un bloque vacío", VIS,
     "    if fila is None or fila.get(\"puntaje\") is None:\n        return None\n    v = float(fila[\"puntaje\"])",
     "    if fila is None:\n        return None\n    v = float(fila.get(\"puntaje\") or 0)"),
    ("vistas: el promedio pierde las superficies", VIS,
     '            for s in prom.get("superficies", [])],',
     "            for s in []],"),
    ("vistas: el promedio sin marcas viaja con 0", VIS,
     '    if not prom or not prom.get("marcas") or prom.get("puntaje") is None:\n        return None',
     '    if not prom:\n        return None'),
    # ── app ──
    ("app: el promedio de otra dimensión revienta sin filas", APP,
     "        except SeleccionVacia:\n            return None\n\n    def _ranking_de",
     "        except ZeroDivisionError:\n            return None\n\n    def _ranking_de"),
    ("app: la Recomendación revienta sin filas", APP,
     "            return bloque\n        except SeleccionVacia:",
     "            return bloque\n        except ZeroDivisionError:"),
    ("app: la Recomendación se pide sin categoría", APP,
     "            fila = store_recomendacion.marca(brand_id, cid)",
     "            fila = store_recomendacion.marca(brand_id)"),
    ("app: la ficha no trae el promedio de Confiabilidad", APP,
     '            "confiabilidad": _promedio_de(store_confiabilidad, cid),',
     '            "confiabilidad": None,'),
    ("app: la Confiabilidad no trae sus superficies", APP,
     "                store_confiabilidad.superficies(brand_id, cid),\n",
     "                [],\n"),
    # ── fuentes ──
    ("fuentes: los dominios son hasta 50", ORI,
     "DOMINIOS_MAS_CITADOS = 25", "DOMINIOS_MAS_CITADOS = 50"),
    ("fuentes: los dominios van de menos a más", ORI,
     "    dominios.sort(key=lambda d: (-d[\"citas\"], d[\"dominio\"]))",
     "    dominios.sort(key=lambda d: (d[\"citas\"], d[\"dominio\"]))"),
    ("fuentes: el tipo del dominio es el de menos citas", ORI,
     "principal = min(tipos, key=lambda t: (-tipos[t], orden_tipos.index(t)))",
     "principal = min(tipos, key=lambda t: (tipos[t], orden_tipos.index(t)))"),
    ("fuentes: el dominio sin dominio real no se cuenta por su URL", ORI,
     "    return (f.get(\"dominio_real\") or cf._host_de_url(f.get(\"url_final\")) or \"\").lower()",
     "    return (f.get(\"dominio_real\") or \"\").lower()"),
    ("fuentes: las propias cuentan para cualquier marca del grupo primero", ORI,
     "        for dueña in (brand_id, *grupo):",
     "        for dueña in (*grupo, brand_id):"),
    ("fuentes: una cita propia se cuenta en todas las marcas que la declaran", ORI,
     "            hubo_cita.add(clave)\n            break",
     "            hubo_cita.add(clave)"),
    ("fuentes: lo propio sin subdominios", ORI,
     "            if host:\n                fila[\"_sub\"][host] += n",
     "            if False:\n                fila[\"_sub\"][host] += n"),
    ("fuentes: la propia marca figura en oficiales por marca", ORI,
     "    for otra in grupo:\n        ofi = oficiales_de(otra, documentos)",
     "    for otra in (brand_id, *grupo):\n        ofi = oficiales_de(otra, documentos)"),
    ("fuentes: registrados sin citas incluye a los que sí tuvieron", ORI,
     "        and (d[\"brand_id\"], d[\"tipo\"], d[\"clave\"]) not in hubo_cita]",
     "        ]"),
    ("fuentes: registrados sin citas incluye a otros grupos", ORI,
     "        if d.get(\"brand_id\") in {brand_id, *grupo}\n",
     "        if True\n"),
    ("fuentes: el detalle de una ficha sin citas trae dominios", ORI,
     '**{**detalle, "dominios": [], "todos_los_dominios": [], "propias": [],\n                   "dominios_distintos": 0, "registrados_sin_citas": []}}',
     "**detalle}"),
    # Sin mutante para quitar `"todos_los_dominios": []` del caso sin citas:
    # sin citas, `detalle_de_fuentes` ya la devuelve vacía (es equivalente).
    ("fuentes: todos los dominios viene recortado a los 25", ORI,
     '        "todos_los_dominios": dominios,\n', '        "todos_los_dominios": dominios[:DOMINIOS_MAS_CITADOS],\n'),
    ("fuentes: la ruta no pasa los nombres de la jerarquía", ORI,
     "    nombre_de = (lambda b: jerarquia.nombre(b) or b) if jerarquia is not None else None",
     "    nombre_de = None"),
    # ── la respuesta completa ──
    ("respuesta: un invitado ve la zona privada", APP,
     "        if _es_privada(r.get(\"reactivo_id\")) and not es_de_la_organizacion(user):",
     "        if False:"),
    ("respuesta: la zona privada es solo de otro dominio", APP,
     "and email.rsplit(\"@\", 1)[-1].lower() == ALLOWED_DOMAIN)",
     "and email.rsplit(\"@\", 1)[-1].lower() != ALLOWED_DOMAIN)"),
    ("respuesta: el correo sin verificar es de la organización", APP,
     "    return (bool(claims.get(\"email_verified\"))\n            and email",
     "    return (True\n            and email"),
    ("respuesta: una pregunta desconocida se trata como pública", APP,
     "    except dimensiones_mod.ErrorDimensiones:\n        return True",
     "    except dimensiones_mod.ErrorDimensiones:\n        return False"),
    ("respuesta: el identificador se acepta en cualquier forma", APP,
     "        if not _ID_DE_RESPUESTA.match(response_id):\n            raise ApiError(\"not_found\", \"No existe esa respuesta\")\n",
     ""),
    ("respuesta: no existe y devuelve 200 vacío", APP,
     "        r = store.respuesta_por_id(response_id, marca)\n        if r is None:\n            raise ApiError(\"not_found\", \"No existe esa respuesta\")",
     "        r = store.respuesta_por_id(response_id, marca) or {}"),
    ("respuesta: la marca pedida se ignora", APP,
     "    brand = marca or r.get(\"brand_id\")",
     "    brand = r.get(\"brand_id\")"),
    ("respuesta: el nivel marca se llama categoría", APP,
     '        "nivel": "marca" if nivel_marca else "categoria",',
     '        "nivel": "categoria" if nivel_marca else "marca",'),
    ("respuesta: el perfil lleva el identificador y no el nombre", APP,
     '"nombre": PERFILES.get(registro, registro)}',
     '"nombre": registro}'),
    ("respuesta: pierde la repetición", APP,
     '        "repeticion": base["run_index"],',
     '        "repeticion": None,'),
    ("respuesta: pierde con o sin búsqueda", APP,
     '        "con_busqueda": base["web_search"],',
     '        "con_busqueda": None,'),
    ("respuesta: la pregunta sale sin renderizar", APP,
     '        "pregunta": base["prompt"],',
     '        "pregunta": r.get("prompt_text"),'),
    ("ficha: la Recomendación toma el nombre de otra dimensión", APP,
     '        "recomendacion": dimensiones_mod.por_clave(\n            store_mod.DIMENSION_RECOMENDACION).nombre,',
     '        "recomendacion": dimensiones_mod.por_clave("confiabilidad").nombre,'),
    ("ficha: la jerarquía no trae la madre", APP,
     '        return {"madre": ref(madre) if madre else None,',
     '        return {"madre": None,'),
    ("ficha: la jerarquía no trae las hijas", APP,
     '                "hijas": [ref(h) for h in jer.hijas_de(brand_id)]}',
     '                "hijas": []}'),
    ("ficha: la madre pura no trae jerarquía", APP,
     '                    "jerarquia": _jerarquia_de(brand_id),\n                    "nombres_de_dimension"',
     '                    "nombres_de_dimension"'),
    ("jerarquia: las hijas salen de la madre", P + "jerarquia.py",
     '        return tuple(sorted(self._hijas.get(brand_id, ())))',
     '        return tuple(sorted(self._hijas.get(self.madre_de(brand_id) or "", ())))'),
    ("vistas: el peso a criterio no se declara en las superficies con signo", VIS,
     '        "peso_es_juicio": bool(s.get("peso_es_juicio")),\n        **_peso(s.get("peso"), bool(s.get("peso_es_juicio"))),',
     '        "peso_es_juicio": False,\n        **_peso(s.get("peso"), False),'),
    ("vistas: el ranking no trae el puesto", VIS,
     '"puntaje": f.get("puntaje"), "puesto": f.get("posicion_categoria")}',
     '"puntaje": f.get("puntaje"), "puesto": None}'),
    ("conteo: las eliminadas cuentan", STORE,
     "AND categoria = @category_id AND NOT mencion_eliminada",
     "AND categoria = @category_id"),
    ("conteo: los pendientes no se cuentan", STORE,
     "COUNTIF(etiqueta = 'pendiente') AS pendientes,",
     "0 AS pendientes,"),
    ("conteo: las neutras cuentan el signo equivocado", STORE,
     "COUNTIF(signo = 0) AS neutras,", "COUNTIF(signo = 1) AS neutras,"),
    ("conteo: sin menciones devuelve ceros", STORE,
     "        if not filas or not int(filas[0].get(\"total\") or 0):\n            return None",
     "        if not filas:\n            return None"),
    ("conteo: sin la corrida del pin", STORE,
     "        WHERE run_id = @run_id AND brand_id = @brand_id\n          AND categoria",
     "        WHERE brand_id = @brand_id\n          AND categoria"),
    ("conteo: la ficha no lo trae", APP,
     "                bloque[\"conteo\"] = store_recomendacion.conteo_de_recomendacion(\n                    brand_id, cid)",
     "                bloque[\"conteo\"] = None"),
    ("rótulo: la ficha no descuenta lo que muestra", VIS,
     "    faltan = max(faltan - len(descontadas), 0)",
     "    faltan = max(faltan, 0)"),
    ("rótulo: las otras siguen listando lo que la ficha muestra", VIS,
     "    otras = [o for o in otras if o not in descontadas]",
     "    otras = list(otras)"),
    ("rótulo: no dice qué más muestra", VIS,
     "    aparte = (\" Esta ficha muestra además \"",
     "    aparte = (\"\" and \" Esta ficha muestra además \""),
    ("rótulo: la ficha no pasa lo que muestra", APP,
     "            [f], _dimensiones_a_la_vista(ficha[\"recomendacion\"]))",
     "            [f])"),
    ("rótulo: la Recomendación null se descuenta igual", APP,
     "            [store_mod.DIMENSION_RECOMENDACION] if recomendacion else [])",
     "            [store_mod.DIMENSION_RECOMENDACION])"),
    ("rótulo: la ficha cuenta la Confiabilidad sin store", APP,
     "                if store_confiabilidad is not None else []) + (",
     "                ) + ("),
    ("rótulo: las vistas cuentan como no medida lo que tiene pin", VIS,
     "    medidas = _nombres(_dimensiones_con_pin()) if actual is not None else []",
     "    medidas = []"),
    ("rótulo: descuenta aunque el mapa no conozca la dimensión", VIS,
     "    medidas = _nombres(_dimensiones_con_pin()) if actual is not None else []",
     "    medidas = _nombres(_dimensiones_con_pin())"),
    ("rótulo: el pin de la Recomendación no cuenta", VIS,
     "    if store_mod.FORMULA_VERSION_RECOMENDACION:\n        claves.append",
     "    if False:\n        claves.append"),
    ("rótulo: solo se descuenta lo que la pantalla muestra", VIS,
     "    descontadas = vistas_aqui + [n for n in medidas if n not in vistas_aqui]",
     "    descontadas = vistas_aqui"),
    ("rótulo: el pin cuenta dos veces lo que además se muestra", VIS,
     "    descontadas = vistas_aqui + [n for n in medidas if n not in vistas_aqui]",
     "    descontadas = vistas_aqui + medidas"),
    ("fuentes: las propias de una cuenta dicen cuenta y no red", ORI,
     '"marca": dueña, "nombre": nombre(dueña), "tipo": doc["tipo"],',
     '"marca": dueña, "nombre": nombre(dueña), "tipo": "sitio",'),
    ("fuentes: los subdominios salen sin cuenta", ORI,
     '            **fila, "subdominios": [{"dominio": d, "citas": c} for d, c in sub]})',
     '            **fila, "subdominios": [{"dominio": d, "citas": 1} for d, c in sub]})'),
    ("fuentes: oficiales por marca sin id", ORI,
     '        por_marca.append({"marca": otra, "nombre": nombre(otra), **ofi})',
     '        por_marca.append({"marca": nombre(otra), "nombre": nombre(otra), **ofi})'),
    ("respuesta: las fuentes no se cuentan", APP,
     '        "total_fuentes": len(base["fuentes"]),',
     '        "total_fuentes": 0,'),
    # ── la consulta de la respuesta ──
    ("consulta: las menciones sin matcher_version", STORE,
     "              WHERE run_id = @run_id AND matcher_version = @matcher_version\n                AND response_id = @response_id AND brand_id = @resaltar",
     "              WHERE run_id = @run_id\n                AND response_id = @response_id AND brand_id = @resaltar"),
    ("consulta: el texto sin filtrar por plataforma", STORE,
     "              WHERE r.run_id = @run_id AND r.platform = @plataforma\n                AND r.response_id",
     "              WHERE r.run_id = @run_id\n                AND r.response_id"),
    ("consulta: sin identificador en los metadatos", STORE,
     "            WHERE run_id = @run_id AND response_id = @response_id\n              AND status = 'ok'\n            LIMIT 1",
     "            WHERE run_id = @run_id AND status = 'ok'\n            LIMIT 1"),
    ("consulta: la respuesta inexistente revienta", STORE,
     "        if not metas:\n            return None\n        meta = metas[0]",
     "        meta = metas[0]"),
    ("consulta: se resalta la marca de la respuesta aunque se pida otra", STORE,
     "        resaltar = marca or meta.get(\"brand_id\")\n        filtro",
     "        resaltar = meta.get(\"brand_id\")\n        filtro"),
]


def _correr(tests) -> tuple[int, set[str], set[str]]:
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "-rA", *tests],
        cwd=RAIZ, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(RAIZ),
             "PYTHONDONTWRITEBYTECODE": "1", "PANEL_DIMENSION_VIVA": "",
             # Sin credenciales: ningún test sale a BigQuery.
             "GOOGLE_APPLICATION_CREDENTIALS": "/nonexistente"})
    salida = r.stdout + r.stderr
    fallados = set(re.findall(r"^(?:FAILED|ERROR) (\S+)", salida, re.M))
    pasados = set(re.findall(r"^PASSED (\S+)", salida, re.M))
    return r.returncode, fallados, pasados


def main(argv: list[str]) -> int:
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
    vistos_fallar: set[str] = set()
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
