"""La vista `segunlaia.fuentes`: una fuente citada por fila, con su URL real.

POR QUÉ EXISTE. `raw_responses.sources[].url` no siempre es la URL del sitio
citado: algunas superficies entregan un REDIRECTOR propio (ver
`redirectores.py`). Quien lea `sources` sin saberlo publica enlaces muertos y
cuenta un solo dominio donde hay miles; los redirectores, además, caducan.

La regla de resolución tiene que vivir UNA vez y del lado del dato, no
repetida en la consulta de cada consumidor. Esta vista es ese lugar. Por decisión de
proyecto (C12, 2026-10-01) es la FUENTE OFICIAL para cualquier análisis de
fuentes: panel, scoring, informes y consultas ad hoc salen de acá. La única
excepción es depurar la resolución misma.

EL PREFIJO NO SE ESCRIBE ACÁ. El DDL se GENERA desde `REDIRECTORES`, que es
el registro único. Si alguien agrega una superficie con envoltorio, la vista
la cubre al regenerarse y no hay una segunda lista que actualizar por
separado. `test_vista_fuentes.py` fija esa propiedad.

TRES ESTADOS, NO DOS. Es la distinción entre *omitido* y *faltante*:

    no_requeria  la URL original ya es la final (las superficies que no
                 envuelven). Hoy 319.243 de 379.408 fuentes de Alpha.
    resuelta     venía envuelta y se resolvió contra `urls_resueltas`.
    pendiente    venía envuelta y NO hay resolución.

Colapsar `no_requeria` con `pendiente` marcaría 319 mil fuentes buenas como
problemáticas. Colapsar `no_requeria` con `resuelta` haría invisible la
primera resolución que falle. Hoy `pendiente` está vacío —todo resolvió— y
justamente por eso hay que poder representarlo: una vista que no lo exprese
mentiría la primera vez que aparezca.

`sources[].domain` NO SE EXPONE, a propósito. En las filas de Alpha ese campo
quedó con el host del redirector para Gemini (60.165 veces el mismo valor):
se escribieron antes de que `dominio_de_fuente` corrigiera la regla. Un campo
poblado y equivocado pasa cualquier chequeo de presencia — es el defecto que
esta vista existe para tapar, así que no se reimporta. El dominio sale de la
URL final.

Una sola excepción, acotada por prefijo: los envoltorios cuyo dominio sale
del ícono de la fuente (`Redirector.dominio_en == 'icono'`, el `goto` de
Google AI Mode). Ahí el dominio se conoce desde la captura aunque la página
exacta no se haya resuelto, y `sources[].domain` es ese dominio (vacío si no
se pudo saber, nunca el host de Google). Sin `url_final`, `dominio_real` lo
toma de ahí; en cualquier otra fuente sin `url_final` queda NULL.

Y los proxies (`redirectores.PROXIES`, translate.google.com) y su destino
(`*.translate.goog`): no son envoltorios —el link sigue abriendo y es la
`url_final`, `no_requeria`—, pero su host no es el sitio citado. Ahí
`dominio_real` es `sources[].domain`: el sitio del ícono en AI Mode, el del
parámetro `u=` si no hubo ícono (Claude), o el decodificado del host en
`*.translate.goog` (`redirectores.dominio_de_fuente`). Las filas capturadas
antes de esa regla guardan el host del proxy, igual que daría `url_final`.
"""
from __future__ import annotations

from segunlaia.redirectores import PROXIES, REDIRECTORES, SUFIJO_TRANSLATE_GOOG

VISTA = "fuentes"

#: Descripción de cada columna, tal como queda en el `DESCRIBE` de BigQuery.
#: Quien consulte sin abrir la documentación se entera igual.
COLUMNAS: tuple[tuple[str, str], ...] = (
    ("response_id", "Respuesta a la que pertenece la fuente. Une con raw_responses.response_id."),
    ("run_id", "Corrida. SIEMPRE filtrar por acá: la tabla tiene varias corridas conviviendo."),
    ("platform", "Superficie. Ojo: 'gemini' son dos superficies (api envuelve, scraped no)."),
    ("method", "'api' o 'scraped'."),
    ("level", "'brand' o 'category'."),
    ("brand_id", "Marca, o NULL en preguntas de categoría."),
    ("category_id", "Categoría, o NULL en preguntas de marca."),
    ("reactivo_id", "Reactivo de la batería."),
    ("registro", "Registro del texto: base, financiero o laboral."),
    ("run_index", "Número de repetición. Dos filas que solo difieren acá son la MISMA pregunta."),
    ("captured_at", "Cuándo se capturó la respuesta."),
    ("position", "Posición de la fuente dentro de la respuesta, tal como vino."),
    ("title", "Título de la fuente tal como vino. En Gemini/api la superficie pone acá el dominio, no un título."),
    ("url_original", "La URL tal como la entregó la superficie. Puede ser un redirector efímero."),
    (
        "url_final",
        "La URL del sitio citado. Igual a url_original cuando no hacía falta resolver; "
        "la resolución cuando venía envuelta; NULL si está pendiente. NUNCA es un redirector.",
    ),
    (
        "dominio_real",
        "Dominio del sitio citado, sin 'www.', derivado de url_final. En un link de "
        "translate.google.com o *.translate.goog, el sitio que la captura sacó del ícono, del "
        "parámetro u= o del host traducido. Sin url_final: el "
        "dominio que la captura sacó del ícono si la URL es un envoltorio de ícono "
        "(google.com/goto de AI Mode); si no, NULL. No se deriva nunca del redirector: eso "
        "daba un solo dominio para 60.165 fuentes.",
    ),
    (
        "estado_resolucion",
        "'no_requeria' (la URL ya era final), 'resuelta' (venía envuelta y se resolvió) o "
        "'pendiente' (venía envuelta y no hay resolución). Son tres estados distintos: "
        "'no_requeria' NO es un problema y 'pendiente' SÍ.",
    ),
)

