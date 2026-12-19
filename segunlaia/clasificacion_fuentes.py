"""Clasificación de fuentes citadas en categorías de tipo de fuente.

ORIGEN. Hasta hoy esta clasificación vivía solo dentro del artefacto de claude.ai
«Fuentes por Superficie» (corrida `alpha-v1-20260919`). Las reglas no estaban en
el artefacto sino en las consultas SQL con que se armó (sesión del 2026-09-22);
este módulo las pasa a código versionado y con tests. Las mismas categorías y el
mismo criterio, salvo lo indicado en «DIFERENCIAS CON EL ARTEFACTO».

CÓMO SE DECIDE LA CATEGORÍA (en este orden; la primera regla que calza gana):

    0. por host   reglas que miran el host completo, ANTES de plegar a dominio
              registrable (`_REGLAS_HOST`): finance.yahoo.com (esp), las tiendas de
              aplicaciones y los grupos de Google (ugc). Y `translate.google.com`,
              que toma el tipo del sitio traducido (parámetro `u`).
    0b. tabla  `_DOMINIOS_CLASIFICADOS`: dominio registrable -> tipo por decisión
              explícita; gana a todas las expresiones regulares de abajo.
    1. wiki   dominio que contiene wikipedia|wikimedia|wikidata|wiktionary|
              wikiwand|britannica|fandom|ecured|encyclopedia
    0d. corp_terceros  `CORPORATIVOS_NO_MEDIDOS`: empresas, del Estado y otras, que no son marca medida.
    2. gob    .gob.cl, .gov, .gob., o una lista de organismos (bcn, pjud, sernac,
              cmfchile, sii, nic, ...)
    3. acad   universidades chilenas por sigla (uchile.cl, uc.cl, ...), .edu,
              «universidad», scielo, repositorios, researchgate, etc.
    4. ugc    redes sociales, foros, reseñas y bolsas de empleo (reddit,
              facebook, linkedin, indeed, glassdoor, ...)
    5. main   df.cl se trata como medio mainstream (corrección posterior a
              la primera clasificación del artefacto)
    5b. dir   «Directorios y rankings»: lista cerrada de dominios (`_DIRECTORIOS`);
              va antes que `esp` para que fitchratings.com sea directorio.
    6. esp    prensa financiera/sectorial de nicho (investing, bloomberg,
              diariofinanciero, rankia, ...)
    7. main   medios de comunicación (latercera, emol, biobiochile, radio, ...)
    8. corp   «corporativa»: la cita es a un sitio o a una cuenta oficial de una marca
              según C16 (`segunlaia_fuentes_oficiales`). Se decide ANTES que todas
              las reglas de dominio (es una regla previa, ver más abajo) y se
              parte en dos: **propias** (`corp_propia`: oficial de la marca de la
              pregunta) y **de terceros** (`corp_terceros`: oficial de OTRA marca).
              La regla por concentración (>= 30 % de las citas del
              dominio en una marca) YA NO se usa: lo que solo cumplía esa regla
              cae a su categoría por nombre o a «Otras fuentes». El código de
              la concentración sigue disponible, apagado, solo para reproducir
              la tabla histórica del artefacto (`usar_concentracion=True`).
    9. otro   «Otras fuentes»: todo lo demás (incluye dominios sin parsear).

Las reglas por dominio se aplican sobre el dominio registrable (eTLD+1 simplificado,
ver `dominio_registrable`), en minúsculas.

REGLA PREVIA DE OFICIALES. `regla_de_oficiales`
arma la regla a partir de los documentos de C16. Un sitio oficial cubre su
dominio y todos sus subdominios, con límite de etiqueta (`cuprum.cl` cubre
`www6.cuprum.cl`, no `fakecuprum.cl`), y nunca hacia arriba: si lo declarado es
un subdominio de una plataforma (`marca.cdn.modyo.com`), solo cubre lo que
cuelga de él. Una cita sin URL (redirector aún sin resolver: la vista trae solo
el dominio que informó la superficie) se compara por su host. Una misma cuenta o sitio puede
ser oficial de varias marcas: si la marca de la pregunta es una de
ellas, la cita es propia. Una cita a una cuenta oficial en Instagram, LinkedIn,
X, Facebook, TikTok o YouTube (perfil o publicación del perfil) es corporativa;
una cuenta no declarada sigue el camino normal y queda en `ugc`.

PRECEDENCIA. Lo oficial de la marca de la pregunta (o de su grupo) es
`corp_propia` aunque el dominio sea un medio (biobiochile.cl en la ficha de Radio
Bío-Bío). Lo oficial de OTRA marca fuera del grupo es `corp_terceros` solo si por
nombre el dominio es «Otras fuentes» o `ugc`; con categoría por nombre (medios,
gobierno, especializados, Wikipedia, académico) conserva esa categoría.

REGLA DE GRUPO. Un sitio o cuenta oficial de CUALQUIER marca del mismo
grupo de la marca de la pregunta cuenta como `corp_propia`: la madre directa, las
hermanas y las hijas directas (walmartchile.cl en la ficha de Lider, y lo de Lider
en la ficha de Walmart Chile). La abuela, las nietas y las primas son de terceros. Solo lo oficial de una marca de otro grupo es `corp_terceros`.
Qué es «el mismo grupo» lo decide quien llama: el módulo no conoce la jerarquía
(vive en el panel) y recibe un mapa `{marca: demás marcas de su grupo}` ya resuelto
en `regla_de_oficiales(..., del_grupo=)`. El panel define el grupo como las marcas
que son la madre directa, las hermanas o las hijas directas de la marca (C17).
Excepción: los sitios de `SITIOS_SIN_GRUPO` (`uchile.cl`) son propios solo de la marca
que los declara.

HOST CON NOMBRE. Si el host de la cita calza una regla por host cuya categoría no cede
ante lo oficial (`radio.uchile.cl` → medio), un sitio oficial declarado en un dominio
superior (`uchile.cl`) no lo cubre, ni siquiera en la ficha de quien lo declara.

LO QUE ESTE MÓDULO NO HACE:

    * «Solo citas de preguntas sobre la marca» es un filtro de la consulta
      sobre `segunlaia.fuentes` (`level = 'brand'` y `brand_id` de la ficha), no
      de la clasificación.

DIFERENCIAS CON EL ARTEFACTO. El artefacto leyó `raw_responses.sources[]` y, para
Gemini, tomó el dominio desde `title` (la columna `domain` traía el redirector).
Este módulo recibe el dominio de la vista `segunlaia.fuentes` (C12), donde
`dominio_real` sale de `url_final`. Eso cambia los conteos de Gemini, no las
reglas.
"""
from __future__ import annotations

