"""Las 22 marcas que la batería v2 sumó al universo.

Las fixtures de respuestas reales de `alpha-v1-20260919` se leyeron contra el
universo anterior. Las pruebas de regresión que las reproducen cargan el YAML
sin estas marcas; la huella y los conteos del universo vigente se prueban con
el YAML completo.
"""
MARCAS_BATERIA_V2 = frozenset({
    "mayorista-10", "central-mayorista", "erbi", "mundo", "virgin-mobile",
    "starlink", "directv", "cial-alimentos", "ideal", "mall-paseo-costanera",
    "casacostanera", "mall-sport", "chubb", "bnp-paribas-cardif",
    "reale-seguros", "banco-security", "banco-internacional",
    "clinica-sanatorio-aleman", "clinica-ciudad-del-mar",
    "universidad-austral-de-chile", "universidad-de-la-frontera", "redfarma"})
