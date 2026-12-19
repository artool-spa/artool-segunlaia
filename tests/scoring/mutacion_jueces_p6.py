"""Arnés de mutación de los jueces P6 y del re-juicio por lotes.

NO es un test: se corre a mano, de a uno (nunca en paralelo con otro arnés):

    PYTHONPATH=. python tests/scoring/mutacion_jueces_p6.py [--solo ID] [--informe]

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
PO, RJ, RB, FO, ME, RE = (S / "polaridad.py", S / "recomendacion_juez.py",
                          S / "recomendacion_bq.py", S / "formula.py",
                          S / "menciones.py", S / "rejuicio_p6.py")
GV = RAIZ / "scripts" / "ddl" / "generar_vista_respuesta_completa.py"
PROPIOS = "tests/scoring/test_jueces_p6.py"
V6.PROPIOS = PROPIOS
V6.TESTS = [PROPIOS, "tests/scoring/test_rejuicio_p6.py",
            "tests/scoring/test_menciones_sin_cambio.py"]

V6.MUTANTES = [
    # --- apariciones, marcado y verificación
    ("P1", PO, "        hits += [(a, n) for a, _ in apariciones_de(m)]\n",
     "        hits += [(apariciones_de(m)[0][0], n)]\n",
     "solo se marca la primera aparición"),
    ("P2", PO, "    if m.veces is not None and len(aps) != m.veces:\n",
     "    if False:\n", "no se verifica el conteo contra veces"),
    ("P3", PO, "    if ini != m.pos_char - 1 or answer_text[ini:fin] != m.mencion:\n",
     "    if ini != m.pos_char - 1:\n", "no se verifica la forma"),
    ("P4", PO, "        if not (0 <= a < b <= len(answer_text)) or a < previo:\n",
     "        if not (0 <= a < b <= len(answer_text)):\n",
     "se aceptan apariciones solapadas"),
    ("P5", PO, "    for a, n in sorted(hits, key=lambda h: (-h[0], -h[1])):\n",
     "    for a, n in sorted(hits, key=lambda h: (-h[0], h[1])):\n",
     "en el mismo offset el número mayor va primero"),
    ("P6", PO, "        if m.apariciones is not None:\n"
     "            verificar_apariciones(answer_text, m)\n", "",
     "marcar_todas no verifica"),
    ("P7", PO, "    formas = list(dict.fromkeys(answer_text[a:b] for a, b in aps))\n",
     "    formas = [m.mencion]\n", "la cabecera solo nombra la primera forma"),
    ("P8", PO, "    if m.apariciones is not None:\n        return m.apariciones\n",
     "    if m.apariciones is not None:\n        return m.apariciones[:1]\n",
     "apariciones_de devuelve solo la primera"),
    ("P9", ME, "        return {b: [(mapa[m.start()], mapa[m.end() - 1] + 1) for m in ms]\n",
     "        return {b: [(mapa[m.start()], mapa[m.end() - 1] + 1) for m in ms[:1]]\n",
     "MatcherAlias.apariciones devuelve solo la primera"),
    ("P24", ME, "        todos, _, _, mapa = self._aciertos(crudo, plataforma, sources,\n"
     "                                           categoria_id, raw_item)\n",
     "        todos, _, _, mapa = self._aciertos(crudo, plataforma, sources,\n"
     "                                           _OMITIDA, raw_item)\n",
     "apariciones ignora la categoría (regla 10)"),
    ("P25", ME, "            if self._config.alias_por_categoria and categoria_id is not _OMITIDA:\n",
     "            if False:\n", "menciones deja de aplicar la regla 10"),
    ("P26", ME, "            todos, dudosas = self._separar_solapes(todos)\n            tipos = {b: TIPO_NOMBRE_LARGO for b in dudosas}\n",
     "            tipos = {}\n",
     "menciones deja de aplicar las reglas 8 y 9"),
    # --- prompts, schemas, parseo, rótulo
    ("P10", PO, '    "- mixta: la elige o la propone para algún perfil y además advierte en "\n',
     '    "- mixta: la elige y además advierte en "\n', "cambia el texto de P6"),
    ("P11", PO, "    if r != \"1.2\":\n        c += [(\"aspectos_positivos\"",
     "    if r == \"1.3\":\n        c += [(\"aspectos_positivos\"",
     "1.4 sin aspectos"),
    ("P12", PO, "            if not ok or (enum and v not in enum):\n",
     "            if not ok:\n", "parsear_p6 no valida el dominio"),
    ("P13", PO, "    if len(out) != n_marcas:\n        faltan = sorted(set(range(1, n_marcas + 1)) - set(out))\n        raise SalidaIlegible(f\"faltan los índices {faltan}\")\n    return out\n\n\ndef juez_version_p6",
     "    return out\n\n\ndef juez_version_p6", "parsear_p6 acepta índices faltantes"),
    ("P14", PO, '    return f"pol-{juez.identidad}-{VERSION_P6}+p-{PROMPT_SHA_P6}"',
     '    return f"pol-{juez.identidad}-v2+p-{PROMPT_SHA_P6}"',
     "el rótulo de polaridad P6 no dice -v3"),
    ("P15", PO, '                        "responseSchema": schema_p6(r, openapi=True),\n',
     '                        "responseSchema": schema_p6(r),\n',
     "Gemini recibe el schema JSON y no el OpenAPI"),
    # --- D3 y fórmulas
    ("P16", RJ, "SIGNO_P6: dict[str, int] = {**SIGNO, MIXTA: 0}\n",
     "SIGNO_P6: dict[str, int] = {**SIGNO, MIXTA: 1}\n", "mixta suma"),
    ("P17", FO, "        dominios=tuple((r, RJ.ETIQUETAS_P6[r]) for r in RJ.REACTIVOS),\n",
     "        dominios=tuple((r, RJ.ETIQUETAS[r]) for r in RJ.REACTIVOS),\n",
     "rec-f7 con el dominio sin mixta"),
    ("P18", FO, "                   regla_signo=signo_conf_f5(\n"
     "                       P.juez_version_p6, fuente=f\"{PB.VISTA_P6}.polaridad\"),\n",
     "                   regla_signo=signo_conf_f5(\n"
     "                       P.juez_version, fuente=f\"{PB.VISTA_P6}.polaridad\"),\n",
     "conf-f8 con los jueces -v2"),
    ("P19", FO, '_POR_DIMENSION = {"visibilidad": vis_f5, "confiabilidad": conf_f8,',
     '_POR_DIMENSION = {"visibilidad": vis_f5, "confiabilidad": conf_f7,',
     "el índice sigue en conf-f7"),
    ("P20", RJ, "    return consenso(veredictos, reactivo_id, dominio_p6(reactivo_id))\n",
     "    return consenso(veredictos, reactivo_id)\n",
     "la mayoría de P6 con el dominio viejo"),
    ("P21", RB, '        f"WHEN \'{e}\' THEN {s}" for e, s in sorted(signos.items())) + " END"',
     '        f"WHEN \'{e}\' THEN {s}" for e, s in sorted(RJ.SIGNO.items())) + " END"',
     "la vista P6 sin signo para mixta"),
    ("P22", RB, "    etiquetas = etiquetas or RJ.ETIQUETAS\n",
     "    etiquetas = RJ.ETIQUETAS\n", "la vista P6 descarta los votos mixta"),
    ("P23", GV, "            RB.create_view_sql(project, dataset, jueces=RJ.lente_p6(),\n",
     "            RB.create_view_sql(project, dataset, jueces=RJ.lente(),\n",
     "el generador arma la vista de D3 con los jueces -v2"),
    # --- tope y estado
    ("T1", RE, "        if gastado + comprometido + lote.estimado_usd > tope_usd:\n",
     "        if gastado + lote.estimado_usd > tope_usd:\n",
     "el tope ignora lo comprometido en vuelo"),
    ("T2", RE, "        if gastado + comprometido + lote.estimado_usd > tope_usd:\n",
     "        if comprometido + lote.estimado_usd > tope_usd:\n",
     "el tope ignora lo gastado"),
    ("T3", RE, "        comprometido += lote.estimado_usd\n", "",
     "lo recién enviado no compromete el tope"),
    ("T4", RE, "    if est.huerfanos:\n", "    if False:\n",
     "un intento sin registro no bloquea"),
    ("T5", RE, "                 if k not in enviados and k not in fallidos}\n",
     "                 if k not in enviados}\n", "un fallo de envío queda huérfano"),
    ("T6", RE, "    for r in unicos.values():\n",
     "    for r in leer_jsonl(carpeta / \"resultados.jsonl\"):\n",
     "un lote bajado dos veces cuenta dos veces"),
    ("T7", RE, "                         and (j.nombre, c.response_id) not in pedidos\n",
     "", "se vuelve a pedir lo que está en vuelo"),
    ("T8", RE, "                         < max_intentos]\n", "                         < 10**6]\n",
     "sin límite de reintentos"),
    ("T9", RE, '                          "costo_usd": round(costo_real(juez, uso), 8),\n',
     '                          "costo_usd": 0.0,\n', "lo recogido no suma gasto"),
    ("T10", RE, "                       juez, batch=True, llamadas=1)\n",
     "                       juez, batch=False, llamadas=1)\n",
     "el costo real con precio sincrónico"),
    ("T11", RE, '                              "error": "sin_resultado", "etiquetas": None,\n',
     '                              "error": None, "etiquetas": None,\n',
     "una respuesta que no volvió cuenta como hecha"),
    ("T12", RE, "                k = RJ.consenso_p6(v, c.reactivo_id)\n",
     "                k = RJ.consenso(v, c.reactivo_id)\n",
     "las decisiones de D3 con el dominio viejo"),
    ("T13", RE, "                jv = P.juez_version_p6(juez)\n",
     "                jv = P.juez_version(juez)\n", "filas de 1.3 con el rótulo -v2"),
    ("T14", RE, "                if r[\"orden\"][i - 1] != m.brand_id:\n                    raise EstadoInconsistente(\n                        f\"{c.response_id}: el orden",
     "                if False:\n                    raise EstadoInconsistente(\n                        f\"{c.response_id}: el orden",
     "las decisiones no verifican el orden"),
    ("T15", RE, "            if del_matcher:\n                try:\n                    P.verificar_apariciones(texto, mc)\n",
     "            if False:\n                try:\n                    P.verificar_apariciones(texto, mc)\n",
     "armar no verifica (marcar_todas sigue verificando)"),
    ("T16", RE, "        if not problemas:\n            try:\n                P.marcar_todas(texto, caso.menciones)\n",
     "        if False:\n            try:\n                P.marcar_todas(texto, caso.menciones)\n",
     "armar no marca de prueba (la verificación propia sigue)"),
    # T15 y T16 sobreviven solos: son la misma compuerta dos veces (la
    # verificación propia y la de marcar_todas). Juntas tienen que morir.
    ("T17", RE, "            if del_matcher:\n                try:\n"
     "                    P.verificar_apariciones(texto, mc)\n"
     "                except P.AparicionesNoCuadran as e:\n"
     "                    problemas.append(str(e))\n            ms.append(mc)\n"
     "        caso = P.RespuestaCaso(\n"
     "            response_id=rid, run_id=run_id, reactivo_id=f[\"reactivo_id\"],\n"
     "            platform=f[\"platform\"], categoria=f[\"category_id\"],\n"
     "            answer_text=texto, menciones=tuple(ms),\n"
     "            matcher_version=matcher_version)\n        if not problemas:\n",
     "            ms.append(mc)\n"
     "        caso = P.RespuestaCaso(\n"
     "            response_id=rid, run_id=run_id, reactivo_id=f[\"reactivo_id\"],\n"
     "            platform=f[\"platform\"], categoria=f[\"category_id\"],\n"
     "            answer_text=texto, menciones=tuple(ms),\n"
     "            matcher_version=matcher_version)\n        if False:\n",
     "armar no verifica por ningún camino"),
    # --- alcance de las dimensiones
    ("A4", RAIZ / "scripts" / "dimension_alpha.py",
     "    if formula.regla_etiqueta is None or todas:\n",
     "    if formula.regla_etiqueta is None:\n",
     "alcance ignora `todas`"),
]


if __name__ == "__main__":
    raise SystemExit(V6.main())
