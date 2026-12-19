"""Mutación del exportador y de las reglas que agregó al contrato: cada regla
rota tiene que hacer fallar un test.

    python -m tests.paquete_de_datos.mutacion_exportar            # todos
    python -m tests.paquete_de_datos.mutacion_exportar --seco     # lista, no muta
    python -m tests.paquete_de_datos.mutacion_exportar --solo sal-impresa

Cada mutante reemplaza un texto que debe aparecer EXACTAMENTE una vez en
`exportar.py` (si no, se informa «no aplicado» y cuenta como falla del
arnés, no como mutante muerto). El archivo se restaura siempre, también si el
proceso recibe una señal.
"""
from __future__ import annotations

import signal
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
EXPORTAR = RAIZ / "segunlaia/paquete_de_datos/exportar.py"
ESQUEMA = RAIZ / "segunlaia/paquete_de_datos/esquema.py"
TESTS = "tests/paquete_de_datos/"

MUTANTES: list[tuple[str, str, str]] = [
    ("lista-blanca-vacia", "fuera = sorted(set(columnas) - permitidas)", "fuera = []"),
    ("registro-anidado-aceptado",
     'if getattr(f, "field_type", "") in ("RECORD", "STRUCT"):', "if False:"),
    ("ocultas-no-se-filtran", "oculta = lambda c, b: (c, b) in alcance.ocultas",
     "oculta = lambda c, b: False"),
    ("ocultas-sin-extra", "return frozenset({*SM.OCULTAS_POR_DECISION, *extra})",
     "return frozenset(SM.OCULTAS_POR_DECISION)"),
    ("ocultar-no-llega", "ocultas=ocultas_del_sitio_publico(args.ocultar))",
     "ocultas=ocultas_del_sitio_publico())"),
    ("ocultas-fuera-del-sql",
     'return sorted(f"{c}|{b}" for c, b in self.ocultas) or ["|"]', 'return ["|"]'),
    ("total-sin-descontar", 'f["categoria_marcas"] -= quitadas[f["category_id"]]', "pass"),
    ("gremio-interno", "    if gremio is None:\n        yield", "    if True:\n        yield"),
    ("sal-impresa", "    sal = secrets.token_bytes(32)\n",
     "    sal = secrets.token_bytes(32)\n    print(sal.hex())\n"),
    ("sal-fija", "    sal = secrets.token_bytes(32)\n", "    sal = b'0' * 32\n"),
    ("guardia-no-bloquea", 'if guardia["respuestas_sobre_umbral"]:', "if False:"),
    ("cobertura-sin-union", "        elif b > fin:\n            cubierto += b - fin",
     "        elif b > fin:\n            cubierto += b - a"),
    ("sin-posicion-gratis", "            sin_pos += n", "            sin_pos += 0"),
    ("tramos-sin-primera-oracion", 'for k in ("texto", "primera_oracion", "cita"):',
     'for k in ("texto", "cita"):'),
    ("tope-ignorado", "if total > tope_bytes:", "if False:"),
    ("seco-lee", "    if seco:\n        return res\n", ""),
    ("oficial-sin-duena", "            return cat, (duena, doc[\"tipo\"], doc[\"clave\"])",
     "            return cat, None"),
    ("puestos-de-la-tabla", 'f["posicion_categoria"] = a["posicion_categoria"]', "pass"),
    ("percentil-de-la-tabla", 'f["percentil_en_categoria"] = a["percentil_en_categoria"]', "pass"),
    ("grupo-sin-miembros-de-fuera", 'if x["brand_id"] in de_marca | miembros})', 'if x["brand_id"] in de_marca})'),
    ("sin-redirecciones", "redirecciones = {b: min(cs)[1] for b, cs in sorted(candidatas.items())}",
     "redirecciones = {}"),
    ("redireccion-al-peor", "redirecciones = {b: min(cs)[1]", "redirecciones = {b: max(cs)[1]"),
    ("resumen-cambiado", '"puntaje_max": _num(r["puntaje_max"]),', '"puntaje_max": _num(r["puntaje_medio"]),'),
    ("moderacion-fija", '"decisiones": moderacion.lee_decisiones,', '"decisiones": True,'),
    ("ocultas-opcionales", "add_mutually_exclusive_group(required=True)",
     "add_mutually_exclusive_group(required=False)"),
    ("universo-publicado", '"universo": vistas.universo_de_marcas(jerarquia.preguntables),',
     '"universo": vistas.universo_de_marcas({b: () for b in marcas}),'),
    ("en-varias-sin-guardia", "    if por_config != por_filas:\n        raise EnVariasDistinto(",
     "    if False:\n        raise EnVariasDistinto("),
    ("sobre-75-sin-contar", "sum(1 for v in vals if v > E.COBERTURA_DE_REFERENCIA)", "0"),
    ("sin-menciones-con-cero", '            if a["sin_menciones"]:\n                f["puntaje"] = None\n', ""),
    ("superficie-sin-menciones-con-cero", "                    s[\"puntaje\"] = None\n",
     "                    pass\n"),
    ("resumen-con-las-no-nombradas", "  AND CONCAT(category_id, '|', brand_id) IN (\n", "  AND TRUE OR CONCAT(category_id, '|', brand_id) IN (\n"),
]