import re
from urllib.parse import parse_qs, urlsplit
from collections import defaultdict
from dataclasses import dataclass
from typing import Callable, Iterable, Mapping, Sequence

from segunlaia.fuentes_oficiales import TIPO_SITIO, fuentes_que_cubren

#: Versión de las reglas. Cámbiela al tocar cualquier regla o umbral.
VERSION_REGLAS = "artefacto-fuentes-por-superficie-20260922+df.cl-main+oficiales-c16-sin-concentracion+grupo-dec141+categoria-del-sitio-dec142+directorios-y-rankings-20261019+dominios-clasificados-20261020+oficial-por-host-sin-url-20261119+host-con-nombre-gana-al-subdominio-oficial+sitios-sin-grupo-20261119+organismos-publicos-20261203+corporativos-no-medidos+medios-aviacion-20261203+region2-main-20261203+dominios-clasificados-a-mano-20261203+supermercadoaldia-esp-20261203"

# ---------------------------------------------------------------------------
# Categorías (ids y nombres tal como en el artefacto)
# ---------------------------------------------------------------------------
MAINSTREAM = "main"
GOBIERNO = "gob"
ESPECIALIZADOS = "esp"
#: «Fuentes Corporativas» en general. Ya no la devuelve ninguna regla: la
#: reemplazan sus dos mitades. Se conserva el id para la tabla histórica del
#: artefacto (`usar_concentracion=True`) y para quien agrupe las dos mitades.
CORPORATIVAS = "corp"
CORPORATIVAS_PROPIAS = "corp_propia"
CORPORATIVAS_TERCEROS = "corp_terceros"
UGC = "ugc"
WIKI = "wiki"
DIRECTORIOS = "dir"
ACADEMICO = "acad"
SIN_CLASIFICAR = "otro"

#: id -> nombre visible, en el orden de presentación del artefacto.
NOMBRES_CATEGORIA: Mapping[str, str] = {
    MAINSTREAM: "Medios Mainstream",
    GOBIERNO: "Reguladores / Gobierno",
    ESPECIALIZADOS: "Medios Especializados",
    CORPORATIVAS_PROPIAS: "Fuentes Corporativas propias",
    CORPORATIVAS_TERCEROS: "Fuentes Corporativas de terceros",
    UGC: "RRSS / Foros / UGC",
    WIKI: "Wikipedia y enciclopedias",
    DIRECTORIOS: "Directorios y rankings",
    ACADEMICO: "Académico y repositorios",
    SIN_CLASIFICAR: "Otras fuentes",
}
CATEGORIAS = tuple(NOMBRES_CATEGORIA)
#: Las dos mitades de «Fuentes Corporativas».
CORPORATIVAS_DE_C16 = (CORPORATIVAS_PROPIAS, CORPORATIVAS_TERCEROS)
#: Las categorías de la tabla histórica del artefacto (con `corp` por concentración).
NOMBRES_CATEGORIA_DEL_ARTEFACTO: Mapping[str, str] = {
    **{k: v for k, v in NOMBRES_CATEGORIA.items()
       if k not in CORPORATIVAS_DE_C16},
    CORPORATIVAS: "Fuentes Corporativas",
}
CATEGORIAS_DEL_ARTEFACTO = tuple(NOMBRES_CATEGORIA_DEL_ARTEFACTO)

# ---------------------------------------------------------------------------
# Umbral de «corporativa» por concentración (YA NO SE USA para clasificar).
# Queda para reproducir la tabla histórica.
# ---------------------------------------------------------------------------
#: Participación mínima de la marca más citada dentro del dominio.
UMBRAL_CONCENTRACION = 0.30
#: Citas con marca mínimas del dominio para poder evaluar concentración.
MIN_CITAS_CON_MARCA = 3

