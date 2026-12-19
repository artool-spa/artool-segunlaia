"""Arnés de mutación de la regla del holding (holding -> madre, una sola mención).

NO es un test: se corre a mano,

    PYTHONPATH=. python tests/scoring/mutacion_holding_madre.py [--solo ID] [--informe] [--regla9 | --parientes]

Reutiliza la mecánica de `mutacion_alias_v6.py`. «SOBREVIVE» = todo sigue en
verde: ahí falta un test.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "mutacion_alias_v6", Path(__file__).with_name("mutacion_alias_v6.py"))
V6 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(V6)

M = RAIZ / "segunlaia" / "scoring" / "menciones.py"
PROPIOS = "tests/scoring/test_holding_madre.py"
REGLA9 = "tests/scoring/test_regla9_equivoca.py"
PARIENTES = "tests/scoring/test_regla9_parientes.py"
V6.PROPIOS = PROPIOS
V6.TESTS = [PROPIOS, "tests/scoring/test_empresas_copec.py", REGLA9,
            PARIENTES]

# El pin por defecto sale del código, para que subir `MATCHER_VERSION` no deje
# a R8 y P9 aplicándose 0 veces (que algunos arneses cuentan como «vivos»).
sys.path.insert(0, str(RAIZ))
from segunlaia.scoring.menciones import MATCHER_VERSION as _DEFAULT  # noqa: E402

_PIN = f'MATCHER_VERSION = "{_DEFAULT}"'
_ANTERIOR = f'MATCHER_VERSION = "alias-v{int(_DEFAULT.removeprefix("alias-v")) - 1}"'

V6.MUTANTES = [
    ("H1", M, "suprimir_solapes=True, alias_por_categoria=True),",
     "suprimir_solapes=False, alias_por_categoria=True),",
     "alias-v6 no suprime solapes: «Grupo Falabella» acredita también a la hija"),
    ("H2", M, "suprimir_solapes=True, alias_por_categoria=True),",
     "suprimir_solapes=True, alias_por_categoria=False),",
     "alias-v6 no resuelve el alias compartido madre/hija"),
    ("H3", M, "                veces=len(aciertos),", "                veces=1,",
     "la madre nombrada dos veces cuenta una (veces deja de ser descriptivo)"),
    ("H4", M, "        if quedan and contenedoras and not perdonable and (",
     "        if False and (",
     "la hija suelta junto al holding ya no queda dudosa"),
    ("H5", M, "            for v in [b.name, *b.aliases]:\n                if aplicar_r2",
     "            for v in [b.name]:\n                if aplicar_r2",
     "los alias (incluido el del holding) no entran al patrón"),
    ("H6", M, "                    and (s, e) != (m.start(), m.end())\n",
     "                    and True\n",
     "contención no estricta: el alias idéntico se suprime entre marcas"),
    ("H7", M, "            primera = aciertos[0]", "            primera = aciertos[-1]",
     "la fila toma la última aparición, no la primera"),
    ("H8", M, "                dudosa_por=dudosas.get(brand_id),",
     "                dudosa_por=None,", "ninguna fila lleva dudosa_por"),
    ("H9", M, "            if len(ganan) == 1:", "            if len(ganan) >= 0:",
     "el alias compartido nunca queda dudoso"),
    # `alias-v7`: la hija en el nombre de su madre directa.
    ("H10", M, "        perdonable = par is not None\n",
     "        perdonable = False\n", "alias-v7 nunca perdona (igual a v6)"),
    ("H11", M, "                    perdonable = (_clave_de_nombre(m.group()) == nh and any(",
     "                    perdonable = (any(",
     "se perdona aunque lo suprimido sea un alias de la hija"),
    ("H12", M, "                        b == madre and _clave_de_nombre(c.group()) == nm",
     "                        b == madre",
     "se perdona aunque la madre aparezca por un alias"),
    ("H13", M, "                if perdonable:\n                    madre, nh, nm = par",
     "                if par is not None:\n                    madre, nh, nm = par",
     "solo cuenta la última aparición suprimida, no todas"),
    ("H14", M, "            if nh and nh != nm and re.search(",
     "            if nh and nh != nm and True or re.search(",
     "todo par madre/hija entra, contenga o no el nombre"),
    ("H15", M, "            madre = self._brands.get(b.marca_madre) if b.marca_madre else None",
     "            madre = self._brands.get(b.marca_madre) if b.marca_madre else None\n"
     "            while madre is not None and madre.marca_madre:\n"
     "                madre = self._brands.get(madre.marca_madre)",
     "la abuela cuenta como madre"),
    ("H16", M, '            partes.append("madre")', '            partes.append("madr")',
     "el token exp: de la perilla cambia"),
    ("H17", M, '            hija_en_nombre_de_madre="madre" in tokens,',
     "            hija_en_nombre_de_madre=False,",
     "la inversa del rótulo exp: pierde la perilla"),
    ("H18", M, "        perdon = (self.hija_en_madre\n"
               "                  if self._config.hija_en_nombre_de_madre else None)",
     "        perdon = self.hija_en_madre",
     "alias-v6 también perdona"),
    # `alias-v8`: la regla 9 exige que todas las vivas sean equívocas.
    ("R1", M, "or all(_equivoca(m, conts, variantes) for m in quedan)):",
     "or any(_equivoca(m, conts, variantes) for m in quedan)):",
     "basta una viva equívoca para la duda (all -> any)"),
    ("R2", M, 'patron = re.compile(rf"(?<!\\w){re.escape(clave)}(?!\\w)")',
     "patron = re.compile(re.escape(clave))",
     "cabe como subcadena, sin guardas de palabra"),
    ("R3", M, "return any(patron.search(v) for b in contenedoras\n",
     "return any(patron.search(v) for b in variantes\n",
     "variantes de todas las marcas del universo, no de las contenedoras"),
    ("R4", M, "        variantes = (self.variantes\n"
              "                     if self._config.duda_solo_si_equivoca else None)",
     "        variantes = self.variantes",
     "la regla nueva activa también en alias-v6 y alias-v7"),
    ("R5", M, "    clave = _clave_de_nombre(m.group())", "    clave = m.group()",
     "el texto de la aparición no se pliega ni pasa a minúscula"),
    ("R6", M, "                k for k in (_clave_de_nombre(v) for v in [b.name, *b.aliases])",
     "                k for k in (_clave_de_nombre(v) for v in [b.name])",
     "solo el nombre de la contenedora, sin sus alias"),
    ("R7", M, "        conts = {b for _, b in contenedoras}",
     "        conts = {brand_id}",
     "se compara contra la propia marca y no contra sus contenedoras"),
    ("R8", M, _PIN, 'MATCHER_VERSION = "alias-v7"',
     "el default vuelve a alias-v7"),
    ("R9", M, "                              duda_solo_si_equivoca=True),",
     "                              duda_solo_si_equivoca=False),",
     "alias-v8 sin la perilla (misma config que alias-v7)"),
    ("R10", M, '            partes.append("equivoca")', '            partes.append("equivoc")',
     "el token exp: de la perilla cambia"),
    ("R11", M, '            duda_solo_si_equivoca="equivoca" in tokens,',
     "            duda_solo_si_equivoca=False,",
     "la inversa del rótulo exp: pierde la perilla"),
    # `alias-v9`: entre parientes se cuentan ambas apariciones.
    ("P1", M, "                    and b not in familia]",
     "                    ]", "los parientes vuelven a suprimirse (igual a v8)"),
    ("P2", M, "        parientes = (self.parientes\n"
              "                     if self._config.parientes_cuentan_ambas else None)",
     "        parientes = self.parientes", "alias-v8 también deja de suprimir parientes"),
    ("P3", M, "            m = madre[m]\n", "            m = None\n",
     "solo la madre directa: abuela y bisabuela dejan de ser parientes"),
    ("P4", M, "            familia[m].add(b)\n", "",
     "la relación deja de ser simétrica: la madre no ve a sus hijas"),
    ("P5", M, "            familia[b].update(x for x in grupo if x != b)",
     "            pass", "las hermanas dejan de ser parientes"),
    ("P6", M, "        if m in madre:\n            hijas.setdefault(m, []).append(b)",
     "        if m:\n            hijas.setdefault(m, []).append(b)",
     "dos huérfanas de la misma madre ausente pasan a ser hermanas"),
    ("P7", M, "                if any(_contiene(x, y) or _contiene(y, x)",
     "                if True or any(_contiene(x, y) or _contiene(y, x)",
     "todo pariente entra, comparta texto o no"),
    ("P8", M, "                if any(_contiene(x, y) or _contiene(y, x)",
     "                if any(_contiene(x, y)",
     "solo una dirección de contención"),
    ("P9", M, _PIN, _ANTERIOR,
     "el default retrocede una generación"),
    ("P10", M, "                              parientes_cuentan_ambas=True),",
     "                              parientes_cuentan_ambas=False),",
     "alias-v9 sin la perilla"),
    ("P11", M, '            partes.append("parientes")', '            partes.append("parient")',
     "el token exp: de la perilla cambia"),
    ("P12", M, '            parientes_cuentan_ambas="parientes" in tokens,',
     "            parientes_cuentan_ambas=False,",
     "la inversa del rótulo exp: pierde la perilla"),
    ("P13", M, "    return corta != larga and bool(",
     "    return bool(", "una variante idéntica cuenta como contenida"),
    ("P14", M, '        re.search(rf"(?<!\\w){re.escape(corta)}(?!\\w)", larga))',
     "        corta in larga)", "contenida como subcadena, sin guardas de palabra"),
]

if "--parientes" in sys.argv:
    # Solo los mutantes de `alias-v9`; «vistos fallar» cuenta los de PARIENTES.
    V6.PROPIOS = PARIENTES
    V6.MUTANTES = [m for m in V6.MUTANTES if m[0].startswith("P")]
elif "--regla9" in sys.argv:
    # Solo los mutantes de «vistos fallar» cuenta los de REGLA9.
    V6.PROPIOS = REGLA9
    V6.MUTANTES = [m for m in V6.MUTANTES if m[0].startswith("R")]

if __name__ == "__main__":
    raise SystemExit(V6.main())
