"""Mutación contra tests/test_clasificacion_fuentes.py, _directorios.py y _tabla.py.

    PYTHONPATH=. .venv/bin/python tests/mutacion_clasificacion_fuentes.py

Cada mutante cambia un texto de segunlaia/clasificacion_fuentes.py, corre el test y
restaura el archivo SIEMPRE. No es un test de la suite: modifica el módulo y no
debe correr en paralelo con nada que lo lea. Un mutante que no se aplica (el texto
no aparece) se informa aparte: no cuenta como sobreviviente.
"""
import subprocess
import sys
from pathlib import Path

R = Path(__file__).resolve().parent.parent
MOD = "segunlaia/clasificacion_fuentes.py"
M = [
    ("umbral 0,30 -> 0,31", "UMBRAL_CONCENTRACION = 0.30", "UMBRAL_CONCENTRACION = 0.31"),
    ("umbral 0,30 -> 0,29", "UMBRAL_CONCENTRACION = 0.30", "UMBRAL_CONCENTRACION = 0.29"),
    ("mínimo de citas 3 -> 2", "MIN_CITAS_CON_MARCA = 3", "MIN_CITAS_CON_MARCA = 2"),
    ("mínimo de citas 3 -> 4", "MIN_CITAS_CON_MARCA = 3", "MIN_CITAS_CON_MARCA = 4"),
    ("umbral estricto (> en vez de >=)", "and self.participacion_top >= UMBRAL_CONCENTRACION", "and self.participacion_top > UMBRAL_CONCENTRACION"),
    ("mínimo estricto (> en vez de >=)", "self.citas_con_marca >= MIN_CITAS_CON_MARCA", "self.citas_con_marca > MIN_CITAS_CON_MARCA"),
    ("corporativa sin exigir umbral (or)", "self.citas_con_marca >= MIN_CITAS_CON_MARCA\n            and self", "self.citas_con_marca >= MIN_CITAS_CON_MARCA\n            or self"),
    ("df.cl vuelve a especializado", '_RE_MAIN_PRIORITARIO = re.compile(r"^df\\.cl$")', '_RE_MAIN_PRIORITARIO = re.compile(r"^dfx\\.cl$")'),
    ("acad después de ugc", "    (ACADEMICO, _RE_ACAD),\n    (UGC, _RE_UGC),\n", "    (UGC, _RE_UGC),\n    (ACADEMICO, _RE_ACAD),\n"),
    ("esp después de main", "    (ESPECIALIZADOS, _RE_ESP),\n    (MAINSTREAM, _RE_MAIN),\n", "    (MAINSTREAM, _RE_MAIN),\n    (ESPECIALIZADOS, _RE_ESP),\n"),
    ("gob después de ugc", "    (GOBIERNO, _RE_GOB),\n    (ACADEMICO, _RE_ACAD),\n    (UGC, _RE_UGC),\n", "    (ACADEMICO, _RE_ACAD),\n    (UGC, _RE_UGC),\n    (GOBIERNO, _RE_GOB),\n"),
    ("wiki sin la regla", "    (WIKI, _RE_WIKI),\n", ""),
    ("gob sin .gob.cl", r"(^tdlc\.cl$|\.gob\.cl$|\.gov$", r"(^tdlc\.cl$|\.gov$"),
    ("ugc sin indeed", "|indeed|", "|"),
    ("esp sin diariofinanciero", "|diariofinanciero|", "|"),
    ("acad sin uchile", "(^(uchile|uc|", "(^(uc|"),
    ("main sin latercera", "(latercera|emol|", "(emol|"),
    ("pliegue sin sufijo gob", "(gob|com|net|org|co|edu|gov|ac)", "(com|net|org|co|edu|gov|ac)"),
    ("pliegue sin sufijo co", "|org|co|edu|", "|org|edu|"),
    ("pliegue de tres etiquetas con TLD de 3", r"([^.]+\.[^.]+\.[a-z]{2})$", r"([^.]+\.[^.]+\.[a-z]{3})$"),
    ("pliegue de dos etiquetas solo .com", r"([^.]+\.[a-z]+)$", r"([^.]+\.com)$"),
    ("sin pasar a minúsculas", "h = host.lower()\n    patron", "h = host\n    patron"),
    ("dominio no parsea: devuelve el host", "return m.group(1) if m else None", "return m.group(1) if m else h"),
    ("concentración cuenta citas sin marca", "if d is None or marca is None:", "if d is None:"),
    ("concentración usa mínimo en vez de máximo", "max(m.values())", "min(m.values())"),
    ("concentración sin plegar el dominio", "d = dominio_registrable(dominio)\n        if d is None or marca", "d = dominio\n        if d is None or marca"),
    ("sin concentración cuenta como corporativa", "if usar_concentracion and concentracion is not None and concentracion.es_corporativa():", "if usar_concentracion and (concentracion is None or concentracion.es_corporativa()):"),
    ("la concentración vuelve a ser criterio (dominio)", "    usar_concentracion: bool = False,\n) -> str:\n    \"\"\"Categoría de un dominio", "    usar_concentracion: bool = True,\n) -> str:\n    \"\"\"Categoría de un dominio"),
    ("la concentración vuelve a ser criterio (cita)", "    usar_concentracion: bool = False,\n    reglas_previas", "    usar_concentracion: bool = True,\n    reglas_previas"),
    ("la concentración se aplica siempre", "if usar_concentracion and concentracion is not None", "if concentracion is not None"),
    ("la cita no pasa el interruptor de concentración", "clasificar_dominio(host, concentracion, usar_concentracion=usar_concentracion)", "clasificar_dominio(host, concentracion)"),
    ("dir después de esp (fitch vuelve a esp)", "    (DIRECTORIOS, _RE_DIRECTORIOS),\n    (ESPECIALIZADOS, _RE_ESP),", "    (ESPECIALIZADOS, _RE_ESP),\n    (DIRECTORIOS, _RE_DIRECTORIOS),"),
    ("dir cede ante un oficial ajeno", "frozenset({SIN_CLASIFICAR, UGC})", "frozenset({SIN_CLASIFICAR, UGC, DIRECTORIOS})"),
    ("las reglas por host no se evalúan", "    por_host = _categoria_por_host(dominio)\n    if por_host is not None:\n        return por_host\n", ""),
    ("el host de la cita se pliega antes de las reglas por host", "    por_dominio = clasificar_dominio(host, concentracion", "    por_dominio = clasificar_dominio(dominio_registrable(host), concentracion"),
    ("translate sin u se clasifica como el host", "    if interna is None or interno is None or", "    if False and interna is None or interno is None or"),
    ("translate no pasa las reglas previas", "usar_concentracion=usar_concentracion, reglas_previas=reglas_previas)\n\n\ndef _url_traducida", "usar_concentracion=usar_concentracion, reglas_previas=())\n\n\ndef _url_traducida"),
    ("translate se encadena", "_sin_www(interno) in HOSTS_QUE_DEPENDEN_DE_LA_URL:\n        return SIN_CLASIFICAR\n    return clasificar_cita(", "False:\n        return SIN_CLASIFICAR\n    return clasificar_cita("),
    ("la regla de oficiales: la marca propia cuenta como de terceros", "ctx.marca in declaran\n            or grupo", "False\n            or grupo"),
    ("la regla de oficiales: cualquier declarante es propio", "if ctx.marca is not None and (\n            ctx.marca in declaran\n            or grupo.get(ctx.marca, frozenset()) & declaran_para_el_grupo\n        ):", "if declaran:"),
    ("grupo: las demás marcas del grupo no cuentan", "ctx.marca in declaran\n            or grupo.get(ctx.marca, frozenset()) & declaran_para_el_grupo", "ctx.marca in declaran"),
    ("grupo: las del grupo cuentan aunque nadie los declare", "ctx.marca in declaran\n            or grupo.get(ctx.marca, frozenset()) & declaran_para_el_grupo", "ctx.marca in declaran or grupo.get(ctx.marca, frozenset())"),
    # ── sitios que no se comparten con el grupo (uchile.cl no es del Hospital Clínico) ──
    ("sitios sin grupo: lista vacía", 'SITIOS_SIN_GRUPO = frozenset({"uchile.cl"})', "SITIOS_SIN_GRUPO = frozenset()"),
    ("sitios sin grupo: el grupo mira todos los declarantes", "& declaran_para_el_grupo", "& declaran"),
    ("sitios sin grupo: tampoco valen para la marca que los declara", 'declaran = {f["brand_id"] for f in cubren}\n', 'declaran = {f["brand_id"] for f in cubren if vale_para_el_grupo(f)}\n'),
    # ── un host con categoría propia manda sobre el sitio oficial que lo cubre desde arriba ──
    ("host con nombre: no manda", "if por_host is not None and por_host[0] not in _CEDEN_ANTE_OFICIAL_AJENO:", "if False:"),
    ("host con nombre: manda también si su categoría cede", "if por_host is not None and por_host[0] not in _CEDEN_ANTE_OFICIAL_AJENO:", "if por_host is not None:"),
    ("host con nombre: el sitio exacto tampoco vale", "return clave == host_de_la_regla or clave.endswith", "return clave.endswith"),
    ("host con nombre: un subdominio declarado tampoco vale", 'return clave == host_de_la_regla or clave.endswith("." + host_de_la_regla)', "return clave == host_de_la_regla"),
    ("host con nombre: la regla de sufijo conserva el punto", "return categoria, sufijo[1:]", "return categoria, sufijo"),
    ("radio.uchile.cl sin regla exacta", '    ("radio.uchile.cl", MAINSTREAM),\n', ""),
    ("radio.uchile.cl sin regla de sufijo", '    (".radio.uchile.cl", MAINSTREAM),\n', ""),
    ("radiojgm.uchile.cl sin regla exacta", '    ("radiojgm.uchile.cl", MAINSTREAM),\n', ""),
    ("radiojgm.uchile.cl sin regla de sufijo", '    (".radiojgm.uchile.cl", MAINSTREAM),\n', ""),
    ("grupo: solo vale la primera marca del grupo", "grupo = {m: frozenset(a) for m, a in (del_grupo or {}).items()}", "grupo = {m: frozenset(list(a)[:1]) for m, a in (del_grupo or {}).items()}"),
    ("grupo: el mapa se guarda sin copia", "grupo = {m: frozenset(a) for m, a in (del_grupo or {}).items()}", "grupo = del_grupo or {}"),
    ("grupo: sin mapa se rompe", "(del_grupo or {})", "del_grupo"),
    ("grupo: el mapa se busca por el dominio", "grupo.get(ctx.marca, frozenset())", "grupo.get(ctx.dominio, frozenset())"),
    ("la regla de oficiales: nadie la declara y aun así es de terceros", "        if not declaran:\n            return None\n", ""),
    ("la regla de oficiales: mira el dominio y no la URL", "fuentes_que_cubren(ctx.url, docs, host=ctx.host)", "fuentes_que_cubren(ctx.dominio, docs, host=ctx.host)"),
    ("la regla de oficiales: no ve el host de una cita sin URL", "fuentes_que_cubren(ctx.url, docs, host=ctx.host)", "fuentes_que_cubren(ctx.url, docs)"),
    ("el contexto no lleva el host de la cita", "categoria_por_dominio=por_dominio,\n                       host=host)", "categoria_por_dominio=por_dominio,\n                       host=None)"),
    ("el contexto lleva el dominio registrable como host", "categoria_por_dominio=por_dominio,\n                       host=host)", "categoria_por_dominio=por_dominio,\n                       host=d)"),
    ("la versión no nombra el host sin URL", "+oficial-por-host-sin-url-20261119", ""),
    ("la regla de oficiales: guarda la referencia y no una copia", "docs = tuple(fuentes)", "docs = fuentes"),
    ("la regla de oficiales: propias devuelve terceros", "            return CORPORATIVAS_PROPIAS\n", "            return CORPORATIVAS_TERCEROS\n"),
    ("la regla de oficiales: terceros devuelve propias", "            return CORPORATIVAS_TERCEROS\n        return None", "            return CORPORATIVAS_PROPIAS\n        return None"),
    ("el oficial ajeno reclasifica todo (gana el oficial)", "if ctx.categoria_por_dominio in _CEDEN_ANTE_OFICIAL_AJENO:\n            return CORPORATIVAS_TERCEROS\n        return None", "return CORPORATIVAS_TERCEROS"),
    ("el oficial ajeno no reclasifica nunca", "if ctx.categoria_por_dominio in _CEDEN_ANTE_OFICIAL_AJENO:", "if False:"),
    ("el oficial ajeno no reclasifica las redes", "_CEDEN_ANTE_OFICIAL_AJENO = frozenset({SIN_CLASIFICAR, UGC})", "_CEDEN_ANTE_OFICIAL_AJENO = frozenset({SIN_CLASIFICAR})"),
    ("el oficial ajeno no reclasifica lo que queda en Otras fuentes", "_CEDEN_ANTE_OFICIAL_AJENO = frozenset({SIN_CLASIFICAR, UGC})", "_CEDEN_ANTE_OFICIAL_AJENO = frozenset({UGC})"),
    ("el oficial ajeno reclasifica también los medios", "_CEDEN_ANTE_OFICIAL_AJENO = frozenset({SIN_CLASIFICAR, UGC})", "_CEDEN_ANTE_OFICIAL_AJENO = frozenset({SIN_CLASIFICAR, UGC, MAINSTREAM})"),
    ("el oficial ajeno reclasifica también gobierno", "_CEDEN_ANTE_OFICIAL_AJENO = frozenset({SIN_CLASIFICAR, UGC})", "_CEDEN_ANTE_OFICIAL_AJENO = frozenset({SIN_CLASIFICAR, UGC, GOBIERNO})"),
    ("el oficial ajeno reclasifica también especializados", "_CEDEN_ANTE_OFICIAL_AJENO = frozenset({SIN_CLASIFICAR, UGC})", "_CEDEN_ANTE_OFICIAL_AJENO = frozenset({SIN_CLASIFICAR, UGC, ESPECIALIZADOS})"),
    ("el oficial ajeno reclasifica también Wikipedia", "_CEDEN_ANTE_OFICIAL_AJENO = frozenset({SIN_CLASIFICAR, UGC})", "_CEDEN_ANTE_OFICIAL_AJENO = frozenset({SIN_CLASIFICAR, UGC, WIKI})"),
    ("el oficial ajeno reclasifica también lo académico", "_CEDEN_ANTE_OFICIAL_AJENO = frozenset({SIN_CLASIFICAR, UGC})", "_CEDEN_ANTE_OFICIAL_AJENO = frozenset({SIN_CLASIFICAR, UGC, ACADEMICO})"),
    ("la regla mira la categoría de otra cita (siempre otro)", "if ctx.categoria_por_dominio in _CEDEN_ANTE_OFICIAL_AJENO:", "if SIN_CLASIFICAR in _CEDEN_ANTE_OFICIAL_AJENO:"),
    ("el id de propias cambia", 'CORPORATIVAS_PROPIAS = "corp_propia"', 'CORPORATIVAS_PROPIAS = "corp_propias"'),
    ("el nombre de propias cambia", 'CORPORATIVAS_PROPIAS: "Fuentes Corporativas propias"', 'CORPORATIVAS_PROPIAS: "Fuentes Corporativas"'),
    ("el nombre de terceros cambia", 'CORPORATIVAS_TERCEROS: "Fuentes Corporativas de terceros"', 'CORPORATIVAS_TERCEROS: "Fuentes Corporativas"'),
    ("la tabla del artefacto conserva las dos mitades", "if k not in CORPORATIVAS_DE_C16 and k != GREMIOS},", "},"),
    ("las dos mitades de C16 incompletas", "CORPORATIVAS_DE_C16 = (CORPORATIVAS_PROPIAS, CORPORATIVAS_TERCEROS)", "CORPORATIVAS_DE_C16 = (CORPORATIVAS_PROPIAS,)"),
    ("el nombre del `corp` histórico", 'CORPORATIVAS: "Fuentes Corporativas",\n}', 'CORPORATIVAS: "Corporativas",\n}'),
    ("reglas previas ignoradas", "        if categoria is not None:\n            return categoria\n    return por_dominio", "        if False:\n            return categoria\n    return por_dominio"),
    ("reglas previas después del dominio", "    for regla in reglas_previas:\n        categoria = regla(ctx)\n        if categoria is not None:\n            return categoria\n    return por_dominio", "    return por_dominio"),
    ("contexto sin la marca", "ContextoCita(url=url, marca=marca,", "ContextoCita(url=url, marca=None,"),
    ("url de la cita no se deriva", "host = dominio if dominio is not None else _host_de_url(url)", "host = dominio"),
    ("host de url conserva www", 'return host[4:] if host.startswith("www.") else host', "return host"),
    ("regla previa por defecto no vacía", "REGLAS_PREVIAS_POR_DEFECTO: tuple[ReglaPrevia, ...] = ()", "REGLAS_PREVIAS_POR_DEFECTO: tuple[ReglaPrevia, ...] = (lambda ctx: 'x',)"),
    ("tabla: sin consulta a la tabla", "    explicita = _DOMINIOS_CLASIFICADOS.get(d)\n    if explicita is not None:\n        return explicita\n", ""),
    ("tabla: se consulta después de las regex", "    explicita = _DOMINIOS_CLASIFICADOS.get(d)\n    if explicita is not None:\n        return explicita\n    if d in CORPORATIVOS_NO_MEDIDOS:\n        return CORPORATIVAS_TERCEROS\n    for categoria, patron in _REGLAS_DOMINIO:\n        if patron.search(d):\n            return categoria\n", "    for categoria, patron in _REGLAS_DOMINIO:\n        if patron.search(d):\n            return categoria\n    explicita = _DOMINIOS_CLASIFICADOS.get(d)\n    if explicita is not None:\n        return explicita\n    if d in CORPORATIVOS_NO_MEDIDOS:\n        return CORPORATIVAS_TERCEROS\n"),
    ("tabla: se consulta antes de las reglas por host", "    por_host = _categoria_por_host(dominio)\n    if por_host is not None:\n        return por_host\n    d = dominio_registrable(dominio)", "    d = dominio_registrable(dominio)\n    if d in _DOMINIOS_CLASIFICADOS:\n        return _DOMINIOS_CLASIFICADOS[d]\n    por_host = _categoria_por_host(dominio)\n    if por_host is not None:\n        return por_host"),
    ("tabla: se busca por host y no por dominio registrable", "_DOMINIOS_CLASIFICADOS.get(d)", "_DOMINIOS_CLASIFICADOS.get(_sin_www(dominio))"),
    ("tabla: sin quitar el www", "_DOMINIOS_CLASIFICADOS.get(d)", "_DOMINIOS_CLASIFICADOS.get(dominio)"),
    ("tabla: lo explícito no vale si es falso", "if explicita is not None:", "if explicita:"),
    ("tabla: sin el bloque de gobierno", '    "cntv.cl": GOBIERNO,\n', ""),
    ("tabla: sin el bloque de directorios", '    "zoominfo.com": DIRECTORIOS,\n', ""),
    ("tabla: sin el bloque de redes y reseñas", '    "wanderlog.com": UGC,\n', ""),
    ("tabla: sin el bloque académico", '    "redalyc.org": ACADEMICO,\n', ""),
    ("tabla: sin el bloque de medios", '    "alairelibre.cl": MAINSTREAM,\n', ""),
    ("tabla: sin el bloque de especializados", '    "tradingview.com": ESPECIALIZADOS,\n', ""),
    ("tabla: tradingview cambia de tipo", '"tradingview.com": ESPECIALIZADOS', '"tradingview.com": MAINSTREAM'),
    ("tabla: cntv cambia de tipo", '"cntv.cl": GOBIERNO', '"cntv.cl": ESPECIALIZADOS'),
    ("tabla: nextapple se quita", '    "nextapple.com": MAINSTREAM,\n', ""),
    ("tabla: apple.com entra como medio", '    "nextapple.com": MAINSTREAM,\n', '    "nextapple.com": MAINSTREAM,\n    "apple.com": MAINSTREAM,\n'),
    ("tabla: google.com entra como especializado", '    "tradingview.com": ESPECIALIZADOS,\n', '    "tradingview.com": ESPECIALIZADOS,\n    "google.com": ESPECIALIZADOS,\n'),
    ("tabla: ox.ac.uk se quita", '    "ox.ac.uk": ACADEMICO,\n', ""),
    ("tabla: la versión no nombra la tabla", "+dominios-clasificados-20261020", ""),
    ("tabla: las reglas por host pierden ante la tabla", '    ("finance.yahoo.com", ESPECIALIZADOS),\n', ""),
    ("gremio: consejominero sale de la tabla", '    "consejominero.cl": GREMIOS,\n', ""),
    ("gremio: sonami cambia de tipo", '"sonami.cl": GREMIOS', '"sonami.cl": GOBIERNO'),
    ("gremio: el nombre cambia", 'GREMIOS: "Gremios y asociaciones"', 'GREMIOS: "Gremios"'),
    ("gremio: entra a la tabla del artefacto", "if k not in CORPORATIVAS_DE_C16 and k != GREMIOS},", "if k not in CORPORATIVAS_DE_C16},"),
    ("gremio: lo oficial ajeno lo vuelve de terceros", "_CEDEN_ANTE_OFICIAL_AJENO = frozenset({SIN_CLASIFICAR, UGC})", "_CEDEN_ANTE_OFICIAL_AJENO = frozenset({SIN_CLASIFICAR, UGC, GREMIOS})"),
    ("gobierno: coordinador sale de la tabla", '    "coordinador.cl": GOBIERNO,\n', ""),
    ("gobierno: conaf cambia de tipo", '"conaf.cl": GOBIERNO', '"conaf.cl": ACADEMICO'),
    ("no medidos: se apaga la regla", "    if d in CORPORATIVOS_NO_MEDIDOS:\n        return CORPORATIVAS_TERCEROS\n", ""),
    ("no medidos: devuelve propia", "    if d in CORPORATIVOS_NO_MEDIDOS:\n        return CORPORATIVAS_TERCEROS\n", "    if d in CORPORATIVOS_NO_MEDIDOS:\n        return CORPORATIVAS_PROPIAS\n"),
    ("no medidos: enap sale de la lista", '"enap.cl zofri.cl', '"zofri.cl'),
    ("no medidos: metro entra a la lista", '"enap.cl zofri.cl', '"enap.cl metro.cl zofri.cl'),
    ("no medidos: la versión no los nombra", "+corporativos-no-medidos", ""),
    ("aviación: ladevi sale de la tabla", '    "ladevi.info": ESPECIALIZADOS,\n', ""),
    ("region2: sale de la tabla", '    "region2.cl": MAINSTREAM,\n', ""),
    ("supermercadoaldia: sale de la tabla", '    "supermercadoaldia.cl": ESPECIALIZADOS,\n', ""),
    ("supermercadoaldia: cambia de tipo", '"supermercadoaldia.cl": ESPECIALIZADOS', '"supermercadoaldia.cl": MAINSTREAM'),
    ("supermercadoaldia: la versión no lo nombra", "+supermercadoaldia-esp-20261203", ""),
    ("a mano: lavozdemaipu sale de la tabla", '    "lavozdemaipu.cl": MAINSTREAM,\n', ""),
    ("a mano: airadvisor cambia de tipo", '"airadvisor.com": ESPECIALIZADOS', '"airadvisor.com": MAINSTREAM'),
    ("a mano: fenacopel sale de la tabla", '    "fenacopel.cl": GREMIOS,\n', ""),
    ("a mano: naturgy sale de los no medidos", " naturgy.com", ""),
    ("a mano: la versión no los nombra", "+dominios-clasificados-a-mano-20261203", ""),
    ("aviación: elaereo cambia de tipo", '"elaereo.com": ESPECIALIZADOS', '"elaereo.com": MAINSTREAM'),
    ("categoría otro con otro nombre", 'SIN_CLASIFICAR = "otro"', 'SIN_CLASIFICAR = "sin"'),
    ("categoría otro con el nombre anterior", 'SIN_CLASIFICAR: "Otras fuentes"', 'SIN_CLASIFICAR: "Otras"'),
]
def correr():
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider",
         "tests/test_clasificacion_fuentes.py",
         "tests/test_clasificacion_fuentes_directorios.py",
         "tests/test_clasificacion_fuentes_tabla.py"],
        cwd=R, capture_output=True, text=True,
        env={"PYTHONPATH": ".", "PYTHONDONTWRITEBYTECODE": "1", "PATH": "/usr/bin:/bin"},
    )