# ---------------------------------------------------------------------------
# Reglas por dominio (expresiones regulares sobre el dominio registrable)
# ---------------------------------------------------------------------------
_RE_WIKI = re.compile(
    r"(wikipedia|wikimedia|wikidata|wiktionary|wikiwand|britannica|fandom|ecured|encyclopedia)"
)
_RE_GOB = re.compile(
    r"(^tdlc\.cl$|\.gob\.cl$|\.gov$|\.gov\.|\.gob\.|^bcn\.cl$|^pjud\.cl$|^camara\.cl$|^senado\.cl$"
    r"|^cmfchile\.cl$|^sernac\.cl$|^sii\.cl$|^nic\.cl$|^bcentral\.cl$|^contraloria"
    r"|^ine\.cl$|^spensiones\.cl$|^achs\.cl$|^suseso|^leychile|^chileatiende)"
)
_RE_ACAD = re.compile(
    r"(^(uchile|uc|udp|udd|uandes|pucv|ucn|usach|utalca|uai|uss|unab|uv|ubiobio|ufro|uta"
    r"|uantof|umag|uach|ucsc|uta|uahurtado|utem|ucm)\.cl$|\.edu$|\.edu\.|universidad"
    r"|scielo|repositorio|dialnet|researchgate|springer|jstor|conicyt|anid\.cl)"
)
_RE_UGC = re.compile(
    r"(reddit|facebook|instagram|twitter|^x\.com$|tiktok|youtube|linkedin|quora|glassdoor"
    r"|indeed|computrabajo|laborum|trabajando\.|^reclamos\.cl$|^reclamoschile\.com$|^telefonosparareclamoscl\.com$|^reclamosenchile\.com$|^telefonosparareclamos\.com$|scribd|studocu|slideshare"
    r"|trustpilot|tripadvisor|yelp|pinterest|forocoches|taringa|threads|medium\.com"
    r"|wordpress|blogspot|^chocale\.cl$|casino\.org)"
)
#: df.cl es medio mainstream, no especializado.
_RE_MAIN_PRIORITARIO = re.compile(r"^df\.cl$")
_RE_ESP = re.compile(
    r"(^df\.cl$|diariofinanciero|investing\.com|bloomberg|marketscreener|^rankia|reuters"
    r"|^ft\.com$|wsj\.com|economist|americaeconomia|estrategia\.cl|^mch\.cl$|nuevamineria"
    r"|revistaei|portalminero|^aqua\.cl$|mundoacuicola|salmonexpert|litoralpress"
    r"|elmercuriolegal|seekingalpha|morningstar|moodys|spglobal|feller-rate"
    r"|humphreys|^forbes|bnamericas|^emis\.com$|^vlex|centrocompetencia|reporteminero"
    r"|economiaynegocios|^pulso|statista"
    r"|^ground\.news$|^doe\.cl$|^elperiodista\.cl$|^larepublica\.pe$|^marketing4ecommerce\.cl$)"
)
#: Directorios, rankings, certificaciones y comparadores: lista cerrada de dominios
#: registrables. Para sumar uno basta agregarlo aquí. `fitchratings.com` está aquí y no en `_RE_ESP`.
_DIRECTORIOS = frozenset(
    "legal500.com chambers.com greatplacetowork.cl greatplacetowork.com greatplacetowork.com.pe "
    "topuniversities.com merco.info latinlawyer.com rankingslatam.com unirank.org uniranks.com "
    "bcorporation.net leadersleague.com bestlawyers.com theworlds50best.com red-conecta.com "
    "portalchile.org dequienes.cl tasas.cl queplan.cl comparaiso.cl opiniones.cl tuquejasuma.com "
    "topdoctors.cl academiaxray.cl icrchile.cl hrratings.com ambest.com fitchratings.com "
    "pactoglobal.cl sumandovalor.cl grandesmarcas.cl".split()
)
_RE_DIRECTORIOS = re.compile(
    r"^(?:" + "|".join(re.escape(d) for d in sorted(_DIRECTORIOS)) + r")$"
)
_RE_MAIN = re.compile(
    r"(latercera|emol|biobiochile|cnnchile|^t13\.cl$|meganoticias|chilevision|cooperativa"
    r"|adnradio|elmostrador|eldesconcierto|theclinic|infobae|elpais|24horas|publimetro"
    r"|^lun\.com$|ex-?ante|elciudadano|eldinamo|interferencia|ciperchile|latribuna|canal9"
    r"|radio|noticias|diario|prensa|periodico|lanacion|mercurio|soychile|espn|^cnn\.com$"
    r"|bbc|^as\.com$|marca\.com|^pulzo|iprofesional|lacuarta|gestion\.pe|riotimesonline"
    r"|^msn\.com$|^yahoo\.com$|^resumen\.cl$|redgol|encancha|elpais|clarin|lanacion)"
)

