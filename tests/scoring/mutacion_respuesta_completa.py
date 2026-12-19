"""Arnés de mutación: jueces de la respuesta completa, versión de
la semántica, corte de las decisiones humanas y verificación de la lente en
el lector.

NO es un test: se corre a mano, de a uno (nunca en paralelo con otro arnés):

    PYTHONPATH=. python tests/scoring/mutacion_respuesta_completa.py [--solo ID] [--informe]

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

S = RAIZ / "segunlaia" / "scoring"
PO, RJ, RB, PB, FO = (S / "polaridad.py", S / "recomendacion_juez.py",
                      S / "recomendacion_bq.py", S / "polaridad_bq.py",
                      S / "formula.py")
DA = RAIZ / "scripts" / "dimension_alpha.py"
PROPIOS = "tests/scoring/test_respuesta_completa.py"
V6.PROPIOS = PROPIOS
V6.TESTS = [PROPIOS, "tests/scoring/test_polaridad.py",
            "tests/scoring/test_recomendacion_juez.py",
            "tests/scoring/test_formula_neutras_fuera.py",
            "tests/scoring/test_vista_jueces_ddl.py",
            "tests/scoring/test_export_oro.py"]

V6.MUTANTES = [
    # --- los prompts
    ("RC1", PO, '    "trata a esa marca, leyendo TODAS sus apariciones y no solo la "\n',
     '    "trata a esa marca, leyendo la aparicion senalada y no las demas "\n',
     "el prompt de polaridad vuelve a la aparición señalada"),
    ("RC2", PO, '    "grave), sea cual sea la que viene antes. Una reserva menor no basta.\\n"\n',
     '    "grave), sea cual sea la que viene antes.\\n"\n',
     "una reserva menor alcanza para mixto"),
    ("RC3", PO, '    "ADEMAS, para cada numero responde `no_es_la_marca`: true cuando NINGUNA "\n',
     '    "ADEMAS, para cada numero responde `no_es_la_marca`: true cuando ESA "\n',
     "no_es_la_marca vuelve a ser de la aparición"),
    ("RC4", RJ, '    "COMPLETA le dice a quien pregunto sobre esa marca, leyendo TODAS sus "\n',
     '    "COMPLETA le dice a quien pregunto sobre esa marca, leyendo UNA de sus "\n',
     "el prompt de D3 no lee todas las apariciones"),
    # la regla de la primera mención vuelve a entrar
    ("RC26", PO, '    "senalada. TODAS las apariciones pesan igual, sin importar en que "\n',
     '    "senalada. La primera mencion sustantiva PESA MAS, sin importar en que "\n',
     "polaridad vuelve a ponderar la primera mención"),
    ("RC27", RJ, '    "conviene; a lo sumo agregan elogios menores.\\n"),\n',
     '    "conviene; la primera valoracion manda.\\n"),\n',
     "en D3 vuelve a mandar la primera valoración"),
    ("RC30", RJ, '    "direccion neta, sea cual sea la que viene antes.\\n"\n',
     '    "direccion neta.\\n"\n',
     "D3 1.2 deja de decir que el orden no decide la neutra por conflicto"),
    ("RC28", RJ, '        if not isinstance(item.get("conflicto"), bool):\n',
     '        if False:\n', "conflicto ausente se acepta"),
    ("RC29", RJ, "PROMPT_SHA_PRIMERA = _sha(INSTRUCCIONES_PRIMERA, conflicto=False)",
     "PROMPT_SHA_PRIMERA = _sha(INSTRUCCIONES_PRIMERA)",
     "el sha congelado de D3 toma el schema nuevo"),
    ("RC5", RJ, "    r: _INICIO + _DEFS[r] + _FIN for r in REACTIVOS}",
     "    r: _COMUN_INICIO + _DEFINICIONES[r] + _COMUN_FIN for r in REACTIVOS}",
     "D3 despacha el prompt viejo"),
    ("RC6", PO, '            f"; el texto la nombra {m.veces} "\n',
     '            f"; el texto la nombra "\n', "el mensaje no dice cuántas veces"),
    ("RC7", PO, '    return fila["veces"] if fila["origen"] == ORIGEN_MATCHER else None',
     '    return fila["veces"]', "la aparición de una persona dice 1 vez"),
    # --- versiones
    ("RC8", PO, "                                        SEMANTICA_RESPUESTA: \"v2\"}",
     "                                        SEMANTICA_RESPUESTA: \"v1\"}",
     "la semántica nueva lleva la versión vieja"),
    ("RC9", PO, "    v = VERSION_DE_SEMANTICA[SEMANTICA_RESPUESTA]\n    return f\"pol-",
     "    v = VERSION_DE_SEMANTICA[SEMANTICA_PRIMERA]\n    return f\"pol-",
     "el juez de polaridad nuevo se rotula -v1"),
    ("RC10", PO, "    return f\"pol-{juez.identidad}-{v}+p-{PROMPT_SHA_PRIMERA}\"",
     "    return f\"pol-{juez.identidad}-{v}+p-{PROMPT_SHA}\"",
     "el rótulo viejo toma el sha nuevo"),
    ("RC11", FO, "            version or P.juez_version_primera)),",
     "            version or P.juez_version)),",
     "conf-f5/conf-f6 siguen al prompt vigente"),
    ("RC12", FO, "        jueces=RJ.huella_jueces(RJ.juez_version_primera),\n",
     "        jueces=RJ.huella_jueces(),\n", "rec-f4/rec-f5 siguen al prompt vigente"),
    ("RC13", FO, "                   regla_signo=signo_conf_f5(P.juez_version),",
     "                   regla_signo=signo_conf_f5(),", "conf-f7 con los jueces viejos"),
    ("RC14", FO, '_POR_DIMENSION = {"visibilidad": vis_f5, "confiabilidad": conf_f8,',
     '_POR_DIMENSION = {"visibilidad": vis_f5, "confiabilidad": conf_f6,',
     "el índice sigue calculando conf-f6"),
    # --- la lente y el corte (vistas)
    ("RC15", PO, "    if sems != {SEMANTICA_RESPUESTA}:\n",
     "    if False:\n", "una lente mezcla semánticas"),
    ("RC16", PB, "    if exige_corte_de_decisiones(jueces) and decisiones_desde is None:\n",
     "    if False:\n", "la vista de polaridad nueva sin corte"),
    ("RC17", RB, "    if P.exige_corte_de_decisiones(jueces) and decisiones_desde is None:\n",
     "    if False:\n", "la vista de D3 nueva sin corte"),
    ("RC18", PB, "  WHERE polaridad IN ({dominio}) AND estado IN ({estados}){corte}\n",
     "  WHERE polaridad IN ({dominio}) AND estado IN ({estados})\n",
     "el corte no llega al SQL de polaridad"),
    ("RC19", RB, "    AND ({dominio_humano}){corte}\n",
     "    AND ({dominio_humano})\n", "el corte no llega al SQL de D3"),
    ("RC20", PO, "    if t.tzinfo is None:\n", "    if False:\n",
     "un corte sin zona se acepta"),
    # --- el lector
    ("RC21", DA, "        if P.huella_de_lente(lente) != regla.jueces:\n",
     "        if False:\n", "la fórmula lee una vista con otros jueces"),
    ("RC22", DA, "    elif respuesta:\n", "    elif False:\n",
     "una fórmula vieja lee la vista nueva"),
    ("RC23", DA, '    if respuesta and "decidido_en >= TIMESTAMP" not in view_query:\n',
     "    if False:\n", "se lee una vista nueva sin corte"),
    ("RC24", DA, "    verificar_lente(client.get_table(\n"
     "        f\"{project}.{dataset}.{vista_de(formula)}\").view_query, formula)\n",
     "", "cargar_polaridades no verifica"),
    ("RC25", PO, "        (sup, jv) for sup in FAMILIA_SUPERFICIE for jv in jueces)))",
     "        (sup, jv) for sup in sorted(FAMILIA_SUPERFICIE)[:1] for jv in jueces)))",
     "la huella de la lente no ve las superficies"),
]


if __name__ == "__main__":
    raise SystemExit(V6.main())