DESCRIPCION_VISTA = (
    "Una fuente citada por fila, con la URL del sitio real en vez del redirector. "
    "Puerta de entrada a las fuentes: consumir sources[] directo desde raw_responses "
    "publica enlaces caducados y colapsa los dominios de Gemini en uno solo. "
    "Contrato C12."
)


def _condicion_envoltorio(alias: str = "s") -> str:
    """`TRUE` cuando la URL es uno de los envoltorios declarados.

    Se arma desde `REDIRECTORES` para que el registro gobierne también acá.
    Con la lista vacía la condición es FALSE: sin envoltorios declarados
    ninguna fuente «requiere» resolución, que es la respuesta correcta.
    """
    if not REDIRECTORES:
        return "FALSE"
    return " OR ".join(
        f'STARTS_WITH({alias}.url, "{r.prefijo}")' for r in REDIRECTORES
    )


def _condicion_envoltorio_con_icono(alias: str = "s") -> str | None:
    """`TRUE` cuando la URL es un envoltorio cuyo dominio sale del ícono
    (`dominio_en == 'icono'`); `None` si no hay ninguno declarado."""
    prefijos = [r.prefijo for r in REDIRECTORES if r.dominio_en == "icono"]
    if not prefijos:
        return None
    return " OR ".join(f'STARTS_WITH({alias}.url, "{p}")' for p in prefijos)


def _expr_dominio_real(envoltorio: str) -> str:
    """Host de `url_final` sin `www.`; sin `url_final`, el `sources[].domain`
    de un envoltorio de ícono (ver docstring del módulo)."""
    host = f"""REGEXP_REPLACE(
    NET.HOST(
      CASE
        WHEN NOT ({envoltorio}) THEN s.url
        ELSE u.url_final
      END
    ),
    r'^www\\.', ''
  )"""
    partes = []
    for p in PROXIES:
        # El dominio que guardó la captura: el del ícono, o el host del
        # proxy si no había ícono (Claude), que es lo mismo que daría
        # url_final. Va antes que el host porque el host de url_final es el
        # proxy.
        partes.append(
            f'CASE WHEN STARTS_WITH(s.url, "{p.prefijo}") THEN '
            f"NULLIF(s.domain, '') END")
    # El destino de translate (`<sitio>.translate.goog`): la captura guarda
    # en `domain` el sitio decodificado del host (`dominio_de_translate_goog`).
    partes.append(
        f'CASE WHEN ENDS_WITH(LOWER(NET.HOST(s.url)), "{SUFIJO_TRANSLATE_GOOG}") '
        f"THEN NULLIF(s.domain, '') END")
    icono = _condicion_envoltorio_con_icono()
    if icono is not None:
        # Un envoltorio de ícono que RESOLVIÓ a un proxy (un `goto` de AI Mode
        # que lleva a translate.google.com, caso real del 2026-11-27): el host
        # de `url_final` es el traductor, y el sitio citado es el del ícono
        # que guardó la captura. Va antes que el host. Solo para los de
        # ícono: en Gemini `s.domain` no es confiable (host del redirector
        # en Alpha), y ahí queda el host, como antes.
        proxy_final = " OR ".join(
            [f'STARTS_WITH(u.url_final, "{p.prefijo}")' for p in PROXIES]
            + [f'ENDS_WITH(LOWER(NET.HOST(u.url_final)), "{SUFIJO_TRANSLATE_GOOG}")'])
        partes.append(
            f"CASE WHEN ({icono}) AND ({proxy_final}) THEN NULLIF(s.domain, '') END")
    partes.append(host)
    if icono is not None:
        partes.append(f"CASE WHEN ({icono}) THEN NULLIF(s.domain, '') END")
    if len(partes) == 1:
        return host
    return "COALESCE(\n  " + ",\n  ".join(partes) + "\n  )"


def ddl(project: str, dataset: str) -> str:
    """El `CREATE OR REPLACE VIEW` completo, con descripciones de columna."""
    envoltorio = _condicion_envoltorio()
    cols = ",\n  ".join(
        f'{nombre} OPTIONS(description="{desc}")' for nombre, desc in COLUMNAS
    )
    return f"""CREATE OR REPLACE VIEW `{project}.{dataset}.{VISTA}`
(
  {cols}
)
OPTIONS(description="{DESCRIPCION_VISTA}")
AS
SELECT
  r.response_id,
  r.run_id,
  r.platform,
  r.method,
  r.level,
  r.brand_id,
  r.category_id,
  r.reactivo_id,
  r.registro,
  r.run_index,
  r.captured_at,
  s.position,
  s.title,
  s.url AS url_original,
  CASE
    WHEN NOT ({envoltorio}) THEN s.url
    ELSE u.url_final
  END AS url_final,
  {_expr_dominio_real(envoltorio)} AS dominio_real,
  CASE
    WHEN NOT ({envoltorio}) THEN 'no_requeria'
    WHEN u.url_final IS NOT NULL THEN 'resuelta'
    ELSE 'pendiente'
  END AS estado_resolucion
FROM `{project}.{dataset}.raw_responses` AS r,
  UNNEST(r.sources) AS s
LEFT JOIN `{project}.{dataset}.urls_resueltas` AS u
  ON u.url_redirectora = s.url
"""