#: Dominio registrable -> tipo, por decisión explícita (una fila por dominio, ordenada por bloque).
#: Se evalúa después de las reglas por host y ANTES de las expresiones regulares por nombre,
#: así que su decisión gana a `_RE_ESP`, `_RE_GOB`, etc. No pisa a C16: la regla previa de
#: oficiales corre después y decide primero. Es la semilla del catálogo de dominios.
_DOMINIOS_CLASIFICADOS: Mapping[str, str] = {
    # Medios de comunicación generales (diarios, radios, TV, agencias), chilenos y extranjeros.
    "20minutos.es": MAINSTREAM,
    "3ta.cl": MAINSTREAM,
    "aa.com.tr": MAINSTREAM,
    "abc.com.py": MAINSTREAM,
    "alairelibre.cl": MAINSTREAM,
    "ambito.com": MAINSTREAM,
    "andina.pe": MAINSTREAM,
    "apnews.com": MAINSTREAM,
    "audacy.com": MAINSTREAM,
    "c5n.com": MAINSTREAM,
    "caracol.com.co": MAINSTREAM,
    "chicureohoy.cl": MAINSTREAM,
    "cibercuba.com": MAINSTREAM,
    "correodelsur.com": MAINSTREAM,
    "cronista.com": MAINSTREAM,
    "dw.com": MAINSTREAM,
    "elcolombiano.com": MAINSTREAM,
    "elcomercio.pe": MAINSTREAM,
    "elcordillerano.com.ar": MAINSTREAM,
    "eldestapeweb.com": MAINSTREAM,
    "eldia.com.do": MAINSTREAM,
    "elespanol.com": MAINSTREAM,
    "elespectador.com": MAINSTREAM,
    "elfiltrador.com": MAINSTREAM,
    "elimparcial.com": MAINSTREAM,
    "elmorrocotudo.cl": MAINSTREAM,
    "elobservador.com.uy": MAINSTREAM,
    "elobservatodo.cl": MAINSTREAM,
    "elpinguino.com": MAINSTREAM,
    "elrancaguino.cl": MAINSTREAM,
    "elsiglo.cl": MAINSTREAM,
    "eltiempo.com": MAINSTREAM,
    "eluniversal.com.mx": MAINSTREAM,
    "emisorasunidas.com": MAINSTREAM,
    "europapress.es": MAINSTREAM,
    "expansion.mx": MAINSTREAM,
    "fmdos.cl": MAINSTREAM,
    "foxnews.com": MAINSTREAM,
    "foxsports.com": MAINSTREAM,
    "france24.com": MAINSTREAM,
    "globo.com": MAINSTREAM,
    "goal.com": MAINSTREAM,
    "indiatimes.com": MAINSTREAM,
    "infodelestero.com": MAINSTREAM,
    "jkn.co.kr": MAINSTREAM,
    "ladiscusion.cl": MAINSTREAM,
    "lagaceta.com.ar": MAINSTREAM,
    "lahora.cl": MAINSTREAM,
    "laodong.vn": MAINSTREAM,
    "laopinion.com": MAINSTREAM,
    "lapoliticaonline.com": MAINSTREAM,
    "larazon.es": MAINSTREAM,
    "lavanguardia.com": MAINSTREAM,
    "lavozdegalicia.es": MAINSTREAM,
    "lavozdemaipu.cl": MAINSTREAM,
    "lavozdepucon.cl": MAINSTREAM,
    "lmneuquen.com": MAINSTREAM,
    "local10.com": MAINSTREAM,
    "losandes.com.ar": MAINSTREAM,
    "mdzol.com": MAINSTREAM,
    "mediabanco.com": MAINSTREAM,
    "mercopress.com": MAINSTREAM,
    "milenio.com": MAINSTREAM,
    "nacion.com": MAINSTREAM,
    "nextapple.com": MAINSTREAM,
    "nuevarioja.com.ar": MAINSTREAM,
    "nuevopoder.cl": MAINSTREAM,
    "pagina7.cl": MAINSTREAM,
    "pauta.cl": MAINSTREAM,
    "perfil.com": MAINSTREAM,
    "primicias.ec": MAINSTREAM,
    "puroperiodismo.cl": MAINSTREAM,
    "region2.cl": MAINSTREAM,
    "regionalista.cl": MAINSTREAM,
    "rioenlinea.cl": MAINSTREAM,
    "rionegro.com.ar": MAINSTREAM,
    "rpp.pe": MAINSTREAM,
    "rtve.es": MAINSTREAM,
    "sana.sy": MAINSTREAM,
    "scmp.com": MAINSTREAM,
    "semana.com": MAINSTREAM,
    "soy-chile.cl": MAINSTREAM,
    "subrayado.com.uy": MAINSTREAM,
    "swissinfo.ch": MAINSTREAM,
    "terra.cl": MAINSTREAM,
    "theglobeandmail.com": MAINSTREAM,
    "theobjective.com": MAINSTREAM,
    "timeline.cl": MAINSTREAM,
    "tn.com.ar": MAINSTREAM,
    "univision.com": MAINSTREAM,
    # Prensa sectorial y portales de datos bursátiles y de análisis de acciones.
    "adlatina.com": ESPECIALIZADOS,
    "aerolatinnews.com": ESPECIALIZADOS,
    "airadvisor.com": ESPECIALIZADOS,
    "america-retail.com": ESPECIALIZADOS,
    "americaretail-malls.com": ESPECIALIZADOS,
    "aviacionline.com": ESPECIALIZADOS,
    "aviacionnews.com": ESPECIALIZADOS,
    "barrons.com": ESPECIALIZADOS,
    "bolsamania.com": ESPECIALIZADOS,
    "canalhoreca.cl": ESPECIALIZADOS,
    "chilepaisminero.com": ESPECIALIZADOS,
    "direcmin.com": ESPECIALIZADOS,
    "dplnews.com": ESPECIALIZADOS,
    "ecosistemastartup.com": ESPECIALIZADOS,
    "edairynews.com": ESPECIALIZADOS,
    "elaereo.com": ESPECIALIZADOS,
    "electromineria.cl": ESPECIALIZADOS,
    "elinversorenergetico.com": ESPECIALIZADOS,
    "emb.cl": ESPECIALIZADOS,
    "energiminas.com": ESPECIALIZADOS,
    "enernews.com": ESPECIALIZADOS,
    "esghoy.cl": ESPECIALIZADOS,
    "euromonitor.com": ESPECIALIZADOS,
    "fashionnetwork.com": ESPECIALIZADOS,
    "fintechile.org": ESPECIALIZADOS,
    "fundssociety.com": ESPECIALIZADOS,
    "gamingintelligence.com": ESPECIALIZADOS,
    "guiachileenergia.cl": ESPECIALIZADOS,
    "guiaminera.cl": ESPECIALIZADOS,
    "induambiente.com": ESPECIALIZADOS,
    "industriaminera.cl": ESPECIALIZADOS,
    "infosalmon.cl": ESPECIALIZADOS,
    "ladevi.info": ESPECIALIZADOS,
    "larepublica.co": ESPECIALIZADOS,
    "latamfintech.co": ESPECIALIZADOS,
    "latinspots.com": ESPECIALIZADOS,
    "lexlatin.com": ESPECIALIZADOS,
    "marketbeat.com": ESPECIALIZADOS,
    "marketwatch.com": ESPECIALIZADOS,
    "merca20.com": ESPECIALIZADOS,
    "mineriaenlinea.com": ESPECIALIZADOS,
    "mineriaydesarrollo.com": ESPECIALIZADOS,
    "mineriayfuturo.cl": ESPECIALIZADOS,
    "mining-technology.com": ESPECIALIZADOS,
    "mining.com": ESPECIALIZADOS,
    "miningmx.com": ESPECIALIZADOS,
    "miningpress.com": ESPECIALIZADOS,
    "miningweekly.com": ESPECIALIZADOS,
    "mobiletime.la": ESPECIALIZADOS,
    "modaes.com": ESPECIALIZADOS,
    "mongabay.com": ESPECIALIZADOS,
    "mundomaritimo.cl": ESPECIALIZADOS,
    "mundomineria.cl": ESPECIALIZADOS,
    "northernminer.com": ESPECIALIZADOS,
    "peru-retail.com": ESPECIALIZADOS,
    "pharmabiz.net": ESPECIALIZADOS,
    "portalportuario.cl": ESPECIALIZADOS,
    "produ.com": ESPECIALIZADOS,
    "redimin.cl": ESPECIALIZADOS,
    "revistacrisol.cl": ESPECIALIZADOS,
    "revistalogistec.com": ESPECIALIZADOS,
    "rumbominero.com": ESPECIALIZADOS,
    "seafoodsource.com": ESPECIALIZADOS,
    "simplywall.st": ESPECIALIZADOS,
    "stockanalysis.com": ESPECIALIZADOS,
    "supermercadoaldia.cl": ESPECIALIZADOS,
    "telesemana.com": ESPECIALIZADOS,
    "tradingview.com": ESPECIALIZADOS,
    "valoraanalitik.com": ESPECIALIZADOS,
    "yogonet.com": ESPECIALIZADOS,
    "zonebourse.com": ESPECIALIZADOS,
    # Organismos públicos, superintendencias, tribunales, ministerios, gobiernos regionales y municipalidades que `_RE_GOB` no ve.
    "1ta.cl": GOBIERNO,
    "academiajudicial.cl": GOBIERNO,
    "aduana.cl": GOBIERNO,
    "ayudamineduc.cl": GOBIERNO,
    "cenabast.cl": GOBIERNO,
    "cnachile.cl": GOBIERNO,
    "cne.cl": GOBIERNO,
    "cntv.cl": GOBIERNO,
    "conaf.cl": GOBIERNO,
    "consejotransparencia.cl": GOBIERNO,
    "coordinador.cl": GOBIERNO,
    "corfo.cl": GOBIERNO,
    "cplt.cl": GOBIERNO,
    "dirtrab.cl": GOBIERNO,
    "dtpm.cl": GOBIERNO,
    "fiscaliadechile.cl": GOBIERNO,
    "fiscalizacion.cl": GOBIERNO,
    "fne.cl": GOBIERNO,
    "fonasa.cl": GOBIERNO,
    "gob.cl": GOBIERNO,
    "gob.ec": GOBIERNO,
    "gob.mx": GOBIERNO,
    "gob.pe": GOBIERNO,
    "gobiernosantiago.cl": GOBIERNO,
    "gobiernovalparaiso.cl": GOBIERNO,
    "gorearaucania.cl": GOBIERNO,
    "gorebiobio.cl": GOBIERNO,
    "gorecoquimbo.cl": GOBIERNO,
    "goremagallanes.cl": GOBIERNO,
    "gov.fk": GOBIERNO,
    "gov.uk": GOBIERNO,
    "hacienda.cl": GOBIERNO,
    "indh.cl": GOBIERNO,
    "infolobby.cl": GOBIERNO,
    "ispch.cl": GOBIERNO,
    "lascondes.cl": GOBIERNO,
    "lobarnechea.cl": GOBIERNO,
    "mercadopublico.cl": GOBIERNO,
    "mineduc.cl": GOBIERNO,
    "minpublico.cl": GOBIERNO,
    "minsal.cl": GOBIERNO,
    "minvu.cl": GOBIERNO,
    "muniarauco.cl": GOBIERNO,
    "municipalidadantofagasta.cl": GOBIERNO,
    "municipalidadcasablanca.cl": GOBIERNO,
    "municipalidadcolbun.cl": GOBIERNO,
    "municipalidaddecodegua.cl": GOBIERNO,
    "municipalidadmaipu.cl": GOBIERNO,
    "municipalidadosorno.cl": GOBIERNO,
    "municipalidadpucon.cl": GOBIERNO,
    "municipalidadrenaico.cl": GOBIERNO,
    "municoquimbo.cl": GOBIERNO,
    "munifrutillar.cl": GOBIERNO,
    "munimacul.cl": GOBIERNO,
    "munipemuco.cl": GOBIERNO,
    "munipuchuncavi.cl": GOBIERNO,
    "munirinconada.cl": GOBIERNO,
    "munistgo.cl": GOBIERNO,
    "munivina.cl": GOBIERNO,
    "pdichile.cl": GOBIERNO,
    "presidencia.cl": GOBIERNO,
    "prochile.cl": GOBIERNO,
    "sag.cl": GOBIERNO,
    "sbif.cl": GOBIERNO,
    "scj.cl": GOBIERNO,
    "sec.cl": GOBIERNO,
    "senapred.cl": GOBIERNO,
    "sence.cl": GOBIERNO,
    "seremidesaludbiobio.cl": GOBIERNO,
    "seremidesaludnuble.cl": GOBIERNO,
    "seremisalud15.cl": GOBIERNO,
    "sernapesca.cl": GOBIERNO,
    "sernatur.cl": GOBIERNO,
    "servel.cl": GOBIERNO,
    "serviciocivil.cl": GOBIERNO,
    "sesuperior.cl": GOBIERNO,
    "subpesca.cl": GOBIERNO,
    "tribunalambiental.cl": GOBIERNO,
    "tribunalconstitucional.cl": GOBIERNO,
    "uaf.cl": GOBIERNO,
    # Repositorios, revistas y centros universitarios.
    "cedeus.cl": ACADEMICO,
    "ox.ac.uk": ACADEMICO,
    "redalyc.org": ACADEMICO,
    "unirioja.es": ACADEMICO,
    "uoh.cl": ACADEMICO,
    # Perfiles de empresas y personas, y opiniones y comparadores (colegios, médicos, software).
    "all.biz": DIRECTORIOS,
    "capterra.cl": DIRECTORIOS,
    "cbinsights.com": DIRECTORIOS,
    "chilerutempresa.cl": DIRECTORIOS,
    "chilopina.com": DIRECTORIOS,
    "comparasoftware.cl": DIRECTORIOS,
    "contactout.com": DIRECTORIOS,
    "datalux.cl": DIRECTORIOS,
    "doctoralia.cl": DIRECTORIOS,
    "doris.school": DIRECTORIOS,
    "fellerate.cl": DIRECTORIOS,
    "genealog.cl": DIRECTORIOS,
    "grandescolegios.cl": DIRECTORIOS,
    "leadiq.com": DIRECTORIOS,
    "mercantil.com": DIRECTORIOS,
    "micole.net": DIRECTORIOS,
    "opinautos.com": DIRECTORIOS,
    "pitchbook.com": DIRECTORIOS,
    "rocketreach.co": DIRECTORIOS,
    "signalhire.com": DIRECTORIOS,
    "theorg.com": DIRECTORIOS,
    "timeshighereducation.com": DIRECTORIOS,
    "tracxn.com": DIRECTORIOS,
    "zoominfo.com": DIRECTORIOS,
    # Reseñas de viaje, contenido de estudiantes y plataformas de usuarios.
    "booking.com": UGC,
    "buenastareas.com": UGC,
    "clubensayos.com": UGC,
    "coursehero.com": UGC,
    "docer.cl": UGC,
    "docsity.com": UGC,
    "hoteles.com": UGC,
    "monografias.com": UGC,
    "prezi.com": UGC,
    "sikayetvar.com": UGC,
    "substack.com": UGC,
    "trip.com": UGC,
    "vivino.com": UGC,
    "wanderlog.com": UGC,
}

