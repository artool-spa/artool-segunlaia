"""Mutación de la ruta de la zona cualitativa (C22, C19).

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_cualitativa_ruta.py
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_cualitativa_ruta.py --solo 7
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_cualitativa_ruta.py --seco

Aplica cada mutante sobre el archivo real, corre `test_cualitativa_ruta.py` y
restaura el archivo SIEMPRE. `--solo ID` confirma que un vivo se aplicó (las
veces que aparece el texto mutado tiene que ser > 0). Un mutante cuyo texto
original no aparece EXACTAMENTE una vez aborta la corrida. Modifica el árbol:
no correr en un checkout compartido.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
P = "segunlaia/api/panel/"
STORE, APP, CUAL, JER = P + "store.py", P + "app.py", P + "cualitativa.py", P + "jerarquia.py"
DEC, MAIN = P + "decisiones_cualitativa.py", P + "__main__.py"
DOCKER = "despliegue/Dockerfile.panel"
TESTS = ["tests/api/panel/test_cualitativa_ruta.py",
         "tests/api/panel/test_cualitativa_decisiones_panel.py",
         "tests/api/panel/test_cualitativa_conviene_panel.py"]

MUTANTES = [
    # ── el pin y la consulta ──
    ("pin: otra versión del extractor", STORE,
     'EXTRACTOR_VERSION = "xc1-2bc42aaf102f"', 'EXTRACTOR_VERSION = "xc1-000000000000"'),
    ("consulta: sin la corrida", STORE,
     '                   "WHERE run_id = @run_id "\n                   "AND extractor_version',
     '                   "WHERE 1 = 1 "\n                   "AND extractor_version'),
    ("consulta: sin la versión del extractor", STORE,
     '                   "AND extractor_version = @extractor_version "\n', ''),
    ("consulta: sin la marca", STORE,
     '                   "AND brand_id = @brand_id")', '                   "AND TRUE")'),
    ("consulta: proyecta la salida cruda", STORE,
     '"registro, web_search, estado, con_fuente")',
     '"registro, web_search, estado, con_fuente, salida_cruda")'),
    ("consulta de la extracción: la versión viene fija y no del almacén", STORE,
     '                "extractor_version", "STRING", self.extractor_version),\n'
     '            bigquery.ScalarQueryParameter("brand_id", "STRING", brand_id)]\n        cfg = configuracion_de_consulta(params)',
     '                "extractor_version", "STRING", EXTRACTOR_VERSION),\n'
     '            bigquery.ScalarQueryParameter("brand_id", "STRING", brand_id)]\n        cfg = configuracion_de_consulta(params)'),
    ("consulta de las preguntas de «¿Conviene?»: la versión viene fija y no del almacén", STORE,
     '                "extractor_version", "STRING", self.extractor_version),\n'
     '            bigquery.ScalarQueryParameter("brand_id", "STRING", brand_id)])\n        sql = f"""',
     '                "extractor_version", "STRING", EXTRACTOR_VERSION),\n'
     '            bigquery.ScalarQueryParameter("brand_id", "STRING", brand_id)])\n        sql = f"""'),
    ("consulta: las respuestas leen las tablas al revés", STORE,
     "        for tabla, columnas in ((TABLA_EXTRACCION_RESPUESTAS, _COLS_EXTRACCION_RESPUESTAS),\n"
     "                                (TABLA_EXTRACCION_ITEMS, _COLS_EXTRACCION_ITEMS)):",
     "        for tabla, columnas in ((TABLA_EXTRACCION_ITEMS, _COLS_EXTRACCION_RESPUESTAS),\n"
     "                                (TABLA_EXTRACCION_RESPUESTAS, _COLS_EXTRACCION_ITEMS)):"),
    # ── la zona privada ──
    ("app: un invitado cuenta como de Artool", APP,
     "            es_de_la_organizacion(user), decisiones, jer.mirada_de_conviene(brand_id),\n",
     "            True, decisiones, jer.mirada_de_conviene(brand_id),\n"),
    ("cualitativa: la privada se serializa siempre", CUAL,
     "    if es_de_la_organizacion:\n        out[\"privada\"]", "    if True:\n        out[\"privada\"]"),
    ("cualitativa: el invitado no recibe la ficha según las IA", CUAL,
     '    ficha = f["ficha_segun_ias"]\n',
     '    ficha = f["ficha_segun_ias"] if es_de_la_organizacion else {}\n'),
    ("cualitativa: la ficha según las IA vuelve a la zona privada", CUAL,
     '            "ficha_segun_ias": {\n                **ficha,',
     '            "_ficha": {\n                **ficha,'),
    ("app: las respuestas de la ficha vuelven a ser privadas", APP,
     "def _es_privada(reactivo_id: str | None) -> bool:\n",
     "def _es_privada(reactivo_id: str | None) -> bool:\n    if reactivo_id in (\"5.1\", \"5.2\"):\n        return True\n"),
    ("app: un reactivo de episodios deja de ser privado", APP,
     "def _es_privada(reactivo_id: str | None) -> bool:\n",
     "def _es_privada(reactivo_id: str | None) -> bool:\n    if reactivo_id == \"3.1\":\n        return False\n"),
    # ── el umbral de atributos y defectos ──
    ("umbral: la mitad exacta no se muestra", CUAL,
     'return item["m"] > 0 and item["n"] * den >= item["m"] * num',
     'return item["m"] > 0 and item["n"] * den > item["m"] * num'),
    ("umbral: bajo la mitad sí supera el umbral", CUAL,
     'return item["m"] > 0 and item["n"] * den >= item["m"] * num',
     'return item["m"] > 0 and item["n"] * den >= item["m"] * num - 1'),
    ("umbral: sin respuestas leídas supera el umbral", CUAL,
     'return item["m"] > 0 and item["n"] * den >= item["m"] * num',
     'return item["n"] * den >= item["m"] * num'),
    ("umbral: un tercio en vez de la mitad", CUAL,
     "UMBRAL_ATRIBUTOS = (1, 2)", "UMBRAL_ATRIBUTOS = (1, 3)"),
    ("umbral: dos tercios en vez de la mitad", CUAL,
     "UMBRAL_ATRIBUTOS = (1, 2)", "UMBRAL_ATRIBUTOS = (2, 3)"),
    ("umbral: se mide por n_ia y no por n", CUAL,
     'return item["m"] > 0 and item["n"] * den >= item["m"] * num',
     'return item["m"] > 0 and item["n_ia"] * den >= item["m"] * num'),
    ("mínimo: dos por columna en vez de tres", CUAL,
     "MINIMO_POR_COLUMNA = 3", "MINIMO_POR_COLUMNA = 2"),
    ("mínimo: cuatro por columna en vez de tres", CUAL,
     "MINIMO_POR_COLUMNA = 3", "MINIMO_POR_COLUMNA = 4"),
    ("mínimo: sin relleno", CUAL,
     "        faltan = MINIMO_POR_COLUMNA - len(sobre)", "        faltan = 0"),
    ("mínimo: el relleno cuenta el total y no lo que supera el umbral", CUAL,
     "        faltan = MINIMO_POR_COLUMNA - len(sobre)",
     "        faltan = MINIMO_POR_COLUMNA - len(columna)"),
    ("mínimo: el relleno toma los de menor n/m", CUAL,
     "    return (-fraccion, nombre.casefold()", "    return (fraccion, nombre.casefold()"),
    ("mínimo: el relleno desempata por el identificador y no por el nombre", CUAL,
     "    return (-fraccion, nombre.casefold(), item.get(\"tema\") or \"\",",
     "    return (-fraccion, item.get(\"tema\") or \"\", nombre.casefold(),"),
    ("mínimo: el relleno distingue mayúsculas", CUAL,
     "nombre.casefold(), item.get(\"tema\")", "nombre, item.get(\"tema\")"),
    ("mínimo: el relleno se toma de la otra columna", CUAL,
     "        bajo = sorted((x for x in columna if not alcanza_el_umbral(x[1])),",
     "        bajo = sorted((x for x in enumerate(atributos) if not alcanza_el_umbral(x[1])),"),
    ("mínimo: se filtra por umbral sin completar y sin relleno por columna", CUAL,
     "        elegidos.update(i for i, _ in bajo[:max(faltan, 0)])", "        pass"),
    ("mínimo: se rellena siempre, haya o no tres sobre el umbral", CUAL,
     "bajo[:max(faltan, 0)]", "bajo[:MINIMO_POR_COLUMNA]"),
    ("columna: la columna con temas trae texto", CUAL,
     "        vacios[clave] = None if columna else TEXTO_SIN_COINCIDENCIAS",
     "        vacios[clave] = TEXTO_SIN_COINCIDENCIAS"),
    ("columna: la columna sin temas no trae texto", CUAL,
     "        vacios[clave] = None if columna else TEXTO_SIN_COINCIDENCIAS",
     "        vacios[clave] = None"),
    ("columna: el servidor no manda los textos de columna vacía", CUAL,
     '            "atributos_y_defectos_vacios": vacios,\n', ''),
    ("bajada: el servidor no manda la bajada de la sección", CUAL,
     '            "atributos_y_defectos_bajada": BAJADA_ATRIBUTOS,\n', ''),
    ("bajada: deja de decir que cada punto es una mención", CUAL,
     '"Lo que la IA destaca y critica de la marca. Cada punto representa una mención "',
     '"Lo que la IA destaca y critica de la marca. "'),
    ("respuestas: la fila no lleva los puntos", CUAL,
     '                 "respuestas": [\n', '                 "respuestas_": [\n'),
    ("respuestas: la cita del punto sin el nombre de la superficie", CUAL,
     '{**r, "cita": _cita(r["cita"], plataformas),', '{**r, "cita": r["cita"],'),
    ("respuestas: el punto sin el nombre de la superficie", CUAL,
     '                      "superficie": vocabulario.nombre_de_plataforma(r["platform"])}',
     '                      "superficie": r["platform"]}'),
    ("columna: los defectos se cuentan como fortalezas", CUAL,
     '                   if (a.get("signo") == "+") == fortaleza]',
     '                   if True]'),
    ("cualitativa: la privada viaja como null para el invitado", CUAL,
     '    out["nombres_de_superficie"] = {',
     '    out.setdefault("privada", None)\n    out["nombres_de_superficie"] = {'),
    # ── la organización ──
    ("app: no se pasa el grupo", APP,
     "            respuestas, items, jer.nombres_del_grupo(brand_id),",
     "            respuestas, items, (),"),
    ("jerarquía: los alias del grupo no se pasan", JER,
     '{b.brand_id: (b.name, *getattr(b, "aliases", ())) for b in self.marcas})',
     '{b.brand_id: (b.name,) for b in self.marcas})'),
    ("jerarquía: la propia marca entra a su grupo", "segunlaia/cualitativa/consolidar.py",
     "    grupo.discard(brand_id)\n    nombres: list[str] = []",
     "    nombres: list[str] = []"),
    # ── las decisiones del administrador (C23) ──
    ("decisiones: el panel no las aplica", CUAL,
     "        incluir_privada=es_de_la_organizacion), decisiones)",
     "        incluir_privada=es_de_la_organizacion), {})"),
    ("decisiones: el invitado recibe el aviso de ocultos", CUAL,
     '        out["ocultos"] = {',
     '    if True:\n        out["ocultos"] = {'),
    ("decisiones: el aviso incluye secciones sin ocultos", CUAL,
     "            for seccion, n in f[\"ocultos\"].items() if n}",
     "            for seccion, n in f[\"ocultos\"].items()}"),
    ("decisiones: el aviso dice siempre plural", CUAL,
     '    return ("1 ítem de esta sección está oculto." if n == 1',
     '    return ("1 ítem de esta sección está oculto." if n == 0'),
    ("decisiones: la ruta no las pide", APP,
     "        if respuestas and decisiones_cualitativa is not None:",
     "        if False:"),
    ("decisiones: una falla de lectura sirve la zona sin ellas", APP,
     "                raise ApiError(\"internal\", TEXTO_CUALITATIVA_NO_DISPONIBLE) from None",
     "                decisiones = None"),
    ("decisiones: se piden con otra corrida", APP,
     '                    respuestas[0]["run_id"], respuestas[0]["extractor_version"],',
     '                    "otra", respuestas[0]["extractor_version"],'),
    ("caché: no vence", DEC,
     "            if copia is not None and self._reloj() - copia[0] < self._segundos:",
     "            if copia is not None:"),
    ("caché: no guarda", DEC,
     "            self._copias[doc_id] = (self._reloj(), vigentes)", "            pass"),
    ("caché: una falla sin copia sirve sin decisiones", DEC,
     "                if copia is None:\n                    raise LecturaDeDecisionesFallida",
     "                if copia is None:\n                    return {}\n                    raise LecturaDeDecisionesFallida"),
    ("caché: una falla con copia también falla", DEC,
     "                return dict(copia[1])\n            self._copias",
     "                raise LecturaDeDecisionesFallida('x')\n            self._copias"),
    ("caché: dura otra cosa", DEC, "SEGUNDOS_DE_CACHE = 60.0", "SEGUNDOS_DE_CACHE = 600.0"),
    ("lectura: un documento inexistente falla", DEC,
     "        if not snap.exists:\n            return None", "        if False:\n            return None"),
    ("arranque: el panel desplegado sin Firestore sirve sin decisiones", MAIN,
     '    return None if local else dec.sin_acceso("sin cliente de Firestore")',
     "    return None"),
    ("arranque: no se conectan las decisiones", MAIN,
     "        decisiones_cualitativa=decisiones_del_entorno(\n            firestore_cli, local=token_verifier is not None),",
     "        decisiones_cualitativa=None,"),
    # ── la forma ──
    ("cualitativa: sin datos devuelve una ficha vacía", CUAL,
     "    if not respuestas:\n        return None", "    if False:\n        return None"),
    ("cualitativa: el tema libre no se muestra", CUAL,
     '    if item.get("tema") == "otro" and item.get("tema_libre"):',
     '    if False:'),
    ("cualitativa: la cita no trae la superficie", CUAL,
     '            "superficie": vocabulario.nombre_de_plataforma(cita.get("platform"))}',
     '            "superficie": cita.get("platform")}'),
    ("cualitativa: las quejas usan los nombres de episodio", CUAL,
     '"quejas": _con_tema(f["quejas"], NOMBRES_DE_TEMA_ATRIBUTO, plataformas),',
     '"quejas": _con_tema(f["quejas"], NOMBRES_DE_TEMA_EPISODIO, plataformas),'),
    ("cualitativa: los episodios usan los nombres de atributo", CUAL,
     '"episodios": _con_tema(f["episodios"], NOMBRES_DE_TEMA_EPISODIO,',
     '"episodios": _con_tema(f["episodios"], NOMBRES_DE_TEMA_ATRIBUTO,'),
    ("cualitativa: la ficha no trae los nombres de campo", CUAL,
     '                "nombres_de_campo": {\n                    c: NOMBRES_DE_CAMPO_DE_FICHA.get(c, c)\n                    for c in ficha.get("campos", [])},',
     '                "nombres_de_campo": {},'),
    ("cualitativa: no trae los nombres de superficie", CUAL,
     '        p: vocabulario.nombre_de_plataforma(p) for p in sorted(p for p in plataformas if p)}',
     '        }'),
    ("cualitativa: la superficie de la descripción sin nombre", CUAL,
     '                {**s, "superficie": vocabulario.nombre_de_plataforma(s["platform"])}',
     '                {**s, "superficie": s["platform"]}'),
    ("cualitativa: los nombres de perfil se pierden", CUAL,
     '    out["nombres_de_perfil"] = dict(NOMBRES_DE_PERFIL)',
     '    out["nombres_de_perfil"] = {}'),
    ("cualitativa: el nombre de solidez cambia", CUAL,
     '"gobernanza": "Gobernanza", "otro": "Otro",\n}\n\nNOMBRES_DE_TEMA_EPISODIO',
     '"gobernanza": "Gobernanza",\n}\n\nNOMBRES_DE_TEMA_EPISODIO'),
    ("cualitativa: el nombre de fundación cambia", CUAL,
     '"fundacion": "Fundación"', '"fundacion": "Fundacion"'),
    # ── ¿Conviene? ──
    ("conviene: muestra miradas sin respuestas", CUAL,
     "        if b is None:\n            continue\n        lente",
     "        if b is None:\n            b = {'veredictos': [], 'posturas': dict.fromkeys(NOMBRES_DE_POSTURA, 0), 'm_ia': 0}\n        lente"),
    ("conviene: sin miradas llega un bloque vacío", CUAL,
     "    if not lentes:\n        return None", "    if False:\n        return None"),
    ("conviene: la mirada no lleva el sujeto", CUAL,
     'registro, sujeto=mirada.get("sujeto"), solidez=bool(mirada.get("solidez")))',
     'registro, sujeto=None, solidez=bool(mirada.get("solidez")))'),
    ("conviene: la mirada no lleva la solidez", CUAL,
     'registro, sujeto=mirada.get("sujeto"), solidez=bool(mirada.get("solidez")))',
     'registro, sujeto=mirada.get("sujeto"), solidez=False)'),
    ("conviene: la ruta no pasa la mirada", APP,
     "            es_de_la_organizacion(user), decisiones, jer.mirada_de_conviene(brand_id),\n",
     "            es_de_la_organizacion(user), decisiones, None,\n"),
    ("conviene: la mirada usa la última categoría", JER,
     'return {"sujeto": self.sujetos.get(cats[0]) if cats else None,',
     'return {"sujeto": self.sujetos.get(cats[-1]) if cats else None,'),
    ("conviene: el yaml no trae sujetos", JER,
     "            {c.category_id: c.sujeto for c in cats},\n", ""),
    ("conviene: veredicto sin nombre de superficie", CUAL,
     '                {**v, "superficie": vocabulario.nombre_de_plataforma(v["platform"]),',
     '                {**v, "superficie": v["platform"],'),
    # ── la imagen ──
    ("imagen: no copia la taxonomía", DOCKER,
     "     segunlaia/cualitativa/taxonomia.py ./segunlaia/cualitativa/",
     "     ./segunlaia/cualitativa/"),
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