# Mutantes equivalentes (comportamiento idéntico):
#  - la alternativa gob.cl$ queda subsumida por la alternativa .gob. en la misma alternancia.
#  - quitar www. en _host_de_url no cambia nada: dominio_registrable ya pliega el subdominio.
#  - «dir después de esp»: ningún dominio calza a la vez `_DIRECTORIOS` y `_RE_ESP` (fitchratings.com se quitó de `_RE_ESP`), así que el orden entre ambos no cambia ningún resultado.
#  - «tabla: lo explícito no vale si es falso»: todo valor de la tabla es una cadena no vacía (lo fija un test), así que `is not None` y la verdad coinciden.
#  - «translate sin u se clasifica como el host»: sin `u`, `interno` ya es None; la guarda `interna is None` es redundante.
EQUIVALENTES = {'tabla: lo explícito no vale si es falso', 'gob sin .gob.cl', 'host de url conserva www', 'dir después de esp (fitch vuelve a esp)', 'translate sin u se clasifica como el host'}
muertos, vivos, no_aplicados = [], [], []
p = R / MOD
orig = p.read_text(encoding="utf-8")
# Sin línea base en verde, «muerto» no significa nada: todo mutante fallaría.
base = correr()
if base.returncode != 0:
    sys.exit("la línea base NO está en verde; no se muta\n" + base.stdout[-800:])
for nombre, a, b in M:
    n = orig.count(a)
    if n == 0:
        no_aplicados.append(nombre)
        print(f"NO APLICADO   {nombre}")
        continue
    try:
        p.write_text(orig.replace(a, b, 1), encoding="utf-8")
        r = correr()
    finally:
        p.write_text(orig, encoding="utf-8")
    if r.returncode != 0:
        muertos.append(nombre)
        print(f"muerto        {nombre}")
    elif nombre in EQUIVALENTES:
        print(f'equivalente   {nombre}')
    else:
        vivos.append(nombre)
        print(f"SOBREVIVE     {nombre}")
print(f"\naplicados={len(muertos) + len(vivos)} muertos={len(muertos)} sobrevivientes={len(vivos)} no_aplicados={len(no_aplicados)}")
sys.exit(1 if vivos or no_aplicados else 0)