#: Las reglas del contrato que agregó este frente, en el validador.
MUTANTES_ESQUEMA: list[tuple[str, str, str]] = [
    ("umbral-075", "UMBRAL_COBERTURA_POR_OMISION = 1.0", "UMBRAL_COBERTURA_POR_OMISION = 0.75"),
    ("prominencia-porcentaje", '"respuestas": INT, "presencia": Nulable(PCT), "prominencia": Nulable(NUM),',
     '"respuestas": INT, "presencia": Nulable(PCT), "prominencia": Nulable(PCT),'),
    ("prominencia-sup-porcentaje", '    "presencia": Nulable(PCT), "prominencia": Nulable(NUM),\n})',
     '    "presencia": Nulable(PCT), "prominencia": Nulable(PCT),\n})'),
    ("puestos-sin-revisar", '        _puestos(f"{d}.json", obj, errores)\n', ""),
    ("percentil-lineal", "        rango = mejores + 1 + len(iguales) / 2.0\n        out[b]",
     "        rango = mejores + 1\n        out[b]"),
    ("sin-menciones-con-puesto", "            if (f[\"posicion_categoria\"] is not None or f[\"empatada_con\"]",
     "            if (False"),
    ("sobre-75-sin-tope", 'if g["respuestas_sobre_75"] > g["respuestas_medidas"]:', "if False:"),
    ("oficiales-de-cualquiera", "    for b in sorted(con_oficiales - marcas - miembros):", "    for b in ():"),
    ("miembro-sin-declarar", "    for b in sorted(miembros - con_oficiales - sin):", "    for b in ():"),
    ("sin-oficiales-miente", "    for b in sorted(sin & con_oficiales):", "    for b in ():"),
    ("miembro-sin-nombre", "    for b in sorted((marcas | miembros) - set(g[\"nombres\"])):",
     "    for b in ():"),
    ("grupo-de-ajena", "    for b in g[\"del_grupo\"]:\n        if b not in marcas:",
     "    for b in g[\"del_grupo\"]:\n        if False:"),
    ("redirige-del-paquete", "        if b in marcas:\n            errores.append(f\"comunes/redirecciones",
     "        if False:\n            errores.append(f\"comunes/redirecciones"),
    ("redirige-fuera-del-manifiesto", "        if c not in rubros:\n            errores.append(f\"comunes/redirecciones",
     "        if False:\n            errores.append(f\"comunes/redirecciones"),
    ("oculta-con-datos", 'if (b in g["nombres"] or b in con_oficiales) and b not in miembros:', "if False:"),
    ("escribir-sin-canonizar", "    cualitativas = {b: canon(o) for b, o in cualitativas.items()}", ""),
    ("sin-menciones-con-puntaje", '        if vacio != ((f["category_id"], f["brand_id"]) in sin):', "        if False:"),
    ("superficie-sin-menciones-con-puntaje", '            if s.get("puntaje") is not None:', "            if False:"),
]


def correr(objetivo: Path, viejo: str, nuevo: str, original: str) -> str:
    if original.count(viejo) != 1:
        return f"NO APLICADO ({original.count(viejo)} apariciones)"
    objetivo.write_text(original.replace(viejo, nuevo), encoding="utf-8")
    try:
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider",
                            TESTS], cwd=RAIZ, capture_output=True, text=True, timeout=600)
    finally:
        objetivo.write_text(original, encoding="utf-8")
    return "muerto" if r.returncode != 0 else "VIVO"


def main(argv: list[str]) -> int:
    todos = [(EXPORTAR, *m) for m in MUTANTES] + [(ESQUEMA, *m) for m in MUTANTES_ESQUEMA]
    if "--seco" in argv:
        for _o, nombre, *_ in todos:
            print(nombre)
        return 0
    solo = argv[argv.index("--solo") + 1] if "--solo" in argv else None
    originales = {p: p.read_text(encoding="utf-8") for p in (EXPORTAR, ESQUEMA)}

    def restaurar(*_):
        for p, t in originales.items():
            p.write_text(t, encoding="utf-8")
        sys.exit(130)

    signal.signal(signal.SIGINT, restaurar)
    signal.signal(signal.SIGTERM, restaurar)
    malos = 0
    try:
        for objetivo, nombre, viejo, nuevo in todos:
            if solo and nombre != solo:
                continue
            res = correr(objetivo, viejo, nuevo, originales[objetivo])
            malos += res != "muerto"
            print(f"{nombre:28} {res}", flush=True)
    finally:
        for p, t in originales.items():
            p.write_text(t, encoding="utf-8")
    print(f"{malos} mutantes vivos o no aplicados")
    return 1 if malos else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
