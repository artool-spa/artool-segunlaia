"""Mutación de la regla «Sin menciones» (puesto recalculado entre las nombradas).

    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_sin_menciones.py
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_sin_menciones.py --solo 7
    PYTHONPATH=. .venv/bin/python tests/api/panel/mutacion_sin_menciones.py --seco

Aplica cada mutante sobre el archivo real, corre `test_sin_menciones.py` y
restaura el archivo SIEMPRE (`try/finally`). **No lanza navegador**: el front
se ejecuta con `node` y un DOM mínimo. `--seco` solo comprueba que cada texto
original aparece EXACTAMENTE una vez, sin tocar nada ni correr tests; `--solo
ID` aplica uno y muestra cuántas veces aparece el texto mutado (un vivo con
«0 veces» no se aplicó). Modifica el árbol: no correr en un checkout compartido.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
P = "segunlaia/api/panel/"
SM, STORE, VIS, JS = (P + "sin_menciones.py", P + "store.py", P + "vistas.py",
                      P + "static/rubros.js")
APP, APPJS = P + "app.py", P + "static/app.js"
TESTS = ["tests/api/panel/test_sin_menciones.py"]

MUTANTES = [
    # ── el cálculo ──
    ("cálculo: todas cuentan como nombradas", SM,
     'if f["brand_id"] in nombradas}', 'if True}'),
    ("cálculo: la sin menciones conserva el puesto", SM,
     '                "posicion_categoria": None,', '                "posicion_categoria": 99,'),
    ("cálculo: el N cuenta todas las filas", SM,
     '"marcas_con_menciones": len(con),\n            }\n        else:',
     '"marcas_con_menciones": len(filas),\n            }\n        else:'),
    ("cálculo: la sin menciones conserva percentil", SM,
     '"percentil_en_categoria": None,', '"percentil_en_categoria": 50.0,'),
    ("cálculo: el empate se decide con un decimal", SM,
     "DECIMALES_DEL_PUESTO = 4", "DECIMALES_DEL_PUESTO = 0"),
    ("cálculo: el puesto salta distinto", SM,
     "        posicion[b] = mejores + 1\n", "        posicion[b] = mejores + 2\n"),
    ("cálculo: el percentil usa rango entero", SM,
     "        rango = mejores + 1 + len(iguales) / 2.0\n", "        rango = mejores + 1\n"),
    # ── lo que decide el equipo ──
    ("decisión: el de cuenta todas las marcas", SM,
     "DE_CUENTA_SOLO_CON_MENCIONES = True", "DE_CUENTA_SOLO_CON_MENCIONES = False"),
    ("decisión: otro rótulo", SM, 'ROTULO = "Sin menciones"', 'ROTULO = "Sin dato"'),
    # ── la consulta ──
    ("consulta: sin filtro de reactivos", SM,
     "        AND reactivo_id IN UNNEST(@reactivos)\n", "\n"),
    ("consulta: sin el matcher del pin", SM,
     "WHERE m.run_id = @run_id AND m.matcher_version = @matcher_version\n",
     "WHERE m.run_id = @run_id\n"),
    ("consulta: una marca nombrada en un rubro cuenta en todos", SM,
     "JOIN respuestas r USING (response_id)",
     "CROSS JOIN respuestas r"),
    ("consulta: cuenta menciones sin marca", SM,
     "        AND m.brand_id IS NOT NULL\n", "\n"),
    # ── el orden y la fila ──
    ("orden: las sin menciones no van al final", SM,
     "        bool(f.get(\"sin_menciones\")),\n        0 if", "        False,\n        0 if"),
    ("fila: una fila fuera del cálculo pasa en silencio", SM,
     "        raise LookupError(", "        return fila\n        raise LookupError("),
    # ── el store ──
    ("store: BigQuery no aplica la regla en el ranking", STORE,
     "        return self._con_sin_menciones(filas, ordenar=True)\n\n    def _con_sin_menciones(self, filas: list[dict], *,\n                           ordenar: bool = False) -> list[dict]:\n        \"\"\"Las filas con",
     "        return filas\n\n    def _con_sin_menciones(self, filas: list[dict], *,\n                           ordenar: bool = False) -> list[dict]:\n        \"\"\"Las filas con"),
    ("store: BigQuery no aplica la regla en la ficha", STORE,
     "        visibles = self._con_sin_menciones(filas)\n        return visibles[0] if visibles else None",
     "        return filas[0] if filas else None"),
    ("store: el cálculo no se guarda", STORE,
     "            self._sin_menciones = (self._reloj(), res)\n", "            pass\n"),
    ("store: el estático ignora la lista", STORE,
     '        if "sin_menciones" not in self._d and not any(', '        if True or not any('),
    ("store: el estático no ordena", STORE,
     "                sorted(filas, key=lambda f: (-f[\"puntaje\"], f[\"nombre\"])),\n                ordenar=True)",
     "                sorted(filas, key=lambda f: (-f[\"puntaje\"], f[\"nombre\"])),\n                ordenar=False)"),
    # ── las vistas ──
    ("vistas: la sin menciones no dice su rótulo", VIS,
     '            "texto": SM.ROTULO,\n            "detalle": (', '            "texto": None,\n            "detalle": ('),
    ("vistas: el puesto dice el total del rubro", VIS,
     "    de = SM.de_del_puesto(fila)\n    return {\n        \"puesto\": puesto,",
     "    de = fila.get(\"categoria_marcas\")\n    return {\n        \"puesto\": puesto,"),
    ("vistas: el percentil usa el total del rubro", VIS,
     '    de = fila.get("marcas_con_menciones", fila.get("categoria_marcas"))',
     '    de = fila.get("categoria_marcas")'),
    ("vistas: las bandas no separan a las sin menciones", VIS,
     "        if puesto is None and all(f.get(\"sin_menciones\")", "        if False and all(f.get(\"sin_menciones\")"),
    ("vistas: la banda dice el total del rubro", VIS,
     "        de_del_grupo = SM.de_del_puesto(grupo[0])", "        de_del_grupo = grupo[0].get(\"categoria_marcas\")"),
    ("vistas: el podio admite a las sin menciones", VIS,
     'if not b.get("sin_menciones")]\n    libres', 'if True]\n    libres'),
    ("vistas: la franja dibuja a las sin menciones", VIS,
     '        if not f.get("sin_menciones")]', "        ]"),
    ("vistas: la franja de una sin menciones se dibuja", VIS,
     '    if propia is not None and propia.get("sin_menciones"):', "    if False:"),
    ("vistas: la serie de atrás puede ser una sin menciones", VIS,
     '        if f.get("brand_id") != brand_id and not f.get("sin_menciones"):',
     '        if f.get("brand_id") != brand_id:'),
    ("vistas: la franja de la ficha no sabe quién es la propia", VIS,
     '        "ranking": ranking_de_categoria(ranking, fila),', '        "ranking": ranking_de_categoria(ranking),'),
    ("app: la franja de visibilidad no sabe quién es la propia", APP,
     '"ranking": vistas.ranking_de_categoria(filas_cat, f),', '"ranking": vistas.ranking_de_categoria(filas_cat),'),
    ("vistas: la cabecera no avisa", VIS, "    if sin:\n        texto +=", "    if False:\n        texto +="),
    ("vistas: rubros no declara la dimensión sin menciones", VIS,
     '"visibilidad": bool(f.get("sin_menciones")),', '"visibilidad": False,'),
    ("vistas: rubros declara confiabilidad al revés", VIS,
     '"confiabilidad": bool(conf.get(k, {}).get("sin_menciones")),',
     '"confiabilidad": not bool(conf.get(k, {}).get("sin_menciones")),'),
    ("vistas: rubros cuenta todas para el de", VIS,
     'dim: (sum(1 for m in c["marcas"] if not m["sin_menciones"][dim])',
     'dim: (len(c["marcas"])'),
    ("vistas: rubros ordena sin mirar las sin menciones", VIS,
     "    for f in SM.ordenar(list(visibilidad)):",
     "    for f in sorted(visibilidad, key=lambda f: -(f.get(\"puntaje\") or 0)):"),
    ("vistas: el comparador compara None con None", VIS,
     "    if (la_marca_encabeza and puesto is not None\n            and puesto",
     "    if (la_marca_encabeza and True\n            and puesto"),
    # ── el front ──
    ("front: las sin menciones se ordenan como las demás", JS,
     "m[col.id] !== undefined && !sinMenciones(m, col);", "m[col.id] !== undefined;"),
    ("front: las sin menciones llevan número", JS,
     "        if (!sinM) num.append(puesto(pos));", "        num.append(puesto(pos));"),
    ("front: la sin menciones muestra su cifra", JS,
     'sinM ? "Sin menciones" : cifra(f.v, col.signo)), barra);',
     'cifra(f.v, col.signo)), barra);'),
    ("front: el resumen dice el total del rubro", JS,
     "const deTexto = (c.de_texto && c.de_texto[col.id]) || `de ${total}`;", "const deTexto = `de ${total}`;"),
    ("front: la lista numera con el lugar y no con el puesto", JS,
     "        const pos = f.puesto || k + 1;", "        const pos = k + 1;"),
    ("front: el resumen no dice sin menciones", JS,
     '        if (sinM) dd.append(el("span", "cg-foco-n cg-foco-sin", "Sin menciones"));\n        else dd.append(',
     '        if (false) dd.append(el("span", "cg-foco-n cg-foco-sin", "Sin menciones"));\n        else dd.append('),
    # ── el texto del «de N» y el promedio ──
    ("texto: el de de una sola mencionada va en plural", SM,
     '"de 1 mencionada" if de == 1 else f"de las {de} mencionadas"',
     'f"de las {de} mencionadas"'),
    ("texto: el puesto entero no dice «mencionadas»", SM,
     '        return f"{puesto}º {de_texto(de)}"', '        return f"{puesto}º de {de}"'),
    ("texto: el de suelto dice marcas", SM,
     '        return "de 1 mencionada" if', '        return "de 1 marca" if'),
    ("promedio: BigQuery no excluye a las sin menciones", STORE,
     "            AND brand_id NOT IN UNNEST(@excluir)\n", "\n"),
    ("promedio: BigQuery excluye a nadie", STORE,
     "excluir=sorted(excluir),", "excluir=[],"),
    ("promedio: el estático no excluye", STORE,
     '                 and f["brand_id"] not in sin\n', "\n"),
    ("promedio: la cartera no excluye", STORE,
     "        sin = {b for c, b in self._d.get(\"sin_menciones\", [])\n               if c == category_id}",
     "        sin = set()"),
    # ── las marcas sin menciones en las tres dimensiones no se muestran ──
    ("ocultas: basta con una dimensión", APP,
     "        return frozenset.intersection(*conjuntos)", "        return frozenset.union(*conjuntos)"),
    ("ocultas: sin una dimensión se oculta igual", APP,
     "            if st is None:\n                return SM.OCULTAS_POR_DECISION\n            try:\n                filas = st.ranking(con_ocultas=True)",
     "            if st is None:\n                continue\n            try:\n                filas = st.ranking(con_ocultas=True)"),
    ("ocultas: la lista del rubro las trae", APP,
     "        filas = _visibles(store.ranking(category_id))\n        if not filas:",
     "        filas = store.ranking(category_id)\n        if not filas:"),
    ("ocultas: el N marcas del rubro cuenta todas", APP,
     '            "marcas": len(filas),\n            # La bajada', '            "marcas": filas[0]["categoria_marcas"],\n            # La bajada'),
    ("ocultas: la página de rubros las trae", APP,
     "                [f for f in _visibles(store.ranking()) if pasa(f[\"category_id\"])],",
     "                [f for f in store.ranking() if pasa(f[\"category_id\"])],"),
    ("ocultas: la ficha de una oculta se abre", APP,
     "                if (categoria, brand_id) in ocultas:\n                    return _a_la_lista_del_rubro(brand_id, categoria)",
     "                if False:\n                    return _a_la_lista_del_rubro(brand_id, categoria)"),
    ("ocultas: sin rubro no redirige", APP,
     "                if propias and not visibles:", "                if False:"),
    ("ocultas: sin rubro abre una oculta", APP,
     "                if visibles:\n                    categoria = visibles[0]", "                if False:\n                    categoria = visibles[0]"),
    ("ocultas: la ficha ofrece saltar a la oculta", APP,
     "             if (c[\"category_id\"], brand_id) not in ocultas], cid)", "             ], cid)"),
    ("ocultas: el comparador las ofrece", APP,
     "        filas = _visibles(store.ranking(cid))\n        miembros, ignoradas", "        filas = store.ranking(cid)\n        miembros, ignoradas"),
    ("ocultas: el selector cuenta todas", APP,
     "                c[\"marcas\"] = c[\"marcas\"] - n", "                c[\"marcas\"] = c[\"marcas\"]"),
    ("ocultas: la cabecera dice el total", VIS,
     "    de = len(filas)\n    sin = sum(", "    de = filas[0].get(\"categoria_marcas\")\n    sin = sum("),
    ("ocultas: el front no redirige", APPJS,
     "    return verCategoria(d.redirigir_a.categoria);", "    return null;"),
    # ── ocultas por decisión y rutas de datos ──
    ("decisión: Alsea sale de la lista de ocultas", SM,
     '    ("comida-rapida", "alsea-chile"),\n', ''),
    ("decisión: la lista editorial no oculta en la app", APP,
     "        return frozenset.intersection(*conjuntos) | SM.OCULTAS_POR_DECISION",
     "        return frozenset.intersection(*conjuntos)"),
    ("decisión: el store sigue devolviendo a la oculta (BigQuery)", STORE,
     "        filas = [f for f in filas if not SM.es_oculta_por_decision(\n            f.get(\"category_id\"), f.get(\"brand_id\"))]\n        if not any(",
     "        if not any("),
    ("decisión: la oculta cuenta en el puesto de las demás", SM,
     "        if es_oculta_por_decision(f[\"category_id\"], f[\"brand_id\"]):\n            continue\n",
     ""),
    ("decisión: el total del rubro la cuenta", SM,
     "            salida[\"categoria_marcas\"] = fila[\"categoria_marcas\"] - quitadas",
     "            salida[\"categoria_marcas\"] = fila[\"categoria_marcas\"]"),
    ("decisión: el promedio la cuenta (BigQuery)", STORE,
     "        ) | SM.ocultas_por_decision_en(category_id)", "        )"),
    ("decisión: el promedio la cuenta (estático)", STORE,
     "               if c == category_id} | SM.ocultas_por_decision_en(category_id)", "               if c == category_id}"),
    ("decisión: la ficha estática de la oculta se abre", STORE,
     "                visibles = self._con_sin_menciones([f])\n                return visibles[0] if visibles else None",
     "                return f"),
    ("rutas: la oculta entrega datos", APP,
     "        if oculta:\n            raise ApiError(\"not_found\", f\"No hay marca {brand_id!r}\")", "        pass"),
    ("rutas: el 404 ignora el rubro pedido", APP,
     "        if categoria is not None:\n            oculta = (categoria, brand_id) in ocultas",
     "        if False:\n            oculta = (categoria, brand_id) in ocultas"),
    ("rutas: basta con estar oculta en un rubro", APP,
     "            oculta = bool(propias) and all(\n                (c, brand_id) in ocultas for c in propias)",
     "            oculta = bool(propias) and any(\n                (c, brand_id) in ocultas for c in propias)"),
    ("rutas: la ficha da 404 en vez de desviar", APP,
     "        _exigir_marca(brand_id, permitir_oculta=True)", "        _exigir_marca(brand_id)"),
    ("rutas: la cartera no mira el rubro", APP,
     "        _exigir_categoria(categoria)\n        _exigir_marca(brand_id, categoria)\n        f = store.marca(brand_id, categoria)\n        if not f:\n            raise ApiError(\"not_found\", f\"No hay marca {brand_id!r}\"\n",
     "        _exigir_categoria(categoria)\n        _exigir_marca(brand_id)\n        f = store.marca(brand_id, categoria)\n        if not f:\n            raise ApiError(\"not_found\", f\"No hay marca {brand_id!r}\"\n"),
]


def _correr() -> bool:
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", *TESTS],
                       cwd=RAIZ, capture_output=True, text=True)
    return r.returncode == 0


def main() -> int:
    args = sys.argv[1:]
    seco = "--seco" in args
    solo = int(args[args.index("--solo") + 1]) if "--solo" in args else None
    # Un mutante cuyo texto original no aparece EXACTAMENTE una vez aborta.
    for i, (nombre, ruta, viejo, _nuevo) in enumerate(MUTANTES):
        n = (RAIZ / ruta).read_text().count(viejo)
        if n != 1:
            print(f"ABORTA · {i} · «{nombre}»: el texto original aparece {n} veces")
            return 2
    if seco:
        print(f"seco: {len(MUTANTES)} mutantes, cada texto original aparece una vez.")
        return 0
    if not _correr():
        print("la línea base NO está en verde; no se muta.")
        return 2
    vivos = []
    for i, (nombre, ruta, viejo, nuevo) in enumerate(MUTANTES):
        if solo is not None and i != solo:
            continue
        archivo = RAIZ / ruta
        original = archivo.read_text()
        try:
            archivo.write_text(original.replace(viejo, nuevo, 1))
            veces = archivo.read_text().count(nuevo)
            muerto = not _correr()
        finally:
            archivo.write_text(original)
        estado = "muerto" if muerto else f"VIVO (el texto mutado aparece {veces} veces)"
        print(f"{i:>2} · {nombre}: {estado}")
        if not muerto:
            vivos.append(i)
    print(f"\n{len(MUTANTES) if solo is None else 1} mutantes; vivos: {vivos or 'ninguno'}")
    return 1 if vivos else 0


if __name__ == "__main__":
    sys.exit(main())
