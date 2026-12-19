"""Las 81 marcas que la selección del equipo sumó al universo en los 10
rubros nuevos (2026-11-20; las 9 últimas, de la versión 421, el 2026-11-21).

Las fixtures de respuestas reales que se leyeron contra el universo anterior
(de `alpha-v1-20260919` o de `beta-v1-20261119`) se reproducen cargando el
YAML sin estas marcas; la huella y los conteos del universo vigente se
prueban con el YAML completo.
"""
MARCAS_UNIVERSO_10_RUBROS = frozenset({
    # inmobiliarias (seleccionada en construcción; el equipo la dejó solo en
    # inmobiliarias el 2026-11-21)
    "ingevec",
    # consultoras-auditoras
    "bdo", "rsm-chile", "bcg", "mckinsey", "matrix-consulting",
    # energia-electrica (separada en tres rubros el 2026-12-03)
    "isa-interchile", "statkraft", "eepa",
    # estudios-abogados
    "ppu", "ferradanehme", "guerrero-olivos", "bofill-mir", "dla-piper-chile",
    "gutierrez-waugh-jimeno-asenjo", "garrigues-chile", "pellegrini-rencoret",
    "cms-carey-allende", "baker-mckenzie-chile", "ortuzar-vergara-boetsch",
    # farmaceuticas
    "laboratorios-andromaco", "roche", "laboratorio-bago", "bayer", "gsk",
    "novartis", "sanofi", "astrazeneca", "laboratorio-pasteur", "eurofarma",
    "grunenthal", "novo-nordisk", "msd", "merck", "laboratorio-biosano",
    "megalabs", "mintlab",
    # gremios-asociaciones
    "cnc", "sna", "ccs", "salmonchile", "conapyme", "multigremial-nacional",
    "asech", "consejo-minero", "generadoras-de-chile", "asimet",
    "amcham-chile", "fedetur", "asociacion-de-afp", "sonapesca", "fedefruta",
    "vinos-de-chile",
    # sanitarias
    "aguas-antofagasta", "aguas-del-valle", "suralis", "aguas-cordillera",
    "smapa", "aguas-manquehue",
    # tecnologia-software
    "google", "aws", "microsoft", "oracle", "ibm", "sap", "acid-labs",
    "adexus", "kibernum", "cisco", "ntt-data",
    # transporte-pasajeros
    "cruz-del-sur", "eme-bus", "etm", "buses-jac", "subus-chile",
    "buses-bio-bio", "pluss-chile", "redbus-urbano", "buses-vule", "metbus",
    "jet-sur",
})

#: Las 66 de rubros ya medidos (2026-11-21): 65 candidatas de la selección
#: v421 (Ingevec, la candidata 66, está en la lista de arriba) y Buses Hualpén,
#: que se sumó a transporte de pasajeros.
MARCAS_RUBROS_MEDIDOS_V421 = frozenset({
    # acuicultura
    "mowi-chile", "salmones-aysen", "ventisqueros", "yadran", "los-fiordos",
    "cooke-aquaculture-chile",
    # aerolineas
    "british-airways", "united-airlines", "klm", "aeromexico", "air-canada",
    # automotriz
    "gwm", "changan", "peugeot", "ford",
    # bebidas-cervezas
    "pepsi", "bilz-y-pap", "kem", "kross", "canada-dry", "limon-soda",
    "cachantun", "vital", "7up", "baltica", "guayacan", "stones", "szot",
    "benedictino", "coors", "sol", "morenita",
    # casinos-entretencion
    "kidzania", "mampato", "curunina", "aviva-parque-acuatico", "buin-zoo",
    # gestion-inversiones
    "moneda", "renta-4", "soyfocus", "vector-capital", "tanner",
    # gimnasios
    "pacific-fitness", "energy", "mindfit", "youtopia", "upgrade",
    # inmobiliarias
    "siena", "inmobiliaria-actual", "leben", "py-inmobiliaria", "gespania",
    "norte-verde", "deisa", "inmobiliaria-don-julio",
    # mineria
    "cmp",
    # vinos
    "lapostolle", "casas-del-bosque", "viu-manent", "casa-silva",
    "vina-tarapaca", "matetic", "almaviva", "vina-vik", "veramonte",
    # transporte-pasajeros (decisión del equipo)
    "buses-hualpen",
})

#: Todas las marcas nuevas de la batería v2 en este cambio: las que se
#: excluyen para reproducir fixtures leídas contra el universo anterior.
MARCAS_NUEVAS_V421 = MARCAS_UNIVERSO_10_RUBROS | MARCAS_RUBROS_MEDIDOS_V421
