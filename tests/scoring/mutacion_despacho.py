"""Arnés de mutación del despacho del juicio de anclas (`--seco`, `--tope-usd`,
`--solo-faltantes-indice`, `--matcher-version`).

NO es un test: se corre a mano, de a uno,

    PYTHONPATH=. python tests/scoring/mutacion_despacho.py [--solo ID] [--informe]

Reutiliza la mecánica de `mutacion_alias_v6.py`. «SOBREVIVE» = todo sigue en
verde: ahí falta un test. «el texto a mutar aparece 0 veces» NO es un
sobreviviente: el mutante no se aplicó y hay que re-apuntarlo.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "mutacion_alias_v6", Path(__file__).with_name("mutacion_alias_v6.py"))
V6 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(V6)

PI = RAIZ / "scripts" / "polaridad_piloto.py"
DA = RAIZ / "scripts" / "dimension_alpha.py"
PROPIOS = "tests/scoring/test_polaridad_despacho.py"
V6.PROPIOS = PROPIOS
V6.TESTS = [PROPIOS, "tests/scoring/test_confiabilidad_signo.py",
            "tests/scoring/test_fuga_de_secretos.py"]

V6.MUTANTES = [
    ("D1", PI, "traer(list(reactivos), args.matcher_version)",
     "traer(list(reactivos))", "la selección ignora el matcher pedido"),
    ("D2", PI, "traer(args.reactivos, args.matcher_version), frozenset()",
     "traer(args.reactivos), frozenset()", "sin flag, el matcher se ignora"),
    ("D16", PI, 'ap.add_argument("--matcher-version", required=True,',
     'ap.add_argument("--matcher-version", default=MATCHER,',
     "el matcher tiene default silencioso"),
    ("D3", PI, "if c.response_id in resp]", "if True]",
     "--solo-faltantes trae todas las respuestas"),
    ("D4", PI, "    exigidas = frozenset(faltan)\n    resp = {r for r, _, _ in exigidas}",
     "    exigidas = frozenset(faltan)\n    resp = {r for r, _, _ in list(exigidas)[:1]}",
     "solo la primera ancla exigida entra"),
    ("D5", PI, "    if exigidas - vistas:", "    if False:",
     "una ancla exigida fuera de lo traído pasa en silencio"),
    ("D6", PI, "    if args.seco:\n        print(\"\\n  --seco",
     "    if False:\n        print(\"\\n  --seco", "--seco sigue hasta despachar"),
    ("D7", PI, "    if args.tope_usd is not None and plan[\"total_usd\"] > args.tope_usd:",
     "    if False:", "el tope no aborta"),
    ("D8", PI, "plan[\"total_usd\"] > args.tope_usd", "plan[\"total_usd\"] >= 1e9",
     "el tope nunca se cumple"),
    ("D9", PI, "        return 3\n", "        return 0\n",
     "el aborto por tope sale con código 0"),
    ("D10", PI, "        usd = P.costo_usd(ti, to, juez, batch=True, llamadas=n)",
     "        usd = P.costo_usd(ti, to, juez, batch=False, llamadas=n)",
     "el costo batch se calcula como directo"),
    ("D11", PI, "            if not falta(caso, orden, juez, pagado):\n                continue\n            n += 1",
     "            n += 1", "el plan cobra lo ya pagado"),
    ("D12", PI, "            menciones += len(orden)", "            menciones += 1",
     "las anclas por juez se cuentan por respuesta"),
    ("D13", PI, "    if args.despachar or args.seco:", "    if args.despachar:",
     "--seco solo no hace nada"),
    ("D14", DA, "    if faltan_out is not None:\n        faltan_out.extend(faltan)\n        return salida\n",
     "    if faltan_out is not None:\n        faltan_out.extend(faltan[:1])\n        return salida\n",
     "faltan_out trae solo una"),
    ("D15", DA, "    if faltan_out is not None:\n        faltan_out.extend(faltan)\n        return salida\n",
     "    if faltan_out is not None:\n        faltan_out.extend(faltan)\n",
     "con faltan_out también levanta"),
]

if __name__ == "__main__":
    import sys
    sys.exit(V6.main())
