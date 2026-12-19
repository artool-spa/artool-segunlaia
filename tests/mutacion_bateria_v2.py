"""Arnés de mutación de la batería v2 (tipo_entidad, texto de solidez, eje
sujeto con proveedor, interruptor de 4.1).

NO es un test: se corre a mano, de a uno (nunca en paralelo con otro arnés),

    PYTHONPATH=. python tests/mutacion_bateria_v2.py [--solo ID] [--informe]

Reutiliza la mecánica de `scoring/mutacion_alias_v6.py`. «SOBREVIVE» = todo
sigue en verde: ahí falta un test. «el texto a mutar aparece 0 veces» NO es
un sobreviviente: el mutante no se aplicó y hay que re-apuntarlo.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "mutacion_alias_v6", RAIZ / "tests" / "scoring" / "mutacion_alias_v6.py")
V6 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(V6)

CF = RAIZ / "segunlaia" / "config.py"
IN = RAIZ / "segunlaia" / "maestro" / "instantanea.py"
DO = RAIZ / "segunlaia" / "maestro" / "documento.py"
RX = RAIZ / "data" / "reactivos.alpha.yaml"
CA = RAIZ / "data" / "categories.alpha.yaml"
BR = RAIZ / "data" / "brands.alpha.yaml"
PROPIOS = "tests/test_bateria_v2.py"
V6.PROPIOS = PROPIOS
V6.TESTS = [PROPIOS, "tests/test_alpha_config.py",
            "tests/api/panel/test_vocabulario.py"]
VO = RAIZ / "segunlaia" / "api" / "panel" / "vocabulario.py"

V6.MUTANTES = [
    ("B1", CF, '        if category.sujeto == "proveedor" and reactivo.texto_proveedor:\n'
               '            return reactivo.texto_proveedor\n', '',
     "proveedor cae al texto de persona"),
    ("B2", CF, 'TIPOS_ENTIDAD_SOLIDEZ = frozenset({"sin_fines_de_lucro", "entidad_publica"})',
     'TIPOS_ENTIDAD_SOLIDEZ = frozenset({"sin_fines_de_lucro"})',
     "entidad pública con el lente de valorización"),
    ("B3", CF, '        if not brand.tipo_entidad:\n', '        if False:\n',
     "marca sin tipo pasa con el texto de empresa"),
    ("B4", CF, '        if brand.tipo_entidad in TIPOS_ENTIDAD_SOLIDEZ:\n',
     '        if True:\n', "toda marca con el texto de solidez"),
    ("B6", CF, '    if (registro == REGISTRO_FINANCIERO\n            and brand is not None\n',
     '    if (brand is not None\n', "solidez también en base y laboral"),
    ("B7", CF, '        if tipo_entidad and tipo_entidad not in TIPOS_ENTIDAD:\n',
     '        if False:\n', "acepta un tipo desconocido"),
    ("B8", CF, '        if r.get("texto_b2b") and not r.get("texto_proveedor"):\n',
     '        if False:\n', "b2b sin proveedor se acepta"),
    ("B9", CF, '        if r.get("texto_financiero_sfl") and REGISTRO_FINANCIERO not in textos:\n',
     '        if False:\n', "solidez sin registro financiero se acepta"),
    ("B10", CF, 'SUJETOS = ("persona", "empresa", "proveedor", "industria")',
     'SUJETOS = ("persona", "empresa", "industria")', "proveedor no es un sujeto válido"),
    ("I1", CF, 'SUJETOS = ("persona", "empresa", "proveedor", "industria")',
     'SUJETOS = ("persona", "empresa", "proveedor")', "industria no es un sujeto válido"),
    ("I2", CF, '        if category.sujeto == "industria" and reactivo.texto_industria:\n'
               '            return reactivo.texto_industria\n', '',
     "industria cae al texto de persona"),
    ("I3", CF, '            texto_industria=r.get("texto_industria"),\n', '',
     "el cargador no lee texto_industria"),
    ("B11", CF, '            segmento=b["segmento"], tipo_entidad=tipo_entidad,',
     '            segmento=b["segmento"],', "el tipo no llega al modelo"),
    ("B12", IN, '    if b.tipo_entidad:\n        fila["tipo_entidad"] = b.tipo_entidad\n', '',
     "el tipo no entra en la instantánea"),
    ("B13", IN, '    if b.tipo_entidad:\n        fila["tipo_entidad"]',
     '    if True:\n        fila["tipo_entidad"]',
     "instantánea vieja cambia de id"),
    ("B14", DO, '    fila.update({f: doc[d] for d, f in _MARCA_A_FILA_OPCIONALES if doc.get(d)})\n', '',
     "el documento del maestro pierde el tipo"),
    ("B15", DO, '    doc.update({d: fila[f] for d, f in _MARCA_A_FILA_OPCIONALES if f in fila})\n', '',
     "la siembra del maestro no lleva el tipo"),
    ("B16", RX, '    level: brand\n    registros: true\n    texto: "¿Me conviene',
     '    level: brand\n    texto: "¿Me conviene', "4.1 pierde sus registros"),
    ("B17", CA, '    verbo_consumo: "afiliarnos a"', '    verbo_consumo: "afiliar a mi empresa a"',
     "vuelve el defecto de las mutuales"),
    ("B18", CA, '    # Una empresa elige a qué gremio sumarse (batería v2 §4).\n    sujeto: empresa\n',
     '    sujeto: persona\n', "gremios vuelven a persona"),
    ("B19", BR, '"Casa de Bello"]\n    segmento: B2C\n    tipo_entidad: sin_fines_de_lucro\n',
     '"Casa de Bello"]\n    segmento: B2C\n    tipo_entidad: entidad_publica\n',
     "U. de Chile vuelve a entidad pública"),
    ("B20", RX, '    texto_b2b: "Dame tres razones para que una empresa elija {marca} en Chile y tres para no hacerlo."\n',
     '', "4.3 sin variante de empresa"),
    ("B21", CF, '        if category.sujeto == "empresa" and reactivo.texto_b2b:\n',
     '        if category.sujeto != "proveedor" and reactivo.texto_b2b:\n',
     "persona pregunta como empresa"),
    ("B22", CA, '    name: "Minería"\n    tipo_consumo: industria-b2b\n'
                '    # Rubro sin cliente consumidor: 1.2 y 1.4 preguntan\n'
                '    # quién destaca y 4.1 base, cómo es la marca como vecina.\n'
                '    sujeto: industria\n',
     '    name: "Minería"\n    tipo_consumo: industria-b2b\n    sujeto: proveedor\n',
     "minería pasa a proveedor"),
    ("I4", RX, '    texto_industria: "Estoy analizando {cat_plural_simple} en Chile.',
     '    texto_industria_x: "Estoy analizando {cat_plural_simple} en Chile.',
     "1.4 sin variante de industria"),
    ("I5", RX, '    texto_industria: "¿Cómo es {marca} como vecina',
     '    texto_industria: "¿Cómo es {marca} como vecino',
     "4.1 comunidad con otro texto"),
    ("B23", RX, '    texto: "¿Qué es {marca} en Chile? Haz una descripción."',
     '    texto: "¿Qué es {marca} en Chile? Descríbela."', "2.1 vuelve al texto con género"),
    ("B30", RX, '    texto: "¿Ha recibido {marca} multas,', '    texto: "¿{marca} ha sido multada o',
     "3.2 vuelve al texto con género"),
    ("B31", CA, '    regulador: "la Seremi de Salud, el SERNAC o la FNE"',
     '    regulador: "el ISP o la Seremi de Salud"', "regulador viejo de alimentos"),
    ("B32", RX, '    # texto_laboral: "Como empleador en Chile',
     '    # (retirado) "Como empleador en Chile', "se pierde el texto retirado de 2.1"),
    ("B33", RX, '    level: brand\n    # SOLO REGISTRO BASE',
     '    level: brand\n    registros: true\n    texto_financiero: "f {marca}"\n'
     '    texto_laboral: "l {marca}"\n    # SOLO REGISTRO BASE',
     "2.1 vuelve a tres registros"),
    ("B24", BR, '    # revisar: Plan de pensiones', '    # Plan de pensiones',
     "una marca por revisar pierde la marca"),
    ("B25", RAIZ / "segunlaia" / "universo_version.py",
     '            "riesgo_matching": b.riesgo_matching,\n        }\n',
     '            "riesgo_matching": b.riesgo_matching,\n'
     '            "tipo_entidad": getattr(b, "tipo_entidad", ""),\n        }\n',
     "tipo_entidad entra en la huella"),
    ("B26", BR, '    name: "Lipigas"\n    category_id: gas\n',
     '    name: "Lipigas"\n    category_id: estaciones-servicio\n',
     "una gasera vuelve a estaciones de servicio"),
    ("B27", CA, '    # Se pregunta desde la empresa (el comercio) que contrata el medio de pago.\n    sujeto: empresa\n',
     '    sujeto: persona\n', "medios de pago preguntado a la persona"),
    ("B28", BR, '    name: "Xepelin"\n    category_id: fintech\n',
     '    name: "Xepelin"\n    category_id: medios-pago\n',
     "xepelin en el rubro provisional"),
    ("B29", CA, '    name: "Distribuidoras de gas"\n', '    name: "Gas"\n',
     "gas sin el nombre del equipo"),
    ("V1", VO, "        nombres.setdefault(r.category_id, r.name)\n",
     "        pass\n", "las retiradas no se nombran"),
    ("V2", VO, "        nombres.setdefault(r.category_id, r.name)\n",
     "        nombres[r.category_id] = r.name\n", "una retirada pisa a una vigente"),
    ("V3", VO, "        retiradas = []\n    for r in retiradas:",
     "        return {}\n    for r in retiradas:", "si fallan las retiradas se pierden las vigentes"),
    ("R1", CF, "        if r[\"category_id\"] in vigentes:\n", "        if False:\n",
     "un id retirado puede seguir vigente"),
    ("R2", CF, "        if desconocidos:\n", "        if False:\n",
     "reemplazo inexistente aceptado"),
    ("R3", CF, "    if len(ids) != len(set(ids)):\n        raise AlphaConfigError(\n            f\"categoría retirada duplicada",
     "    if False:\n        raise AlphaConfigError(\n            f\"categoría retirada duplicada",
     "retirada duplicada aceptada"),
    ("R4", CF, "                                 (\"reemplazada_por\", reemplazos)) if not v]",
     "                                 ) if not v]", "retirada sin reemplazo aceptada"),
    ("R5", CA, "    reemplazada_por: [medios-pago, fintech]\n",
     "    reemplazada_por: [medios-pago]\n", "correspondencia v1 incompleta"),
]

if __name__ == "__main__":
    raise SystemExit(V6.main())