#: Empresas (del Estado y otras) que no son marcas medidas: por nombre son «Fuentes corporativas de
#: terceros» (son empresas, no gobierno). Las que SÍ son marcas medidas (Metro, EFE, Correos,
#: BancoEstado, Codelco, Enami, TVN) no van aquí: su sitio lo declara C16 y la regla de oficiales
#: las deja propias en su ficha y de terceros en las demás. Una empresa de esta lista que pase a
#: ser marca medida se declara en C16 y gana igual (lo propio manda sobre el nombre).
CORPORATIVOS_NO_MEDIDOS = frozenset(
    "enap.cl zofri.cl polla.cl casamoneda.cl puertovalparaiso.cl mapache.ai metrogasesp.com naturgy.com redinter.cl tiendanube.com".split()
)

# Reglas de dominio en orden de prioridad. Una sola tabla: el orden ES la regla.
_REGLAS_DOMINIO: tuple[tuple[str, re.Pattern[str]], ...] = (
    (WIKI, _RE_WIKI),
    (GOBIERNO, _RE_GOB),
    (ACADEMICO, _RE_ACAD),
    (UGC, _RE_UGC),
    (MAINSTREAM, _RE_MAIN_PRIORITARIO),
    (DIRECTORIOS, _RE_DIRECTORIOS),
    (ESPECIALIZADOS, _RE_ESP),
    (MAINSTREAM, _RE_MAIN),
)

