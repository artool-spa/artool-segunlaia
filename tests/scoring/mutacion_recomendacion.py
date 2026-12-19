"""Arnés de mutación de D3 (`rec-f1`, juez, vista y lectura).

NO es un test: se corre a mano, de a uno (nunca en paralelo con otro arnés),

    PYTHONPATH=. python tests/scoring/mutacion_recomendacion.py [--solo ID] [--informe]

Reutiliza la mecánica de `mutacion_alias_v6.py`. «SOBREVIVE» = todo sigue en
verde: ahí falta un test. «el texto a mutar aparece 0 veces» NO es un
sobreviviente: el mutante no se aplicó y hay que re-apuntarlo. Los mutantes de
la vista (R3x) solo mueren con BigQuery (`test_recomendacion_vista_viva.py`).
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
RE = S / "recomendacion.py"
RJ = S / "recomendacion_juez.py"
RB = S / "recomendacion_bq.py"
FO = S / "formula.py"
VI = S / "visibilidad.py"
DA = RAIZ / "scripts" / "dimension_alpha.py"
VA = RAIZ / "scripts" / "visibilidad_alpha.py"
JS = RAIZ / "scripts" / "recomendacion_jueces.py"
PROPIOS = "tests/scoring/test_recomendacion_formula.py"
V6.PROPIOS = PROPIOS
V6.TESTS = [PROPIOS, "tests/scoring/test_oraculo_d3.py",
            "tests/scoring/test_recomendacion_juez.py",
            "tests/scoring/test_recomendacion_vista_viva.py",
            "tests/scoring/test_recomendacion_lectura.py",
            "tests/scoring/test_formula.py",
            "tests/scoring/test_rec_f3.py"]

V6.MUTANTES = [
    # --- cálculo (recomendacion.py)
    ("R1", RE, "        grupos.setdefault(etq, set()).add(b)",
     "        grupos.setdefault(\"todas\", set()).add(b)",
     "la posición se cuenta entre todas las marcas, no por etiqueta"),
    ("R2", RE, "            salida[b] = (pts * signo, pres)",
     "            salida[b] = (pts, pres)", "el signo no se aplica"),
    ("R3", RE, "            salida[b] = (pts * signo, pres)",
     "            salida[b] = (pts * signo, pres * abs(signo))",
     "una neutra no tiene presencia"),
    ("R4", RE, "        if signo is None:\n            salida[b] = None",
     "        if signo is None:\n            salida[b] = (0, 0)",
     "pendiente vale 0 en vez de quedar fuera"),
    ("R5", RE, "        if signo is None:\n            salida[b] = None\n            continue\n",
     "        if signo is None:\n            signo = 0\n",
     "pendiente ocupa posición"),
    ("R6", RE, "            salida[b] = formula.ausente\n            continue",
     "            continue", "una marca ausente no aporta 0"),
    ("R8", RE, "        vis = sum(p[b].visibilidad for p in partes) / n",
     "        vis = partes[-1][b].visibilidad",
     "solo cuenta el último reactivo"),
    ("R9", RE, "        rs = [r for r in usables if r.reactivo_id == reactivo]",
     "        rs = usables", "los reactivos no se separan"),
    ("R10", RE, "        if not rs:\n            raise ErrorVisibilidad(",
     "        if not rs:\n            continue\n            raise ErrorVisibilidad(",
     "un reactivo sin respuestas se ignora"),
    ("R11", RE, "    if ajenos:\n", "    if False:\n",
     "reactivo ajeno entra al cálculo"),
    ("R12", RE, "        if b not in respuesta.polaridades:\n",
     "        if False:\n", "mención sin etiqueta no levanta con mensaje"),
    ("R13", RE, "            num_v += w * sum(p for p, _ in valores) / len(valores)",
     "            num_v += sum(p for p, _ in valores) / len(valores)",
     "sin pesos por superficie"),
    ("R14", RE, "            prominencia=None if pres == 0 else vis / pres * 100.0,",
     "            prominencia=None if pres == 0 else vis,",
     "prominencia no derivada"),
    ("R15", RE, "        pres = sum(p[b].presencia_efectiva for p in partes) / n",
     "        pres = partes[0][b].presencia_efectiva",
     "la presencia sale de un solo reactivo"),
    # --- regla y rótulo (formula.py)
    ("R20", FO, "        if etiqueta not in dominio:\n",
     "        if False:\n", "etiqueta de otro reactivo pasa"),
    ("R21", FO, "        if self.regla_etiqueta is not None:\n"
                "            d[\"regla_etiqueta\"] = self.regla_etiqueta.como_dict()",
     "        d[\"regla_etiqueta\"] = (None if self.regla_etiqueta is None else\n"
     "                                self.regla_etiqueta.como_dict())",
     "la clave entra siempre: cambia la huella de conf-f3 y vis-f3"),
    ("R22", FO, "            d[\"categorias\"] = list(self.categorias)\n        if self.jueces:",
     "            pass\n        if self.jueces:", "las categorías no entran en la huella"),
    ("R23", FO, "                  \"recomendacion_espontanea\": rec_f7}",
     "                  }", "D3 sin fórmula en el mapa"),
    ("R24", FO, "        regla_etiqueta=_etiqueta_rec(),\n",
     "", "rec-f1 sin regla de etiqueta (se calcula como Visibilidad)"),
    ("R47", FO, "        regla_etiqueta=_etiqueta_rec(),\n",
     "        regla_etiqueta=_etiqueta_rec() if escenario == \"D\" else None,\n",
     "otro escenario pierde la regla"),
    ("R25", FO, "        excluidas=(RJ.PENDIENTE,),\n        posicion=",
     "        excluidas=(),\n        posicion=",
     "pendiente sin regla"),
    # --- juez (recomendacion_juez.py)
    ("R26", RJ, '    "neutra": 0,\n', '    "neutra": 1,\n', "neutra suma"),
    ("R27", RJ, '    "desaconsejada": -1, "evitar": -1,',
     '    "desaconsejada": -1, "evitar": 0,', "evitar vale 0"),
    ("R28", RJ, "    if len(out) != n_menciones:\n", "    if False:\n",
     "salida con índices faltantes se acepta"),
    ("R29", RJ, "        if et not in validas:\n", "        if False:\n",
     "etiqueta fuera de dominio entra"),
    ("R30", RJ, '    return f"rec-{juez.identidad}-{v}+p-{PROMPT_SHA}"',
     '    return f"rec-{juez.identidad}-{v}"', "el prompt no entra al rótulo"),
    ("R31", RJ, "        return Consenso(PENDIENTE, motivo, False)",
     "        return Consenso(ganadoras[0], None, False)",
     "empate elige una etiqueta"),
    # --- vista (recomendacion_bq.py, con BigQuery)
    ("R32", RB, "  WHERE {filtro_jueces}\n", "  WHERE TRUE\n",
     "vota cualquier juez"),
    ("R33", RB, "    AND ({dominio})\n", "    AND TRUE\n",
     "etiqueta fuera de dominio vota"),
    ("R34", RB, "         IF(b.n_jueces >= 2 AND t.empatadas = 1, t.ganadora, 'pendiente')",
     "         IF(b.n_jueces >= 1 AND t.empatadas = 1, t.ganadora, 'pendiente')",
     "un solo juez decide"),
    ("R35", RB, "  QUALIFY ROW_NUMBER() OVER (PARTITION BY ancla_id\n"
                "                             ORDER BY decidido_en DESC) = 1",
     "  QUALIFY ROW_NUMBER() OVER (PARTITION BY ancla_id\n"
     "                             ORDER BY decidido_en ASC) = 1",
     "gana la primera revisión, no la última"),
    # --- lectura (dimension_alpha.py, visibilidad_alpha.py, visibilidad.py)
    ("R40", DA, "SELECT response_id, brand_id, pos_char, etiqueta AS polaridad,",
     "SELECT response_id, brand_id, pos_char, 'neutra' AS polaridad,",
     "no lee la etiqueta"),
    ("R41", DA, "       mencion_eliminada\nFROM `{project}.{dataset}.{vista_de(formula)}`",
     "       mencion_eliminada\nFROM `{project}.{dataset}.polaridad_consenso_vigente`",
     "D3 lee la vista de polaridad"),
    ("R42", DA, "    if formula is not None and formula.regla_etiqueta is not None:\n",
     "    if False:\n", "D3 lee la polaridad"),
    ("R43", DA, "    return {c: v for c, v in por_categoria.items() if c in cats}",
     "    return por_categoria", "D3 se calcula en todas las categorías"),
    ("R44", DA, "    if formula.regla_etiqueta is not None:\n        # D3:",
     "    if False:\n        # D3:", "D3 no adjunta etiquetas"),
    ("R45", VA, "            grupos_lista=grupos, reactivo_id=d[\"reactivo_id\"])))",
     "            grupos_lista=grupos)))", "el corpus no trae el reactivo"),
    # --- rec-f3: alcance fuera de la huella
    ("R50", FO, "        if self.categorias:\n            d[\"categorias\"] = list(self.categorias)",
     "        if True:\n            d[\"categorias\"] = list(self.categorias)",
     "la lista vacía entra a la huella"),
    ("R51", FO, "        categorias=RJ.CATEGORIAS_REC_F1,",
     "        categorias=RJ.CATEGORIAS,", "rec-f1/rec-f2 cambian de huella"),
    ("R52", FO, "                   regla_etiqueta=replace(f.regla_etiqueta, categorias=()),",
     "                   regla_etiqueta=f.regla_etiqueta,",
     "rec-f3 conserva la lista en la huella"),
    ("R53", DA, "    cats = set(formula.regla_etiqueta.categorias or RJ.CATEGORIAS)",
     "    cats = set(formula.regla_etiqueta.categorias or RJ.CATEGORIAS_REC_F1)",
     "rec-f3 calcula solo las 12"),
    ("R54", JS, "                               list(categorias or RJ.CATEGORIAS))]))",
     "                               list(RJ.CATEGORIAS))]))",
     "--categorias no acota el despacho"),
    ("R46", VI, "    if formula.regla_etiqueta is not None:\n        # D3:",
     "    if False:\n        # D3:", "visibilidad no delega en D3"),
]

if __name__ == "__main__":
    raise SystemExit(V6.main())
