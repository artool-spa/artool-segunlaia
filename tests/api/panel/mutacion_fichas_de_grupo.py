"""Mutación de la ficha con categoría explícita y de la ficha de grupo.

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_fichas_de_grupo.py

Aplica cada mutante sobre el archivo real, corre `test_fichas_de_grupo.py`
(más los tests del panel que cubren el mismo código si se pasa `--todo`) y
restaura el archivo SIEMPRE, también ante Ctrl-C. Reporta mutantes muertos y
vivos, y tests VISTOS FALLAR contra NACIDOS VERDES (ningún mutante los puso
en rojo: no hay evidencia de que puedan fallar).

Un mutante cuyo texto original no aparece EXACTAMENTE una vez no se aplica y
aborta la corrida: un «vivo» por texto que no existe es un falso vivo.

No es un test de la suite (el nombre no empieza con `test_`): modifica
archivos del árbol y no debe correr en paralelo con nada que los lea.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
P = "segunlaia/api/panel/"
STORE, APP, JER, VIS = P + "store.py", P + "app.py", P + "jerarquia.py", P + "vistas.py"
JS, FB, MAIN = P + "static/app.js", P + "feedback.py", P + "__main__.py"
TESTS = ["tests/api/panel/test_fichas_de_grupo.py"]

# (nombre, archivo, texto original, texto mutado)
MUTANTES = [
    # ── la categoría explícita (store) ──
    ("store: marca() sin ORDER BY", STORE,
     '            "ORDER BY d.puntaje DESC, d.category_id LIMIT 1"\n',
     '            "LIMIT 1"\n'),
    ("store: marca() ignora la categoria pedida", STORE,
     '        filtro = (" AND d.category_id = @category_id" if category_id else "") + (\n'
     '            self._solo_publicadas)\n'
     '        sql = (\n            f"SELECT {_COLS}, {_COLS_DETALLE} FROM {_JOIN_DETALLE} "\n'
     '            f"WHERE {_C11} AND d.brand_id = @brand_id{filtro} "',
     '        filtro = ""\n'
     '        sql = (\n            f"SELECT {_COLS}, {_COLS_DETALLE} FROM {_JOIN_DETALLE} "\n'
     '            f"WHERE {_C11} AND d.brand_id = @brand_id{filtro} "'),
    ("store: superficies sin filtro de categoria", STORE,
     "          AND d.category_id = @category_id\n        ORDER BY s.peso",
     "        ORDER BY s.peso"),
    ("store: apertura sin filtro de categoria", STORE,
     "          WHERE {_C11} AND brand_id = @brand_id\n"
     "            AND category_id = @category_id\n"
     "        ), resp AS (\n"
     "          SELECT r.response_id, r.platform, r.reactivo_id\n",
     "          WHERE {_C11} AND brand_id = @brand_id\n"
     "        ), resp AS (\n"
     "          SELECT r.response_id, r.platform, r.reactivo_id\n"),
    ("store: celda sin filtro de categoria", STORE,
     "          WHERE {_C11} AND brand_id = @brand_id\n"
     "            AND category_id = @category_id\n"
     "        ), resp AS (\n"
     "          SELECT r.response_id, r.platform, r.reactivo_id, r.run_index,\n",
     "          WHERE {_C11} AND brand_id = @brand_id\n"
     "        ), resp AS (\n"
     "          SELECT r.response_id, r.platform, r.reactivo_id, r.run_index,\n"),
    ("store estatico: marca() toma la primera fila sin ordenar", STORE,
     "            key=lambda f: (-f[\"puntaje\"], f[\"category_id\"]),\n",
     "            key=lambda f: 0,\n"),
    ("store estatico: el desempate por categoria se pierde", STORE,
     "            key=lambda f: (-f[\"puntaje\"], f[\"category_id\"]),\n",
     "            key=lambda f: (-f[\"puntaje\"], 0),\n"),
    ("store estatico: superficies ignora la categoria", STORE,
     "        d = self._d.get(clave, {})\n"
     "        return d.get(f\"{brand_id}|{category_id}\", d.get(brand_id, vacio))",
     "        d = self._d.get(clave, {})\n"
     "        return d.get(f\"{brand_id}|c1\", d.get(brand_id, vacio))"),
    ("store estatico: celda ignora la categoria", STORE,
     "        return d.get(f\"{brand_id}|{plataforma}|{category_id}\",",
     "        return d.get(f\"{brand_id}|{plataforma}|c1\","),
    # ── app ──
    ("app: la ficha ignora ?categoria", APP,
     "        f = store.marca(brand_id, categoria)\n        if not f:\n            if categoria is None",
     "        f = store.marca(brand_id)\n        if not f:\n            if categoria is None"),
    ("app: la celda ignora ?categoria", APP,
     "        f = store.marca(brand_id, categoria)\n        if not f:\n            raise ApiError(\"not_found\", f\"No hay marca {brand_id!r}\")\n        crudas",
     "        f = store.marca(brand_id)\n        if not f:\n            raise ApiError(\"not_found\", f\"No hay marca {brand_id!r}\")\n        crudas"),
    ("app: superficies de la ficha sin categoria de la fila", APP,
     "               for s in store.superficies(brand_id, cid)]",
     "               for s in store.superficies(brand_id, \"c1\")]"),
    ("app: categoria inexistente da 200 en vez de 404", APP,
     "            if categoria is not None and store.marca(brand_id) is not None:",
     "            if False:"),
    ("app: madre pura vuelve a ser 404", APP,
     "            if categoria is None and jer.es_grupo(brand_id):",
     "            if False:"),
    ("app: cualquier marca inexistente se pinta como grupo", APP,
     "            if categoria is None and jer.es_grupo(brand_id):",
     "            if categoria is None:"),
    ("app: la ficha de madre no trae el bloque de grupo", APP,
     "        if jer.es_grupo(brand_id):\n            ficha[\"grupo\"]",
     "        if False:\n            ficha[\"grupo\"]"),
    ("app: la ficha de grupo puro conserva claves de categoria", APP,
     "                    \"solo_grupo\": True,\n",
     "                    \"solo_grupo\": True, \"posicion\": {},\n"),
    ("app: ofrece categorias aunque haya una sola", APP,
     "        if otras:\n            ficha[\"categorias_de_la_marca\"] = otras",
     "        ficha[\"categorias_de_la_marca\"] = otras"),
    ("app: el error de grupo no falla fuerte", APP,
     "        except ErrorGrupos as e:",
     "        except ZeroDivisionError as e:"),
    ("app: la lista no marca marcas en varias categorias (filas)", APP,
     "        if (m[\"brand_id\"] in vistas_en_varias\n                or len(",
     "        if (False\n                or len("),
    ("app: la lista no marca marcas en varias categorias (config)", APP,
     "                or len(jer.preguntables.get(m[\"brand_id\"], ())) > 1):",
     "                or False):"),
    # ── jerarquia ──
    ("jerarquia: nunca hay marcas faltantes", JER,
     "        faltan = tuple(b for b in esperadas if b not in cats)",
     "        faltan = ()"),
    ("jerarquia: nunca hay marcas incompletas", JER,
     "        incompletas = tuple(\n            b for b in esperadas\n            if b in cats and cats[b] != set(jer.preguntables[b]))",
     "        incompletas = ()"),
    ("jerarquia: la madre pura se espera (falsa falta)", JER,
     "                if self.preguntables.get(h):\n                    esperadas.add(h)",
     "                esperadas.add(h)"),
    ("jerarquia: la hija que solo agrupa no pasa a sus hijas", JER,
     "                else:\n                    agregar(h)",
     "                else:\n                    pass"),
    ("jerarquia: la hija que se pregunta también espera a sus hijas", JER,
     "                if self.preguntables.get(h):\n                    esperadas.add(h)\n",
     "                if self.preguntables.get(h):\n                    esperadas.add(h)\n                    agregar(h)\n"),
    ("jerarquia: la fila sin puntaje entra como cero", JER,
     "        for f in filas if f.get(\"puntaje\") is not None\n",
     "        for f in filas\n"),
    ("jerarquia: la fila sin dimension no toma la del store", JER,
     "         \"dimension\": f.get(\"dimension\") or dimension,",
     "         \"dimension\": f.get(\"dimension\"),"),
    ("jerarquia: la madre operativa no cuenta como miembro", JER,
     "        return tuple(sorted(set(self._hijas.get(grupo_id, ())) | {grupo_id}))",
     "        return tuple(sorted(set(self._hijas.get(grupo_id, ()))))"),
    ("jerarquia: la madre pura se espera ella misma", JER,
     "            if self.preguntables.get(g):\n                esperadas.add(g)",
     "            esperadas.add(g)"),
    ("jerarquia: toda esperada se declara faltante", JER,
     "        faltan = tuple(b for b in esperadas if b not in cats)",
     "        faltan = tuple(esperadas)"),
    ("jerarquia: la madre operativa no se espera", JER,
     "            if self.preguntables.get(g):\n                esperadas.add(g)",
     "            pass"),
    ("jerarquia: la guardia no mira el grupo en que esta la marca", JER,
     "        if p.parcial:\n            salida[g]",
     "        if False:\n            salida[g]"),
    ("jerarquia: toda marca de la config es un grupo", JER,
     "        return brand_id in self._hijas\n\n    def grupos",
     "        return brand_id in self._por_id\n\n    def grupos"),
    ("jerarquia: un ciclo o madre inexistente se traga en silencio", JER,
     "        object.__setattr__(\n            self, \"_hijas\", scoring_grupos.hijas_directas(self.marcas))",
     "        try:\n            _h = scoring_grupos.hijas_directas(self.marcas)\n"
     "        except scoring_grupos.ErrorGrupos:\n            _h = {}\n"
     "        object.__setattr__(self, \"_hijas\", _h)"),
    ("jerarquia: desde_yaml no carga las marcas", JER,
     "        brands = load_alpha_brands(marcas, cats)",
     "        brands = []"),
    # ── vistas ──
    ("vistas: el aviso de parcial se calla", VIS,
     "    return (\"Puntaje parcial: \" + \"; \".join(partes) + \".\") if partes else None",
     "    return None"),
    ("vistas: el aviso omite a las incompletas", VIS,
     "    if incompletas:\n        partes.append(",
     "    if False:\n        partes.append("),
    ("vistas: el texto cuenta mal las marcas", VIS,
     "            texto = f\"Puntaje del grupo: promedio de sus {n} marcas\"",
     "            texto = f\"Puntaje del grupo: promedio de sus {n + 1} marcas\""),
    ("vistas: el grupo sin puntaje dice cero", VIS,
     "                        {\"valor\": r.puntaje, \"sin_dato\": r.puntaje is None}),",
     "                        {\"valor\": r.puntaje or 0.0, \"sin_dato\": False}),"),
    ("vistas: las marcas del grupo salen sin ordenar", VIS,
     "sorted(r.marcas, key=lambda m: (-m[1], nombre_de(m[0])))",
     "list(r.marcas)"),
    ("vistas: las categorias de la marca se ofrecen con una sola", VIS,
     "    if len(filas) < 2:\n        return []",
     "    if len(filas) < 1:\n        return []"),
    ("vistas: la categoria actual no se marca", VIS,
     "\"actual\": f[\"category_id\"] == actual}",
     "\"actual\": False}"),
    # ── feedback ──
    ("feedback: la direccion pierde la categoria", FB,
     "        return (consulta.get(\"categoria\") or [None])[0]",
     "        return None"),
    # ── arranque ──
    ("arranque: el panel no recibe la jerarquia", MAIN,
     "        jerarquia=jerarquia,\n",
     ""),
    # ── front ──
    ("front: la direccion de la marca pierde la categoria", JS,
     "    const consulta = [cat.slice(1), ...extra].filter(Boolean).join(\"&\");",
     "    const consulta = [...extra].filter(Boolean).join(\"&\");"),
    ("front: la direccion de la celda pierde la categoria", JS,
     "superficie/${q(r.plataforma)}${cat}`;",
     "superficie/${q(r.plataforma)}`;"),
    ("front: la marca no lee la categoria de la direccion", JS,
     "             categoria: consulta.get(\"categoria\") || null,\n             vs: consulta.get(\"vs\") || null,",
     "             vs: consulta.get(\"vs\") || null,"),
    ("front: la celda no lee la categoria de la direccion", JS,
     "plataforma: partes[3],\n             categoria: consulta.get(\"categoria\") || null };",
     "plataforma: partes[3] };"),
    ("front: la lista abre la ficha sin categoria", JS,
     "  f.onclick = () => verMarca(m.brand_id,\n    m.en_varias_categorias ? m.category_id : null);",
     "  f.onclick = () => verMarca(m.brand_id);"),
    ("front: la lista manda categoria aunque sea una sola", JS,
     "    m.en_varias_categorias ? m.category_id : null);",
     "    m.category_id);"),
    ("front: sin otras categorías aparece un botón igual", JS,
     "    chips.append(nodo(\"span\", \"f-chip\", d.categoria.nombre));",
     "    chips.append(boton(\"f-chip\", d.categoria.nombre, () => {}));"),
    ("front: el boton de la categoria actual no se deshabilita", JS,
     "      b.disabled = !!c.actual;",
     "      b.disabled = false;"),
    ("front: el boton de otra categoria no navega con su categoria", JS,
     "c.actual ? null : () => verMarca(bid, c.id));",
     "c.actual ? null : () => verMarca(bid));"),
    ("front: el grupo no pinta su aviso", JS,
     "    dim.aviso ? nodo(\"p\", \"f-aviso\", dim.aviso) : null,",
     "    null,"),
    ("front: la fila de una marca del grupo no abre su ficha", JS,
     "boton(null, m.nombre, () => verMarca(m.brand_id)),",
     "boton(null, m.nombre, () => {}),"),
    ("front: la madre pura se pinta como ficha de categoria", JS,
     "  if (d.solo_grupo) return pintarGrupo(d);",
     ""),
    ("front: la celda no pide el dato con su categoria", JS,
     "    (cat ? `?categoria=${encodeURIComponent(cat)}` : \"\"));\n  /* Esta es la pantalla",
     "    \"\");\n  /* Esta es la pantalla"),
    ("front: la ficha no pide el dato con su categoria", JS,
     "  const d = await pedirUnaVez(`/api/marca/${encodeURIComponent(bid)}` + (cat ? `?categoria=${encodeURIComponent(cat)}` : \"\"));",
     "  const d = await pedirUnaVez(`/api/marca/${encodeURIComponent(bid)}`);"),
    ("front: la miga de la celda vuelve a la ficha sin categoria", JS,
     "    { t: d.nombre, ir: () => verMarca(bid, cat) },",
     "    { t: d.nombre, ir: () => verMarca(bid) },"),
    ("front: el boton de superficie no lleva la categoria", JS,
     "                             enVarias ? marca.category_id : null);",
     "                             null);"),
]


def _correr(tests) -> tuple[int, set[str], set[str]]:
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "-rA", *tests],
        cwd=RAIZ, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(RAIZ),
             "PYTHONDONTWRITEBYTECODE": "1", "PANEL_DIMENSION_VIVA": ""})
    salida = r.stdout + r.stderr
    fallados = set(re.findall(r"^(?:FAILED|ERROR) (\S+)", salida, re.M))
    pasados = set(re.findall(r"^PASSED (\S+)", salida, re.M))
    return r.returncode, fallados, pasados


def main() -> int:
    tests = TESTS
    codigo, fallados, todos = _correr(tests)
    if codigo != 0:
        print("La suite de base no está verde; no se muta sobre rojo:")
        print("\n".join(sorted(fallados)))
        return 2
    # Sin node el front no corre y sus mutantes saldrían vivos por ese motivo.
    if not any("front" in t for t in todos):
        print("!! los tests del front no corrieron (¿falta node?)")
        return 2
    # Todos los textos, ANTES de mutar nada: un mutante que no se aplica no
    # es un vivo, es un error del arnés.
    for nombre, archivo, original, _ in MUTANTES:
        n = (RAIZ / archivo).read_text(encoding="utf-8").count(original)
        if n != 1:
            print(f"!! {nombre}: el texto a mutar aparece {n} veces")
            return 2
    vistos_fallar: set[str] = set()
    vivos, muertos = [], []
    for nombre, archivo, original, mutado in MUTANTES:
        ruta = RAIZ / archivo
        texto = ruta.read_text(encoding="utf-8")
        try:
            ruta.write_text(texto.replace(original, mutado), encoding="utf-8")
            codigo, fallados, _ = _correr(tests)
        finally:
            ruta.write_text(texto, encoding="utf-8")
        if codigo != 0:
            muertos.append(nombre)
            vistos_fallar |= fallados
            print(f"muerto  {nombre}  ({len(fallados)} tests en rojo)")
        else:
            vivos.append(nombre)
            print(f"VIVO    {nombre}")
    nacidos_verdes = sorted(todos - vistos_fallar)
    print(f"\nmutantes: {len(muertos)} muertos de {len(MUTANTES)}; "
          f"vivos: {len(vivos)}")
    print(f"tests: {len(todos)} en total; vistos fallar "
          f"{len(todos & vistos_fallar)}; nacidos verdes {len(nacidos_verdes)}")
    for t in nacidos_verdes:
        print(f"  nacido verde: {t}")
    return 1 if vivos else 0


if __name__ == "__main__":
    sys.exit(main())