#: Reglas por host: se evalúan sobre el host completo (sin `www.`) ANTES de plegar a
#: dominio registrable, porque el tipo depende del subdominio. Una por fila; gana la
#: primera. Las exactas comparan el host entero; las de sufijo, el host o cualquiera de
#: sus subdominios.
_HOSTS_EXACTOS: tuple[tuple[str, str], ...] = (
    ("finance.yahoo.com", ESPECIALIZADOS),
    ("finanzas.yahoo.com", ESPECIALIZADOS),
    ("play.google.com", UGC),
    ("apps.apple.com", UGC),
    ("podcasts.apple.com", UGC),
    ("groups.google.com", UGC),
    # Diario y Radio Universidad de Chile: un medio, en cualquier ficha (también en
    # la de la universidad, que declara `uchile.cl` como oficial; ver `regla_de_oficiales`).
    ("radio.uchile.cl", MAINSTREAM),
    # Radio JGM, de la Universidad de Chile: también un medio.
    ("radiojgm.uchile.cl", MAINSTREAM),
)
_SUFIJOS_DE_HOST: tuple[tuple[str, str], ...] = (
    (".finance.yahoo.com", ESPECIALIZADOS),
    (".finanzas.yahoo.com", ESPECIALIZADOS),
    (".radio.uchile.cl", MAINSTREAM),
    (".radiojgm.uchile.cl", MAINSTREAM),
)
#: Host de un traductor: el tipo sale del sitio traducido (parámetro `u` de la URL).
HOST_TRADUCTOR = "translate.google.com"
#: Hosts cuyo tipo depende de la URL completa y no solo del host: quien guarde
#: resultados por host no puede reutilizarlos entre URLs de estos.
HOSTS_QUE_DEPENDEN_DE_LA_URL = frozenset({HOST_TRADUCTOR})


def _sin_www(host: str | None) -> str | None:
    if not host:
        return None
    h = host.lower()
    return h[4:] if h.startswith("www.") else h


def _regla_de_host(host: str | None) -> tuple[str, str] | None:
    """`(categoría, host de la regla)` de la regla por host que calza, o None.
    El host de la regla es el exacto, o el sufijo sin su punto inicial."""
    h = _sin_www(host)
    if h is None:
        return None
    for exacto, categoria in _HOSTS_EXACTOS:
        if h == exacto:
            return categoria, exacto
    for sufijo, categoria in _SUFIJOS_DE_HOST:
        if h.endswith(sufijo):
            return categoria, sufijo[1:]
    return None


def _categoria_por_host(host: str | None) -> str | None:
    r = _regla_de_host(host)
    return r[0] if r is not None else None


# ---------------------------------------------------------------------------
# Dominio registrable
# ---------------------------------------------------------------------------
_RE_SUFIJO_COMPUESTO = re.compile(r"\.(gob|com|net|org|co|edu|gov|ac)\.[a-z]{2}$")
_RE_TRES_ETIQUETAS = re.compile(r"([^.]+\.[^.]+\.[a-z]{2})$")
_RE_DOS_ETIQUETAS = re.compile(r"([^.]+\.[a-z]+)$")


def dominio_registrable(host: str | None) -> str | None:
    """Pliega un host a su dominio registrable (eTLD+1 simplificado), en minúsculas.

    Mismo criterio del artefacto, para que `indeed.com` y `cl.indeed.com` sean un
    solo dominio: si el host termina en `.{gob|com|net|org|co|edu|gov|ac}.XX` se
    conservan tres etiquetas; si no, dos. Devuelve None si no hay dominio o no
    parsea (p. ej. una IP): esas citas quedan «Otras fuentes».
    """
    if not host:
        return None
    h = host.lower()
    patron = _RE_TRES_ETIQUETAS if _RE_SUFIJO_COMPUESTO.search(h) else _RE_DOS_ETIQUETAS
    m = patron.search(h)
    return m.group(1) if m else None


# ---------------------------------------------------------------------------
# Concentración por marca (criterio de «corporativa»)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Concentracion:
    """Cómo se reparten entre marcas las citas de un dominio registrable."""

    citas_con_marca: int
    citas_marca_top: int

    @property
    def participacion_top(self) -> float:
        return self.citas_marca_top / self.citas_con_marca if self.citas_con_marca else 0.0

    def es_corporativa(self) -> bool:
        return (
            self.citas_con_marca >= MIN_CITAS_CON_MARCA
            and self.participacion_top >= UMBRAL_CONCENTRACION
        )


def concentracion_por_dominio(
    citas: Iterable[tuple[str | None, str | None]],
) -> dict[str, Concentracion]:
    """Calcula la concentración por dominio registrable.

    `citas` son pares `(dominio_real, brand_id)`, uno por fuente citada (sin
    deduplicar). Las citas con `brand_id` None o sin dominio parseable no cuentan.
    """
    por_dominio: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for dominio, marca in citas:
        d = dominio_registrable(dominio)
        if d is None or marca is None:
            continue
        por_dominio[d][marca] += 1
    return {
        d: Concentracion(sum(m.values()), max(m.values())) for d, m in por_dominio.items()
    }


# ---------------------------------------------------------------------------
# Clasificación
# ---------------------------------------------------------------------------
def clasificar_dominio(
    dominio: str | None,
    concentracion: Concentracion | None = None,
    *,
    usar_concentracion: bool = False,
) -> str:
    """Categoría de un dominio o host, solo por nombre.

    Primero las reglas por host (sobre el host completo) y después las de dominio
    (sobre el registrable). Un host de traductor, sin la URL, no tiene tipo.
    Solo por nombre. Un dominio que no calza ninguna regla queda «Otras fuentes»:
    desde que la regla previa de oficiales reemplazó a la de concentración, la concentración por marca ya no lo vuelve corporativo. Con
    `usar_concentracion=True` (solo para reproducir la tabla histórica del
    artefacto) y la `concentracion` del dominio, devuelve `corp` como antes.
    """
    por_host = _categoria_por_host(dominio)
    if por_host is not None:
        return por_host
    d = dominio_registrable(dominio)
    if d is None or _sin_www(dominio) in HOSTS_QUE_DEPENDEN_DE_LA_URL:
        return SIN_CLASIFICAR
    explicita = _DOMINIOS_CLASIFICADOS.get(d)
    if explicita is not None:
        return explicita
    if d in CORPORATIVOS_NO_MEDIDOS:
        return CORPORATIVAS_TERCEROS
    for categoria, patron in _REGLAS_DOMINIO:
        if patron.search(d):
            return categoria
    if usar_concentracion and concentracion is not None and concentracion.es_corporativa():
        return CORPORATIVAS
    return SIN_CLASIFICAR


@dataclass(frozen=True)
class ContextoCita:
    """Lo que una regla contextual puede mirar: la cita completa, no solo el dominio."""

    url: str | None
    marca: str | None
    dominio: str | None  # dominio registrable ya plegado
    categoria_por_dominio: str
    #: Host de la cita (sin plegar). La regla de oficiales lo usa cuando no hay
    #: URL: una cita de redirector aún sin resolver trae solo el dominio.
    host: str | None = None


#: Una regla previa devuelve una categoría, o None para dejar pasar a la siguiente.
ReglaPrevia = Callable[[ContextoCita], "str | None"]

#: Sin reglas previas no hay oficiales: quien conoce C16 arma la suya con
#: `regla_de_oficiales`. Vacía a propósito (el módulo no lee Firestore).
REGLAS_PREVIAS_POR_DEFECTO: tuple[ReglaPrevia, ...] = ()


#: Categorías por nombre que un oficial de otra marca (fuera del grupo) sí reclasifica.
_CEDEN_ANTE_OFICIAL_AJENO = frozenset({SIN_CLASIFICAR, UGC})

#: Sitios oficiales que son propios SOLO de la marca que los declara: no se comparten
#: con las demás marcas de su grupo. `uchile.cl` es de la Universidad de Chile; el
#: Hospital Clínico, su hija, no es dueño de ese dominio ni de sus subdominios (el
#: suyo es `redclinica.cl`). En la ficha del hospital `uchile.cl` conserva su
#: categoría por nombre (académico), como lo oficial de cualquier otra marca.
SITIOS_SIN_GRUPO = frozenset({"uchile.cl"})


def vale_para_el_grupo(fuente: Mapping) -> bool:
    """Si un documento de C16 cuenta como propio para las demás marcas del grupo
    de la marca que lo declara (todo, salvo los sitios de `SITIOS_SIN_GRUPO`)."""
    return not (fuente.get("tipo") == TIPO_SITIO and fuente.get("clave") in SITIOS_SIN_GRUPO)


def _cubre_al_host_con_nombre(fuente: Mapping, host_de_la_regla: str) -> bool:
    """Si un documento sigue valiendo ante una regla por host con categoría propia:
    las cuentas sí; un sitio solo si es ese host o uno de sus subdominios, nunca si
    lo cubre desde arriba (`uchile.cl` no cubre `radio.uchile.cl`, que es un medio)."""
    if fuente.get("tipo") != TIPO_SITIO:
        return True
    clave = fuente.get("clave") or ""
    return clave == host_de_la_regla or clave.endswith("." + host_de_la_regla)


def regla_de_oficiales(
    fuentes: Iterable[Mapping],
    del_grupo: Mapping[str, Iterable[str]] | None = None,
) -> ReglaPrevia:
    """Regla previa a partir de los documentos de C16 (`segunlaia_fuentes_oficiales`).

    Con la URL y la marca de la pregunta: si la marca la declara oficial suya,
    `corp_propia`; si la declara alguna de las demás marcas de su grupo,
    también `corp_propia`; si la declara otra marca fuera del grupo, `corp_terceros`;
    solo cuando por nombre quedaría «Otras fuentes» o en redes y foros (
    gana la categoría del sitio: un medio, organismo, wiki o universidad oficial
    de otra marca conserva la suya); si nadie la declara, None (sigue el camino
    por dominio). `del_grupo` es
    `{marca: demás marcas de su grupo}`; sin él (o sin la marca) no hay grupo.
    Los documentos y el mapa se consultan una sola vez: la regla guarda una copia.
    """
    docs = tuple(fuentes)
    grupo = {m: frozenset(a) for m, a in (del_grupo or {}).items()}

    def regla(ctx: ContextoCita) -> str | None:
        cubren = fuentes_que_cubren(ctx.url, docs, host=ctx.host)
        # Un host con categoría propia por regla de host (medio, especializado...)
        # manda sobre el sitio oficial que lo cubre como subdominio: radio.uchile.cl
        # es un medio aunque la universidad declare uchile.cl.
        por_host = _regla_de_host(ctx.host)
        if por_host is not None and por_host[0] not in _CEDEN_ANTE_OFICIAL_AJENO:
            cubren = [f for f in cubren if _cubre_al_host_con_nombre(f, por_host[1])]
        declaran = {f["brand_id"] for f in cubren}
        if not declaran:
            return None
        declaran_para_el_grupo = {f["brand_id"] for f in cubren if vale_para_el_grupo(f)}
        if ctx.marca is not None and (
            ctx.marca in declaran
            or grupo.get(ctx.marca, frozenset()) & declaran_para_el_grupo
        ):
            return CORPORATIVAS_PROPIAS
        # gana la categoría del sitio. Lo oficial de OTRA marca solo
        # reclasifica lo que por nombre queda en Otras fuentes o en redes y foros;
        # un medio, un organismo, una wiki o una universidad conservan la suya.
        if ctx.categoria_por_dominio in _CEDEN_ANTE_OFICIAL_AJENO:
            return CORPORATIVAS_TERCEROS
        return None

    return regla


def clasificar_cita(
    url: str | None = None,
    marca: str | None = None,
    *,
    dominio: str | None = None,
    concentracion: Concentracion | None = None,
    usar_concentracion: bool = False,
    reglas_previas: Sequence[ReglaPrevia] = REGLAS_PREVIAS_POR_DEFECTO,
) -> str:
    """Categoría de una cita, con la firma que necesitará la clasificación final.

    Hoy el resultado depende solo del dominio (y de su concentración); `url` y
    `marca` se pasan a `reglas_previas`, que pueden anular la categoría por
    dominio. Si `dominio` no se entrega se deriva de `url`.
    """
    host = dominio if dominio is not None else _host_de_url(url)
    if _sin_www(host) == HOST_TRADUCTOR:
        return _clasificar_traducida(
            url, marca, concentracion, usar_concentracion, reglas_previas)
    d = dominio_registrable(host)
    # Reglas por host sobre el host completo; las de dominio, sobre el registrable.
    por_dominio = clasificar_dominio(host, concentracion, usar_concentracion=usar_concentracion)
    ctx = ContextoCita(url=url, marca=marca, dominio=d, categoria_por_dominio=por_dominio,
                       host=host)
    for regla in reglas_previas:
        categoria = regla(ctx)
        if categoria is not None:
            return categoria
    return por_dominio


def _clasificar_traducida(url, marca, concentracion, usar_concentracion, reglas_previas) -> str:
    """Una cita a `translate.google.com`: el tipo del sitio traducido (`u`), con las
    mismas reglas, las previas incluidas. Sin `u` legible, o si `u` apunta a otro
    traductor, «Otras fuentes» (no se encadena)."""
    interna = _url_traducida(url)
    interno = _host_de_url(interna)
    if interna is None or interno is None or _sin_www(interno) in HOSTS_QUE_DEPENDEN_DE_LA_URL:
        return SIN_CLASIFICAR
    return clasificar_cita(
        interna, marca, concentracion=concentracion,
        usar_concentracion=usar_concentracion, reglas_previas=reglas_previas)


def _url_traducida(url: str | None) -> str | None:
    """El valor del parámetro `u` de una URL de Translate, o None."""
    if not url:
        return None
    try:
        consulta = urlsplit(url.strip()).query
        valores = parse_qs(consulta).get("u")
    except ValueError:
        return None
    u = (valores[0] if valores else "").strip()
    return u or None


_RE_HOST = re.compile(r"^(?:[a-z][a-z0-9+.-]*://)?(?:[^/@]*@)?([^/:?#]+)", re.IGNORECASE)


def _host_de_url(url: str | None) -> str | None:
    if not url:
        return None
    m = _RE_HOST.match(url.strip())
    if not m:
        return None
    host = m.group(1).lower()
    return host[4:] if host.startswith("www.") else host
