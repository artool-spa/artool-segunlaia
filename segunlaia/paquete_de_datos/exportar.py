"""El exportador del paquete de datos publicados.

Lee una medición de BigQuery (con un pin exacto) y escribe el paquete que
describe `docs/PAQUETE_DE_DATOS.md`. El formato no se describe aquí: lo
escriben y lo validan las funciones de `esquema` (`escribir_paquete`,
`depurar_cualitativa`, `reconstruir_fuentes`, `respuesta_ref`, ...).

Uso (solo lectura en BigQuery y Firestore):

    python -m segunlaia.paquete_de_datos.exportar \\
        --proyecto <proyecto> --dataset <dataset> \\
        --run-id <corrida> --matcher <matcher_version> --escenario E \\
        --supresiones <supresiones_version> --destino <carpeta> [--seco] \\
        (--ocultar <rubro>:<marca> ... | --sin-ocultas-adicionales)

Las marcas que el sitio oculta además de las del código se declaran siempre:
con `--ocultar` (una por vez) o, si no hay ninguna, con
`--sin-ocultas-adicionales`. Sin ninguna de las dos el CLI no corre.

Reglas que aplica:

* **Lo mismo que el sitio público.** Los rubros publicados; sin las marcas que
  el sitio oculta (`ocultas_del_sitio_publico`), en ningún archivo; y las
  fuentes clasificadas con las reglas públicas, sin el tipo «Gremios y
  asociaciones» (`clasificacion_publica`).
* **Lista blanca de columnas.** Cada consulta declara en `LISTA_BLANCA` las
  columnas que puede proyectar. Antes de leer se mide el esquema del
  resultado con un dry-run de BigQuery, y se vuelve a mirar en el resultado:
  una columna fuera de la lista detiene la exportación.
* **Modo seco.** `--seco` estima los bytes de cada consulta con un dry-run y
  no lee datos. Sin `--seco` también se estima primero, y la exportación no
  corre si la suma pasa `--tope-gb`.
* **Sal nueva por paquete.** `respuesta_ref` usa una sal aleatoria que vive
  solo en memoria: no se escribe en disco ni en un log.
* **Guardia de cobertura.** Si las citas publicadas cubren más del umbral de
  alguna respuesta, el paquete no se escribe y se listan esas respuestas.
  Por debajo, solo se informa la distribución en el manifiesto.
* **Firestore es opcional.** Sin él (`--sin-firestore`), los rubros salen de
  `--rubros` o de la lista del código, no hay sitios oficiales y la zona
  cualitativa sale sin decisiones del administrador. Se avisa por consola.
"""
from __future__ import annotations

import argparse
import math
import os
import re
import secrets
import sys
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Mapping, Protocol, Sequence

from segunlaia.paquete_de_datos import esquema as E

# ------------------------------------------------------------ lista blanca

#: Las columnas que puede proyectar cada consulta, y ninguna más. La clave es
#: la parte del nombre de la consulta antes de `:` (`puntajes:visibilidad` →
#: `puntajes`). `answer_text`, `raw_item`, `title`, `url_original`,
#: `sujeto_nombre`, `organismo`, `monto` y `salida_cruda` no están en
#: ninguna: el texto de las respuestas solo se lee como `LENGTH(...)`.
LISTA_BLANCA: dict[str, frozenset[str]] = {
    "puntajes": frozenset({
        "brand_id", "nombre", "category_id", "categoria_marcas", "dimension",
        "dimensiones_del_indice", "puntaje", "posicion_categoria",
        "empatada_con", "percentil_en_categoria", "respuestas", "calculado_at",
        "presencia", "prominencia"}),
    "superficies": frozenset({
        "brand_id", "category_id", "plataforma", "peso", "peso_es_juicio",
        "puntaje", "respuestas", "presencia", "prominencia"}),
    "nombradas": frozenset({"category_id", "brand_id"}),
    "apertura": frozenset({
        "brand_id", "category_id", "plataforma", "reactivo_id", "respuestas",
        "apariciones"}),
    "conteo": frozenset({
        "brand_id", "category_id", *E.CLAVES_DE_CONTEO, "total"}),
    "fuentes": frozenset({
        "response_id", "plataforma", "nivel_bq", "brand_id", "category_id",
        "reactivo_id", "registro", "run_index", "position", "url_final",
        "dominio_real", "estado_resolucion"}),
    "preguntas": frozenset({
        "nivel_bq", "brand_id", "category_id", "reactivo_id", "registro",
        "texto", "textos"}),
    "preguntas_conviene": frozenset({"brand_id", "registro", "prompt_text"}),
    "extraccion_respuestas": frozenset({
        "response_id", "run_id", "extractor_version", "brand_id", "platform",
        "reactivo_id", "registro", "web_search", "estado", "con_fuente"}),
    "extraccion_items": frozenset({
        "item_id", "response_id", "run_id", "extractor_version", "brand_id",
        "platform", "reactivo_id", "registro", "web_search", "con_fuente",
        "orden", "seccion", "campo", "tema", "tema_libre", "signo", "valor",
        "clave", "cita", "pos_char", "largo", "verificacion"}),
    "largos": frozenset({"response_id", "largo_respuesta"}),
    "resumen_rubros": frozenset({"category_id", "puntaje_medio", "puntaje_max",
                                 "marcas_en_cero"}),
    "ocultas": frozenset({"brand_id", "category_id", "puntaje"}),
    "medicion": frozenset({
        "plataforma", "platform_detail", "respuestas", "desde", "hasta"}),
}

#: Las secciones de la extracción que la salida pública lee
#: (`consolidar.ficha_cualitativa(..., incluir_privada=False)`). Episodios y
#: quejas no salen de BigQuery.
SECCIONES_PUBLICAS = ("descripcion", "conviene", "atributo", "ficha")
#: Las columnas de la tabla de ítems que solo usan los episodios y quejas: no
#: se proyectan, y la consolidación las recibe vacías.
COLUMNAS_SOLO_PRIVADAS = ("organismo", "anio", "monto", "sujeto", "sujeto_nombre")
#: Los reactivos de marca cuyas respuestas pueden aportar una cita a la zona
#: cualitativa (descripción, «¿Conviene?» y atributos). Sus largos alimentan
#: la guardia de cobertura.
REACTIVOS_CON_CITAS = ("2.1", "2.2", "4.1", "4.3")

#: Los nombres de archivo de cada dimensión → el valor de `dimension`.
DIMENSIONES = E.DIMENSIONES


class ColumnaFueraDeLista(RuntimeError):
    """Una consulta proyecta una columna que no está en `LISTA_BLANCA`."""


class TopeExcedido(RuntimeError):
    """La estimación de bytes pasa el tope: no se lee nada."""


class EnVariasDistinto(RuntimeError):
    """El sitio marcaría «en varias categorías» a marcas distintas de las que
    el paquete permite deducir: hace falta un campo nuevo en el contrato."""


class CoberturaExcedida(RuntimeError):
    """Alguna respuesta queda cubierta por sus citas publicadas sobre el
    umbral: el paquete no se escribe."""

    def __init__(self, umbral: float, sobre: list[dict]) -> None:
        self.umbral = umbral
        self.sobre = sobre
        lineas = "\n".join(
            f"  {s['response_id']}  {s['brand_id']}  {s['plataforma']}  "
            f"{s['reactivo_id']}  {s['cobertura']:.1%}" for s in sobre)
        super().__init__(
            f"{len(sobre)} respuestas quedan cubiertas por sus citas publicadas "
            f"sobre el umbral de {umbral:.0%}; el paquete no se escribe:\n{lineas}")


def exigir_lista_blanca(nombre: str, columnas: Iterable[str]) -> None:
    """Falla si `columnas` tiene algo fuera de la lista de la consulta (o si
    la consulta no tiene lista)."""
    base = nombre.split(":", 1)[0]
    permitidas = LISTA_BLANCA.get(base)
    if permitidas is None:
        raise ColumnaFueraDeLista(f"la consulta {nombre!r} no tiene lista blanca")
    fuera = sorted(set(columnas) - permitidas)
    if fuera:
        raise ColumnaFueraDeLista(
            f"la consulta {nombre!r} proyecta columnas fuera de la lista blanca: {fuera}")


# ------------------------------------------------------------------- lector

@dataclass(frozen=True)
class Consulta:
    nombre: str
    sql: str
    params: Mapping[str, Any] = field(default_factory=dict)


class Lector(Protocol):
    """Quien corre las consultas. `estimar` no lee datos: devuelve los bytes
    que se facturarían y las columnas del resultado. `leer` devuelve las
    filas y sus columnas. Los dos exigen la lista blanca."""

    def estimar(self, c: Consulta) -> int: ...

    def leer(self, c: Consulta) -> list[dict]: ...

    @property
    def bytes_facturados(self) -> int: ...


def _columnas_planas(esquema: Sequence[Any], nombre: str) -> list[str]:
    """Los nombres de las columnas del resultado. Un RECORD (struct) no se
    acepta: sus campos no se podrían comparar con la lista."""
    out = []
    for f in esquema:
        if getattr(f, "field_type", "") in ("RECORD", "STRUCT"):
            raise ColumnaFueraDeLista(
                f"la consulta {nombre!r} proyecta el registro {f.name!r}: "
                "cada columna va aplanada y por su nombre")
        out.append(f.name)
    return out


class LectorBigQuery:
    """`Lector` sobre un cliente de BigQuery. Solo SELECT: cada job lleva
    `maximum_bytes_billed` (el doble de lo estimado, con un piso) y la lista
    blanca se mide antes (en el dry-run) y después (en el resultado)."""

    PISO_TOPE = 100 * 1024 * 1024

    def __init__(self, cliente: Any) -> None:
        self._c = cliente
        self._estimado: dict[str, int] = {}
        self._facturado = 0

    def _params(self, params: Mapping[str, Any]) -> list:
        from google.cloud import bigquery

        out = []
        for k, v in params.items():
            if isinstance(v, (list, tuple, set, frozenset)):
                out.append(bigquery.ArrayQueryParameter(k, "STRING", sorted(v) if isinstance(v, (set, frozenset)) else list(v)))
            elif isinstance(v, int) and not isinstance(v, bool):
                out.append(bigquery.ScalarQueryParameter(k, "INT64", v))
            else:
                out.append(bigquery.ScalarQueryParameter(k, "STRING", v))
        return out

    def estimar(self, c: Consulta) -> int:
        from google.cloud import bigquery

        cfg = bigquery.QueryJobConfig(query_parameters=self._params(c.params),
                                      dry_run=True, use_query_cache=False)
        job = self._c.query(c.sql, job_config=cfg)
        exigir_lista_blanca(c.nombre, _columnas_planas(job.schema or [], c.nombre))
        self._estimado[c.nombre] = int(job.total_bytes_processed or 0)
        return self._estimado[c.nombre]

    def leer(self, c: Consulta) -> list[dict]:
        from google.cloud import bigquery

        tope = max(2 * self._estimado.get(c.nombre, 0), self.PISO_TOPE)
        cfg = bigquery.QueryJobConfig(query_parameters=self._params(c.params),
                                      maximum_bytes_billed=tope)
        job = self._c.query(c.sql, job_config=cfg)
        filas = job.result()
        exigir_lista_blanca(c.nombre, _columnas_planas(filas.schema or [], c.nombre))
        out = [dict(f) for f in filas]
        self._facturado += int(job.total_bytes_billed or 0)
        return out

    @property
    def bytes_facturados(self) -> int:
        return self._facturado


# ------------------------------------------------------------- Firestore

class Moderacion(Protocol):
    """Lo que el exportador lee de Firestore. Solo lectura. `lee_decisiones`
    y `lee_oficiales` van al manifiesto (`moderacion`)."""

    lee_decisiones: bool
    lee_oficiales: bool

    def rubros_publicados(self) -> list[str] | None: ...

    def oficiales(self) -> list[dict]: ...

    def decisiones(self, run_id: str, extractor_version: str,
                   brand_id: str) -> dict[str, dict]: ...


class SinFirestore:
    """Sin Firestore: sin lista publicada, sin oficiales, sin decisiones."""

    disponible = False
    lee_decisiones = False
    lee_oficiales = False

    def rubros_publicados(self) -> list[str] | None:
        return None

    def oficiales(self) -> list[dict]:
        return []

    def decisiones(self, run_id: str, extractor_version: str,
                   brand_id: str) -> dict[str, dict]:
        return {}


class FirestoreSoloLectura:
    """Las tres lecturas de Firestore, con los nombres de colección como
    parámetros (cada despliegue nombra las suyas). Solo `get` y `stream`."""

    disponible = True
    lee_decisiones = True
    lee_oficiales = True

    def __init__(self, cliente: Any, *, oficiales: str, decisiones: str,
                 publicados: str, doc_publicados: str = "vigentes") -> None:
        self._c = cliente
        self._col_oficiales = oficiales
        self._col_decisiones = decisiones
        self._col_publicados = publicados
        self._doc_publicados = doc_publicados

    def rubros_publicados(self) -> list[str] | None:
        snap = self._c.collection(self._col_publicados).document(
            self._doc_publicados).get()
        if not snap.exists:
            return None
        ids = (snap.to_dict() or {}).get("ids") or []
        return [i for i in ids if isinstance(i, str) and i]

    def oficiales(self) -> list[dict]:
        from segunlaia.api.panel import origenes

        return origenes.cargar_de_firestore(self._c, self._col_oficiales)()

    def decisiones(self, run_id: str, extractor_version: str,
                   brand_id: str) -> dict[str, dict]:
        from segunlaia.api.panel import decisiones_cualitativa as dec
        from segunlaia.cualitativa import consolidar

        leer = dec.leer_de_firestore(self._c, self._col_decisiones)
        return consolidar.decisiones_vigentes(
            leer(consolidar.id_de_documento(run_id, extractor_version, brand_id)))


# ------------------------------------------------- reglas del sitio público

def ocultas_del_sitio_publico(extra: Iterable[tuple[str, str]] = ()
                              ) -> frozenset[tuple[str, str]]:
    """Los pares `(rubro, marca)` que el sitio no muestra: los del código
    (`sin_menciones.OCULTAS_POR_DECISION`) y los de `extra` (`--ocultar`).

    Para reproducir un sitio que oculta más marcas que el código con que se
    corre el exportador, se nombran con `--ocultar rubro:marca`, o se corre el
    exportador desde el mismo código que sirve ese sitio."""
    from segunlaia.api.panel import sin_menciones as SM

    return frozenset({*SM.OCULTAS_POR_DECISION, *extra})


def par_oculto(texto: str) -> tuple[str, str]:
    """`rubro:marca` → `(rubro, marca)`, para `--ocultar`."""
    rubro, sep, marca = texto.partition(":")
    if not sep or not re.fullmatch(E._SLUG, rubro) or not re.fullmatch(E._SLUG, marca):
        raise argparse.ArgumentTypeError(f"se esperaba rubro:marca, llegó {texto!r}")
    return rubro, marca


@contextmanager
def clasificacion_publica() -> Iterator[None]:
    """La clasificación de fuentes del sitio público: sin el tipo `gremio`.

    El sitio publicado no tiene ese tipo: los dominios de gremios caen en las
    reglas generales. Si `clasificacion_fuentes` lo trae, se quitan de la
    tabla de dominios los que van a `gremio` mientras dura el bloque; si no
    lo trae, no hay nada que quitar."""
    from segunlaia import clasificacion_fuentes as cf

    gremio = getattr(cf, "GREMIOS", None)
    if gremio is None:
        yield
        return
    tabla = cf._DOMINIOS_CLASIFICADOS
    cf._DOMINIOS_CLASIFICADOS = {d: t for d, t in tabla.items() if t != gremio}
    try:
        yield
    finally:
        cf._DOMINIOS_CLASIFICADOS = tabla


def clasificar_de_marca(brand_id: str, url: str | None, dominio_real: str | None,
                        documentos: Sequence[Mapping], grupo: Sequence[str],
                        regla: Any, del_grupo: Sequence[Mapping]
                        ) -> tuple[str, tuple[str, str, str] | None]:
    """La categoría de una cita de una pregunta sobre la marca y, si es
    corporativa propia, `(marca dueña, tipo, clave)` de la fuente oficial que
    la cubre. Es la regla de `origenes.clasificar` y `detalle_de_fuentes`,
    cita por cita."""
    from segunlaia import clasificacion_fuentes as cf
    from segunlaia import fuentes_oficiales as fo

    cat = cf.clasificar_cita(url, brand_id, dominio=dominio_real,
                             reglas_previas=[regla])
    if cat != cf.CORPORATIVAS_PROPIAS:
        return cat, None
    for duena in (brand_id, *grupo):
        doc = fo.fuente_oficial_de(url, duena,
                                   documentos if duena == brand_id else del_grupo,
                                   host=dominio_real)
        if doc is not None:
            return cat, (duena, doc["tipo"], doc["clave"])
    return cat, None


def dominio_de(url: str | None, dominio_real: str | None) -> str | None:
    """El dominio de una cita como lo cuenta el panel (`origenes._host_de`):
    el real de la vista; si falta, el de la URL final. Sin dominio, `None`."""
    from segunlaia import clasificacion_fuentes as cf

    h = (dominio_real or cf._host_de_url(url) or "").lower()
    return h or None


# ---------------------------------------------------------------- el pin

@dataclass(frozen=True)
class Pin:
    run_id: str
    matcher_version: str
    escenario_pesos: str
    supresiones_version: str | None
    confianza_umbral: str
    extractor_version: str

    def para_manifiesto(self) -> dict[str, str]:
        from segunlaia.api.panel import pin as pin_mod

        return {"run_id": self.run_id, "matcher_version": self.matcher_version,
                "escenario_pesos": self.escenario_pesos,
                "supresiones_version": (self.supresiones_version
                                        if self.supresiones_version is not None
                                        else pin_mod.TOKEN_NULL),
                "confianza_umbral": self.confianza_umbral,
                "extractor_version": self.extractor_version}


def formulas(pin: Pin) -> dict[str, str]:
    """`archivo de dimensión → formula_version` de las dimensiones que tienen
    fórmula fijada para el escenario y la confianza del pin."""
    from segunlaia.api.panel import store as st

    out = {}
    for archivo, dim in DIMENSIONES.items():
        try:
            out[archivo] = st.formula_version_de(dim, pin.escenario_pesos,
                                                 pin.confianza_umbral)
        except st.PinSinFormula:
            if archivo == "visibilidad":
                raise
    return out


# --------------------------------------------------------------- consultas

def _tabla(proyecto: str, dataset: str, nombre: str) -> str:
    return f"`{proyecto}.{dataset}.{nombre}`"


@dataclass(frozen=True)
class Alcance:
    """Qué rubros y marcas entran: los publicados (listados) y los pares
    ocultos."""

    visibles: tuple[str, ...]
    ocultas: frozenset[tuple[str, str]]

    @property
    def categorias(self) -> tuple[str, ...]:
        return tuple(sorted(self.visibles))

    @property
    def ocultas_param(self) -> list[str]:
        # `UNNEST([])` de un parámetro vacío no se puede tipar: un valor que
        # no es un par válido.
        return sorted(f"{c}|{b}" for c, b in self.ocultas) or ["|"]


def consultas(pin: Pin, proyecto: str, dataset: str, alcance: Alcance,
              formula: Mapping[str, str]) -> list[Consulta]:
    """Todas las consultas del paquete, con sus parámetros. Ninguna depende
    del resultado de otra: el modo seco las estima todas sin leer datos."""
    from segunlaia.api.panel import sin_menciones as SM
    from segunlaia.api.panel import store as st

    T = lambda n: _tabla(proyecto, dataset, n)  # noqa: E731
    dim_t, det_t = T("dimension_marca_publica"), T("detalle_presencia")
    raw_t, men_t, fue_t = T("raw_responses"), T("menciones"), T("fuentes")
    join = f"{dim_t} d JOIN {det_t} p USING (dimension_id)"
    no_oculta = "CONCAT({c}, '|', {b}) NOT IN UNNEST(@ocultas)"
    base = {"run_id": pin.run_id, "matcher_version": pin.matcher_version,
            "escenario_pesos": pin.escenario_pesos,
            "confianza_umbral": pin.confianza_umbral,
            "supresiones_version": pin.supresiones_version,
            "ocultas": alcance.ocultas_param}

    def de_dim(archivo: str) -> dict:
        return {**base, "dimension": DIMENSIONES[archivo],
                "formula_version": formula[archivo]}

    # Las marcas del paquete: las de un rubro publicado en la Visibilidad, sin
    # los pares ocultos. Con los parámetros de la Visibilidad.
    marcas = (f"marcas AS (SELECT DISTINCT brand_id FROM {dim_t} WHERE {st._C11} "
              f"AND category_id IN UNNEST(@visibles) AND "
              f"{no_oculta.format(c='category_id', b='brand_id')})")
    vis = {**de_dim("visibilidad"), "visibles": list(alcance.visibles)}
    out: list[Consulta] = []
    for archivo in formula:
        p = de_dim(archivo)
        out.append(Consulta(f"puntajes:{archivo}", f"""
SELECT d.brand_id, d.nombre, d.category_id, d.categoria_marcas, d.dimension,
       d.dimensiones_del_indice, d.puntaje, d.posicion_categoria, d.empatada_con,
       d.percentil_en_categoria, d.respuestas, d.calculado_at,
       p.presencia_efectiva AS presencia, p.prominencia AS prominencia
FROM {join}
WHERE {st._C11} AND d.category_id IN UNNEST(@categorias)
  AND {no_oculta.format(c='d.category_id', b='d.brand_id')}
""", {**p, "categorias": list(alcance.categorias)}))
        out.append(Consulta(f"superficies:{archivo}", f"""
SELECT d.brand_id, d.category_id, s.plataforma, s.peso, s.peso_es_juicio,
       s.puntaje, s.respuestas,
       (SELECT x.presencia_efectiva FROM UNNEST(p.superficies) x
        WHERE x.plataforma = s.plataforma) AS presencia,
       (SELECT x.prominencia FROM UNNEST(p.superficies) x
        WHERE x.plataforma = s.plataforma) AS prominencia
FROM {join}, UNNEST(d.superficies) s
WHERE {st._C11} AND d.category_id IN UNNEST(@visibles)
  AND {no_oculta.format(c='d.category_id', b='d.brand_id')}
""", {**p, "visibles": list(alcance.visibles)}))
        out.append(Consulta(
            f"nombradas:{archivo}", SM.sql_de_marcas_nombradas(
                f"{proyecto}.{dataset}.menciones", f"{proyecto}.{dataset}.raw_responses"),
            {"run_id": pin.run_id, "matcher_version": pin.matcher_version,
             "reactivos": list(st.reactivos_de(DIMENSIONES[archivo]))}))
    out.append(Consulta("apertura", f"""
WITH {marcas.replace('SELECT DISTINCT brand_id', 'SELECT DISTINCT brand_id, category_id')},
resp AS (
  SELECT r.response_id, r.platform, r.reactivo_id, r.category_id FROM {raw_t} r
  WHERE r.run_id = @run_id AND r.level = 'category' AND r.status = 'ok'
    AND r.reactivo_id IN UNNEST(@reactivos) AND r.category_id IN UNNEST(@visibles)
),
men AS (
  SELECT DISTINCT response_id, brand_id FROM {men_t}
  WHERE run_id = @run_id AND matcher_version = @matcher_version
)
SELECT m.brand_id, m.category_id, resp.platform AS plataforma, resp.reactivo_id,
       COUNT(*) AS respuestas, COUNTIF(men.response_id IS NOT NULL) AS apariciones
FROM marcas m JOIN resp ON resp.category_id = m.category_id
LEFT JOIN men ON men.response_id = resp.response_id AND men.brand_id = m.brand_id
GROUP BY 1, 2, 3, 4
""", {**vis, "reactivos": list(st.REACTIVOS_VISIBILIDAD)}))
    if "confiabilidad" in formula:
        out.append(Consulta("conteo:confiabilidad", f"""
SELECT brand_id, categoria AS category_id,
       COUNTIF(polaridad = 'positivo') AS a_favor,
       COUNTIF(polaridad = 'neutral') AS neutras,
       COUNTIF(polaridad = 'mixto') AS mixtas,
       COUNTIF(polaridad = 'negativo') AS en_contra,
       COUNTIF(polaridad = 'pendiente') AS pendientes,
       COUNT(*) AS total
FROM {T('polaridad_consenso_p6')}
WHERE run_id = @run_id AND categoria IN UNNEST(@visibles)
  AND reactivo_id IN UNNEST(@reactivos) AND NOT mencion_eliminada
  AND {no_oculta.format(c='categoria', b='brand_id')}
GROUP BY 1, 2
""", {"run_id": pin.run_id, "visibles": list(alcance.visibles),
      "ocultas": alcance.ocultas_param,
      "reactivos": list(st.reactivos_de(DIMENSIONES["confiabilidad"]))}))
    if "recomendacion" in formula:
        out.append(Consulta("conteo:recomendacion", f"""
SELECT brand_id, categoria AS category_id,
       COUNTIF(signo = 1) AS a_favor,
       COUNTIF(etiqueta = 'neutra') AS neutras,
       COUNTIF(etiqueta = 'mixta') AS mixtas,
       COUNTIF(signo = -1) AS en_contra,
       COUNTIF(etiqueta = 'pendiente') AS pendientes,
       COUNT(*) AS total
FROM {T('recomendacion_consenso_p6')}
WHERE run_id = @run_id AND categoria IN UNNEST(@visibles) AND NOT mencion_eliminada
  AND {no_oculta.format(c='categoria', b='brand_id')}
GROUP BY 1, 2
""", {"run_id": pin.run_id, "visibles": list(alcance.visibles),
      "ocultas": alcance.ocultas_param}))
    de_las_marcas = "brand_id IN (SELECT brand_id FROM marcas)"
    out.append(Consulta("fuentes", f"""
WITH {marcas}
SELECT f.response_id, f.platform AS plataforma, f.level AS nivel_bq, f.brand_id,
       f.category_id, f.reactivo_id, f.registro, f.run_index, f.position,
       f.url_final, f.dominio_real, f.estado_resolucion
FROM {fue_t} f
WHERE f.run_id = @run_id
  AND ((f.level = 'brand' AND f.{de_las_marcas})
       OR (f.level = 'category' AND f.category_id IN UNNEST(@visibles)))
""", vis))
    out.append(Consulta("preguntas", f"""
WITH {marcas}
SELECT level AS nivel_bq, brand_id, category_id, reactivo_id, registro,
       ANY_VALUE(prompt_text) AS texto, COUNT(DISTINCT prompt_text) AS textos
FROM {raw_t}
WHERE run_id = @run_id AND prompt_text IS NOT NULL
  AND ((level = 'brand' AND {de_las_marcas})
       OR (level = 'category' AND category_id IN UNNEST(@visibles)))
GROUP BY 1, 2, 3, 4, 5
""", vis))
    ext = {**vis, "extractor_version": pin.extractor_version}
    er_t, ei_t = T("extraccion_respuestas"), T("extraccion_items")
    out.append(Consulta("preguntas_conviene", f"""
WITH {marcas}
SELECT e.brand_id, e.registro AS registro, r.prompt_text AS prompt_text
FROM {er_t} e JOIN {raw_t} r ON r.response_id = e.response_id AND r.run_id = e.run_id
WHERE e.run_id = @run_id AND e.extractor_version = @extractor_version
  AND e.{de_las_marcas} AND e.reactivo_id = '4.1'
  AND e.estado = 'ok' AND r.prompt_text IS NOT NULL
GROUP BY 1, 2, 3
""", ext))
    out.append(Consulta("extraccion_respuestas", f"""
WITH {marcas}
SELECT response_id, run_id, extractor_version, brand_id, platform, reactivo_id,
       registro, web_search, estado, con_fuente
FROM {er_t}
WHERE run_id = @run_id AND extractor_version = @extractor_version AND {de_las_marcas}
""", ext))
    out.append(Consulta("extraccion_items", f"""
WITH {marcas}
SELECT item_id, response_id, run_id, extractor_version, brand_id, platform,
       reactivo_id, registro, web_search, con_fuente, orden, seccion, campo, tema,
       tema_libre, signo, valor, clave, cita, pos_char, largo, verificacion
FROM {ei_t}
WHERE run_id = @run_id AND extractor_version = @extractor_version AND {de_las_marcas}
  AND seccion IN UNNEST(@secciones)
""", {**ext, "secciones": list(SECCIONES_PUBLICAS)}))
    out.append(Consulta("largos", f"""
WITH {marcas}
SELECT response_id, LENGTH(answer_text) AS largo_respuesta
FROM {raw_t}
WHERE run_id = @run_id AND level = 'brand' AND {de_las_marcas}
  AND reactivo_id IN UNNEST(@reactivos)
""", {**vis, "reactivos": list(REACTIVOS_CON_CITAS)}))
    # Sin las marcas que ninguna respuesta nombró: su puntaje no se publica
    # (va vacío), así que tampoco cuenta como 0 en el promedio, el máximo ni
    # las marcas en cero. Las mismas nombradas que `nombradas:visibilidad`.
    nombradas_vis = SM.sql_de_marcas_nombradas(men_t.strip("`"), raw_t.strip("`"))
    out.append(Consulta("resumen_rubros", f"""
SELECT category_id, ROUND(AVG(puntaje), 1) AS puntaje_medio,
       MAX(puntaje) AS puntaje_max, COUNTIF(puntaje = 0) AS marcas_en_cero
FROM {dim_t}
WHERE {st._C11} AND category_id IN UNNEST(@visibles)
  AND CONCAT(category_id, '|', brand_id) IN (
    SELECT CONCAT(category_id, '|', brand_id) FROM ({nombradas_vis}))
GROUP BY 1
""", {**vis, "reactivos": list(st.reactivos_de(DIMENSIONES["visibilidad"]))}))
    out.append(Consulta("ocultas", f"""
SELECT brand_id, category_id, puntaje FROM {dim_t}
WHERE {st._C11} AND category_id IN UNNEST(@visibles)
  AND CONCAT(category_id, '|', brand_id) IN UNNEST(@ocultas)
""", vis))
    out.append(Consulta("medicion", f"""
SELECT platform AS plataforma, platform_detail, COUNT(*) AS respuestas,
       MIN(captured_at) AS desde, MAX(captured_at) AS hasta
FROM {raw_t}
WHERE run_id = @run_id AND status = 'ok'
GROUP BY 1, 2
""", {"run_id": pin.run_id}))
    return out


# ---------------------------------------------------------------- guardia

def tramos_de_citas(salida: Mapping[str, Any]) -> list[tuple[str, int | None, int]]:
    """`(response_id, inicio, largo)` de cada cita literal que publica la zona
    cualitativa: las citas (`texto`), las primeras oraciones y las citas de
    los veredictos. La ficha según las IA no cuenta: sus celdas traen el
    `valor` del extractor, no una cita. Se mide sobre la salida ANTES de `depurar_cualitativa`, que es
    la que todavía sabe de qué respuesta sale cada cita."""
    out: list[tuple[str, int | None, int]] = []

    def visitar(nodo: Any) -> None:
        if isinstance(nodo, dict):
            rid = nodo.get("response_id")
            if isinstance(rid, str):
                for k in ("texto", "primera_oracion", "cita"):
                    if isinstance(nodo.get(k), str):
                        largo = nodo.get("largo")
                        out.append((rid, nodo.get("pos_char"),
                                    int(largo) if largo else len(nodo[k])))
                        break
            for v in nodo.values():
                visitar(v)
        elif isinstance(nodo, list):
            for v in nodo:
                visitar(v)

    visitar(salida.get("publica") or {})
    return out


def cobertura(tramos: Iterable[tuple[int | None, int]], largo: int) -> float:
    """La fracción de una respuesta de `largo` caracteres que cubren sus
    tramos `(inicio, largo)`: la unión de los tramos con posición, más el
    largo de los que no la tienen (como si no se solaparan con nada: la
    cuenta pesimista). Tope 1."""
    if largo <= 0:
        return 1.0
    sin_pos = 0
    intervalos = []
    for ini, n in tramos:
        if ini is None:
            sin_pos += n
        else:
            a, b = max(0, ini), min(largo, ini + n)
            if b > a:
                intervalos.append((a, b))
    cubierto = 0
    fin = -1
    for a, b in sorted(intervalos):
        if a > fin:
            cubierto += b - a
            fin = b
        elif b > fin:
            cubierto += b - fin
            fin = b
    return min(1.0, (cubierto + sin_pos) / largo)


def guardia_de_cobertura(por_respuesta: Mapping[str, float],
                         umbral: float) -> dict[str, Any]:
    """El bloque `guardia_cobertura` del manifiesto. p95 por rango más
    cercano. No decide si bloquea: eso lo hace quien llama."""
    vals = sorted(por_respuesta.values())
    n = len(vals)
    r = lambda x: round(x, 6)  # noqa: E731
    return {
        "umbral_bloqueo": umbral,
        "respuestas_medidas": n,
        "promedio": r(sum(vals) / n) if n else 0.0,
        "p95": r(vals[max(0, math.ceil(0.95 * n) - 1)]) if n else 0.0,
        "maximo": r(vals[-1]) if n else 0.0,
        "respuestas_sobre_umbral": sum(1 for v in vals if v > umbral),
        "respuestas_sobre_75": sum(1 for v in vals if v > E.COBERTURA_DE_REFERENCIA),
        "resultado": "ok",
    }


# ---------------------------------------------------------------- armado

def _iso(v: Any) -> Any:
    if isinstance(v, datetime):
        return v.astimezone(timezone.utc).isoformat() if v.tzinfo else v.isoformat()
    if isinstance(v, date):
        return v.isoformat()
    return v


def _num(v: Any) -> Any:
    """Los números de BigQuery como `int` o `float` de Python."""
    from decimal import Decimal

    return float(v) if isinstance(v, Decimal) else v


def modelo_de(plataforma: str, platform_detail: str | None) -> str | None:
    """El modelo que informa la superficie, o `None` si lo que trae
    `platform_detail` es el proveedor de la captura y no un modelo
    (`<proveedor>/<algo>` con un proveedor distinto de la superficie)."""
    d = (platform_detail or "").strip()
    if not d:
        return None
    if "/" not in d:
        return d
    proveedor, resto = d.split("/", 1)
    return resto if proveedor == plataforma and resto else None


@dataclass
class Resultado:
    estimado: dict[str, int]
    facturado: int = 0
    manifiesto: dict | None = None
    avisos: list[str] = field(default_factory=list)


class Jerarquia(Protocol):
    #: `brand_id` → categorías preguntables (la configuración de marcas).
    preguntables: Mapping[str, Sequence[str]]

    def nombre(self, brand_id: str) -> str | None: ...

    def del_grupo(self, brand_id: str) -> tuple[str, ...]: ...

    def nombres_del_grupo(self, brand_id: str) -> tuple[str, ...]: ...

    def mirada_de_conviene(self, brand_id: str) -> dict: ...


def exigir_en_varias_deducible(filas_vis: Iterable[Mapping], visibles: Sequence[str],
                               marcas: set[str], preguntables: Mapping[str, Sequence[str]],
                               publicadas: Sequence[str]) -> None:
    """El sitio marca una marca «en varias categorías» por su configuración
    (más de un rubro preguntable publicado; en el desglose de un rubro, solo
    por eso) o por sus filas. El paquete no lleva la configuración: quien lo
    carga lo deduce de las filas visibles. Si los dos conjuntos difieren, el
    paquete no puede reproducir el sitio y se falla."""
    pub = set(publicadas)
    por_config = {b for b in marcas
                  if len([c for c in preguntables.get(b, ()) if c in pub]) > 1}
    cuenta: dict[str, int] = defaultdict(int)
    for f in filas_vis:
        if f["category_id"] in visibles:
            cuenta[f["brand_id"]] += 1
    por_filas = {b for b, n in cuenta.items() if n > 1}
    if por_config != por_filas:
        raise EnVariasDistinto(
            "las marcas «en varias categorías» por configuración y por filas visibles "
            f"difieren (solo por configuración: {sorted(por_config - por_filas)}; solo por "
            f"filas: {sorted(por_filas - por_config)}). Quien carga el paquete no puede "
            "deducirlas: hay que agregar el campo `en_varias` al contrato "
            "(docs/PAQUETE_DE_DATOS.md) antes de exportar esta medición.")


def rubros_del_paquete(listados: Sequence[str],
                       ocultas: frozenset[tuple[str, str]]) -> Alcance:
    """Los rubros del paquete son exactamente los publicados."""
    return Alcance(tuple(listados), ocultas)


def exportar(lector: Lector, *, pin: Pin, proyecto: str, dataset: str,
             listados: Sequence[str], moderacion: Moderacion,
             jerarquia: Jerarquia, carpeta: str | Path | None,
             seco: bool = False,
             umbral: float = E.UMBRAL_COBERTURA_POR_OMISION,
             tope_bytes: int = 5 * 10**9,
             ocultas: frozenset[tuple[str, str]] | None = None,
             nombre_de_rubro: Callable[[str], str] | None = None,
             generado_at: str | None = None,
             avisar: Callable[[str], None] = lambda s: print(s, file=sys.stderr),
             ) -> Resultado:
    """Estima, lee, arma y escribe el paquete. Con `seco`, solo estima."""
    from segunlaia.api.panel import publicados, vocabulario

    nombre_de_rubro = nombre_de_rubro or vocabulario.nombre_de_categoria
    ocultas = ocultas_del_sitio_publico() if ocultas is None else ocultas
    formula = formulas(pin)
    alcance = rubros_del_paquete(
        publicados.en_orden_de_la_grilla(listados, nombre_de_rubro), ocultas)
    lista = consultas(pin, proyecto, dataset, alcance, formula)
    res = Resultado(estimado={c.nombre: lector.estimar(c) for c in lista})
    total = sum(res.estimado.values())
    for nombre, b in res.estimado.items():
        avisar(f"  {nombre:32} {b / 1e6:10.1f} MB")
    avisar(f"  {'total estimado':32} {total / 1e6:10.1f} MB")
    if total > tope_bytes:
        raise TopeExcedido(f"la estimación ({total / 1e9:.2f} GB) pasa el tope "
                           f"({tope_bytes / 1e9:.2f} GB): no se lee nada")
    if seco:
        return res
    if carpeta is None:
        raise ValueError("falta la carpeta de destino")
    destino = Path(carpeta)
    if destino.exists() and any(destino.iterdir()):
        raise ValueError(f"{destino} no está vacía")
    if not getattr(moderacion, "disponible", True):
        res.avisos.append("sin Firestore: no hay sitios oficiales y la zona "
                          "cualitativa sale sin decisiones del administrador")
    filas = {c.nombre: lector.leer(c) for c in lista}
    res.facturado = lector.bytes_facturados
    datos = armar(filas, pin=pin, alcance=alcance, formula=formula,
                  moderacion=moderacion, jerarquia=jerarquia, umbral=umbral,
                  nombre_de_rubro=nombre_de_rubro, generado_at=generado_at)
    res.manifiesto = E.escribir_paquete(destino, **datos)
    for a in res.avisos:
        avisar(f"AVISO: {a}")
    return res


def armar(filas: Mapping[str, list[dict]], *, pin: Pin, alcance: Alcance,
          formula: Mapping[str, str], moderacion: Moderacion,
          jerarquia: Jerarquia, umbral: float,
          nombre_de_rubro: Callable[[str], str],
          generado_at: str | None = None) -> dict[str, Any]:
    """Los argumentos de `esquema.escribir_paquete` a partir de las filas de
    cada consulta. Levanta `CoberturaExcedida` antes de devolver nada si la
    guardia bloquea."""
    from segunlaia import clasificacion_fuentes as cf
    from segunlaia.api.panel import cualitativa as cuali
    from segunlaia.api.panel import sin_menciones as SM
    from segunlaia.api.panel import vistas, vocabulario

    oculta = lambda c, b: (c, b) in alcance.ocultas  # noqa: E731

    # ── puntajes y rubros presentes ──────────────────────────────────────
    puntajes: dict[str, list[dict]] = {}
    for archivo in formula:
        puntajes[archivo] = sorted((
            {k: _iso(_num(v)) if k not in ("empatada_con",) else list(v or [])
             for k, v in f.items()}
            for f in filas[f"puntajes:{archivo}"]
            if f["category_id"] in alcance.categorias
            and not oculta(f["category_id"], f["brand_id"])),
            key=lambda f: (f["category_id"], f["brand_id"]))
    # `categoria_marcas` como lo muestra el sitio: sin las ocultas del rubro
    # (la misma resta que `sin_menciones.aplicar`). Quien carga el paquete
    # no vuelve a restar.
    quitadas: dict[str, int] = defaultdict(int)
    for c, _b in alcance.ocultas:
        quitadas[c] += 1
    for fs in puntajes.values():
        for f in fs:
            if f.get("categoria_marcas") is not None:
                f["categoria_marcas"] -= quitadas[f["category_id"]]
    presentes = {f["category_id"] for f in puntajes["visibilidad"]}
    visibles = [c for c in alcance.visibles if c in presentes]
    en_paquete = set(visibles)
    marcas = sorted({f["brand_id"] for f in puntajes["visibilidad"]
                     if f["category_id"] in visibles})
    de_marca = set(marcas)
    exigir_en_varias_deducible(puntajes["visibilidad"], visibles, de_marca,
                               jerarquia.preguntables, alcance.categorias)

    # ── archivos de dimensión ───────────────────────────────────────────
    dimensiones: dict[str, dict] = {}
    for archivo in formula:
        filas_dim = [f for f in puntajes[archivo] if f["category_id"] in en_paquete]
        pares = {(f["brand_id"], f["category_id"]) for f in filas_dim}
        nombradas = {(n["category_id"], n["brand_id"])
                     for n in filas[f"nombradas:{archivo}"]}
        sup: dict[str, list[dict]] = defaultdict(list)
        for s in filas[f"superficies:{archivo}"]:
            if (s["brand_id"], s["category_id"]) in pares and s["category_id"] in visibles:
                sup[f"{s['brand_id']}|{s['category_id']}"].append(
                    {k: _num(s[k]) for k in ("plataforma", "peso", "peso_es_juicio",
                                             "puntaje", "respuestas", "presencia",
                                             "prominencia")})
        # Puesto, empate y percentil publicados: la función con que el panel
        # los recalcula entre las marcas con menciones (`SM.ajustes_de_dimension`).
        ajustes = SM.ajustes_de_dimension(
            filas_dim, {(c, b) for b, c in pares if (c, b) in nombradas})
        for f in filas_dim:
            a = ajustes[(f["category_id"], f["brand_id"])]
            f["posicion_categoria"] = a["posicion_categoria"]
            f["empatada_con"] = list(a["empatada_con"])
            f["percentil_en_categoria"] = E.percentil_publicado(a["percentil_en_categoria"])
            # Sin menciones, el puntaje va vacío: el 0 de la escala es
            # balance o tono neutro, no «no la nombró».
            if a["sin_menciones"]:
                f["puntaje"] = None
        sin_pares = {f"{b}|{c}" for (c, b), a in ajustes.items() if a["sin_menciones"]}
        for k, ss in sup.items():
            if k in sin_pares:
                for s in ss:
                    s["puntaje"] = None
        d: dict[str, Any] = {
            "puntajes": filas_dim,
            "superficies": {k: sorted(v, key=lambda s: (-s["peso"], s["plataforma"]))
                            for k, v in sorted(sup.items())},
            "sin_menciones": sorted([c, b] for (c, b), a in ajustes.items()
                                    if a["sin_menciones"]),
        }
        if archivo == "visibilidad":
            ap: dict[str, list[dict]] = defaultdict(list)
            for a in filas["apertura"]:
                if (a["brand_id"], a["category_id"]) in pares and a["category_id"] in visibles:
                    ap[f"{a['brand_id']}|{a['category_id']}"].append(
                        {k: a[k] for k in ("plataforma", "reactivo_id", "respuestas",
                                           "apariciones")})
            d["apertura"] = {k: sorted(v, key=lambda a: (a["plataforma"], a["reactivo_id"]))
                             for k, v in sorted(ap.items())}
        if archivo in E.CONTEO_DE_DIMENSION:
            conteos = {}
            for c in filas[f"conteo:{archivo}"]:
                clave = (c["brand_id"], c["category_id"])
                if clave in pares and c["category_id"] in visibles and int(c["total"] or 0):
                    conteos[f"{clave[0]}|{clave[1]}"] = {
                        k: int(c[k] or 0) for k in E.CLAVES_DE_CONTEO}
            d[E.CONTEO_DE_DIMENSION[archivo]] = dict(sorted(conteos.items()))
        dimensiones[archivo] = d

    # ── fuentes ─────────────────────────────────────────────────────────
    documentos = moderacion.oficiales()
    del_grupo_docs = [x for x in documentos if cf.vale_para_el_grupo(x)]
    sal = secrets.token_bytes(32)
    detalle: list[dict] = []
    reglas: dict[str, tuple] = {}
    regla_sin_marca = cf.regla_de_oficiales(documentos, {})
    with clasificacion_publica():
        for f in filas["fuentes"]:
            nivel = {"brand": "marca", "category": "categoria"}[f["nivel_bq"]]
            if nivel == "marca" and f["brand_id"] not in de_marca:
                continue
            if nivel == "categoria" and f["category_id"] not in visibles:
                continue
            sujeto = f["brand_id"] if nivel == "marca" else f["category_id"]
            registro = f.get("registro") or "base"
            url, real = f.get("url_final"), f.get("dominio_real")
            if nivel == "marca":
                b = f["brand_id"]
                if b not in reglas:
                    grupo = tuple(jerarquia.del_grupo(b))
                    reglas[b] = (grupo, cf.regla_de_oficiales(documentos, {b: grupo}))
                grupo, regla = reglas[b]
                cat, ofi = clasificar_de_marca(b, url, real, documentos, grupo,
                                               regla, del_grupo_docs)
            else:
                cat = cf.clasificar_cita(url, None, dominio=real,
                                         reglas_previas=[regla_sin_marca])
                ofi = None
            detalle.append({
                "_rid": f["response_id"],
                "respuesta_ref": E.respuesta_ref(sal, f["response_id"]),
                "nivel": nivel,
                "brand_id": f["brand_id"] if nivel == "marca" else None,
                "category_id": f["category_id"] if nivel == "categoria" else None,
                "plataforma": f["plataforma"], "reactivo_id": f["reactivo_id"],
                "registro": registro,
                "pregunta_id": E.id_de_pregunta(nivel, sujeto, f["reactivo_id"], registro),
                "repeticion": int(f["run_index"]),
                "orden": None if f.get("position") is None else int(f["position"]),
                "url": url, "estado_url": f["estado_resolucion"],
                "dominio": dominio_de(url, real), "categoria": cat,
                "oficial_marca": ofi[0] if ofi else None,
                "oficial_tipo": ofi[1] if ofi else None,
                "oficial_clave": ofi[2] if ofi else None,
            })
    del sal
    detalle.sort(key=lambda x: (x["nivel"], x["brand_id"] or "", x["category_id"] or "",
                                x["pregunta_id"], x["plataforma"], x["repeticion"],
                                x["_rid"], -1 if x["orden"] is None else x["orden"],
                                x["url"] or ""))
    for x in detalle:
        del x["_rid"]

    preguntas = []
    for p in filas["preguntas"]:
        nivel = {"brand": "marca", "category": "categoria"}[p["nivel_bq"]]
        sujeto = p["brand_id"] if nivel == "marca" else p["category_id"]
        if (nivel == "marca" and sujeto not in de_marca) or (
                nivel == "categoria" and sujeto not in visibles):
            continue
        if int(p["textos"]) != 1:
            raise ValueError(f"la pregunta {nivel}:{sujeto}:{p['reactivo_id']} tiene "
                             f"{p['textos']} textos; el contrato pide uno")
        registro = p.get("registro") or "base"
        preguntas.append({
            "pregunta_id": E.id_de_pregunta(nivel, sujeto, p["reactivo_id"], registro),
            "nivel": nivel, "brand_id": sujeto if nivel == "marca" else None,
            "category_id": sujeto if nivel == "categoria" else None,
            "reactivo_id": p["reactivo_id"], "registro": registro, "texto": p["texto"]})
    preguntas.sort(key=lambda p: p["pregunta_id"])

    conviene: dict[str, dict[str, list[str]]] = {}
    for p in sorted(filas["preguntas_conviene"],
                    key=lambda p: (p["brand_id"], p["registro"], p["prompt_text"])):
        if p["brand_id"] in de_marca:
            conviene.setdefault(p["brand_id"], {}).setdefault(
                p["registro"], []).append(p["prompt_text"])

    # Los grupos, como los usa el sitio en las fuentes de una marca: de un
    # miembro fuera del paquete van solo su nombre y sus oficiales.
    del_grupo = {b: sorted(g) for b in marcas if (g := tuple(jerarquia.del_grupo(b)))}
    miembros = {m for ms in del_grupo.values() for m in ms}
    oficiales = sorted({(x["brand_id"], x["tipo"], x["clave"]) for x in documentos
                        if x["brand_id"] in de_marca | miembros})
    con_oficiales = {b for b, _t, _k in oficiales}
    grupos = {"del_grupo": del_grupo,
              "nombres": {b: jerarquia.nombre(b) or b
                          for b in sorted(de_marca | miembros)},
              "sin_oficiales": sorted(miembros - con_oficiales)}

    # Las marcas ocultas por decisión sin ninguna fila visible: el rubro al
    # que el sitio lleva su enlace directo (el de mayor puntaje y, si
    # empatan, el primero por id, como `categorias_de_marca`).
    candidatas: dict[str, list[tuple[float, str]]] = defaultdict(list)
    for o in filas["ocultas"]:
        if o["category_id"] in visibles and o["brand_id"] not in de_marca:
            candidatas[o["brand_id"]].append((-float(o["puntaje"]), o["category_id"]))
    redirecciones = {b: min(cs)[1] for b, cs in sorted(candidatas.items())}

    # ── zona cualitativa y guardia ──────────────────────────────────────
    resp_de: dict[str, list[dict]] = defaultdict(list)
    for r in sorted(filas["extraccion_respuestas"], key=lambda r: r["response_id"]):
        resp_de[r["brand_id"]].append(dict(r))
    items_de: dict[str, list[dict]] = defaultdict(list)
    for it in sorted(filas["extraccion_items"], key=lambda i: i["item_id"]):
        items_de[it["brand_id"]].append(
            {**it, **{c: None for c in COLUMNAS_SOLO_PRIVADAS}})
    largos = {x["response_id"]: x["largo_respuesta"] for x in filas["largos"]}
    plataforma_de = {r["response_id"]: r for rs in resp_de.values() for r in rs}
    cualitativas: dict[str, dict] = {}
    tramos: dict[str, list[tuple[int | None, int]]] = defaultdict(list)
    for b in marcas:
        respuestas = resp_de.get(b, [])
        if not respuestas:
            continue
        salida = cuali.ficha_para_pantalla(
            respuestas, items_de.get(b, []), jerarquia.nombres_del_grupo(b),
            es_de_la_organizacion=False,
            decisiones=moderacion.decisiones(pin.run_id, pin.extractor_version, b),
            mirada=jerarquia.mirada_de_conviene(b), preguntas=conviene.get(b))
        if salida is None:
            continue
        for rid, ini, n in tramos_de_citas(salida):
            tramos[rid].append((ini, n))
        cualitativas[b] = E.depurar_cualitativa(salida)
    por_respuesta = {}
    for rid, ts in tramos.items():
        if largos.get(rid) is None:
            raise ValueError(f"la respuesta {rid} tiene citas publicadas y no tiene largo")
        por_respuesta[rid] = cobertura(ts, int(largos[rid]))
    guardia = guardia_de_cobertura(por_respuesta, umbral)
    if guardia["respuestas_sobre_umbral"]:
        sobre = []
        for rid, c in sorted(por_respuesta.items(), key=lambda kv: -kv[1]):
            if c > umbral:
                r = plataforma_de.get(rid, {})
                sobre.append({"response_id": rid, "brand_id": r.get("brand_id"),
                              "plataforma": r.get("platform"),
                              "reactivo_id": r.get("reactivo_id"), "cobertura": c})
        raise CoberturaExcedida(umbral, sobre)

    # ── medición y manifiesto ───────────────────────────────────────────
    por_plat: dict[str, dict[str | None, int]] = defaultdict(dict)
    desde, hasta = [], []
    for m in filas["medicion"]:
        por_plat[m["plataforma"]][m.get("platform_detail")] = int(m["respuestas"])
        desde.append(m["desde"])
        hasta.append(m["hasta"])
    plataformas = []
    for p in E.PLATAFORMAS:
        if p not in por_plat:
            continue
        detalle_mas = max(por_plat[p].items(), key=lambda kv: (kv[1], kv[0] or ""))[0]
        plataformas.append({"plataforma": p, "nombre": vocabulario.nombre_de_plataforma(p),
                            "modelo": modelo_de(p, detalle_mas)})
    calculados = [f["calculado_at"] for fs in puntajes.values() for f in fs
                  if f.get("calculado_at")]
    medicion = {
        "formula_version": {DIMENSIONES[a]: v for a, v in formula.items()},
        "calculado_at": max(calculados) if calculados else None,
        "captura_desde": _iso(min(desde)), "captura_hasta": _iso(max(hasta)),
        "plataformas": plataformas,
    }
    # El resumen de cada rubro (Visibilidad). Como en producción, con las
    # filas de las marcas ocultas por decisión (`store.categorias()` no las
    # recorta); a diferencia de producción, sin las marcas sin menciones,
    # cuyo puntaje el paquete deja vacío (consulta `resumen_rubros`).
    resumen = {r["category_id"]: {"puntaje_medio": _num(r["puntaje_medio"]),
                                  "puntaje_max": _num(r["puntaje_max"]),
                                  "marcas_en_cero": int(r["marcas_en_cero"])}
               for r in filas["resumen_rubros"]}
    rubros = [{"category_id": c, "nombre": nombre_de_rubro(c), **resumen[c]}
              for c in visibles]
    manifiesto = {
        "esquema_version": E.ESQUEMA_VERSION,
        "generado_at": generado_at or datetime.now(timezone.utc).replace(
            microsecond=0).isoformat(),
        "pin": pin.para_manifiesto(),
        "rubros": rubros,
        "moderacion": {"decisiones": moderacion.lee_decisiones,
                       "oficiales": moderacion.lee_oficiales},
        # «Medimos N marcas en M rubros»: sobre la configuración completa de
        # la medición, no solo lo publicado (`vistas.universo_de_marcas`).
        "universo": vistas.universo_de_marcas(jerarquia.preguntables),
        "guardia_cobertura": guardia,
    }
    return {
        "manifiesto": manifiesto, "medicion": medicion, "dimensiones": dimensiones,
        "comunes": {"fuentes": E.reconstruir_fuentes(detalle),
                    "oficiales": [{"brand_id": b, "tipo": t, "clave": k}
                                  for b, t, k in oficiales],
                    "preguntas_conviene": conviene, "preguntas": preguntas,
                    "fuentes_detalle": detalle, "grupos": grupos,
                    "redirecciones": redirecciones},
        "cualitativas": cualitativas,
    }


# --------------------------------------------------------------------- CLI

def _argumentos(argv: list[str] | None) -> argparse.Namespace:
    a = argparse.ArgumentParser(
        prog="python -m segunlaia.paquete_de_datos.exportar",
        description="Exporta el paquete de datos publicados de una medición "
                    "(solo lectura en BigQuery y Firestore).")
    a.add_argument("--proyecto", required=True, help="proyecto de BigQuery")
    a.add_argument("--dataset", required=True, help="dataset de BigQuery")
    a.add_argument("--run-id", required=True)
    a.add_argument("--matcher", required=True, help="matcher_version del índice")
    a.add_argument("--escenario", required=True, help="escenario de pesos")
    a.add_argument("--supresiones", required=True,
                   help="supresiones_version (NULL para la versión nula)")
    a.add_argument("--confianza", default=None,
                   help="confianza_umbral (por omisión, la del panel)")
    a.add_argument("--extractor", default=None,
                   help="versión del extractor (por omisión, la de la corrida)")
    a.add_argument("--destino", help="carpeta vacía donde escribir el paquete")
    a.add_argument("--seco", action="store_true",
                   help="solo estima los bytes de cada consulta (dry-run)")
    a.add_argument("--tope-gb", type=float, default=5.0,
                   help="no lee nada si la estimación pasa este tope (GB)")
    a.add_argument("--umbral-cobertura", type=float,
                   default=E.UMBRAL_COBERTURA_POR_OMISION)
    a.add_argument("--rubros", default=None,
                   help="rubros publicados, separados por comas (manda sobre Firestore)")
    # Qué oculta el sitio además del código es una declaración obligatoria:
    # olvidarla haría entrar al paquete marcas que el sitio no muestra.
    oc = a.add_mutually_exclusive_group(required=True)
    oc.add_argument("--ocultar", type=par_oculto, action="append", default=[],
                    metavar="RUBRO:MARCA",
                    help="una marca más que el sitio no muestra en ese rubro (se repite)")
    oc.add_argument("--sin-ocultas-adicionales", action="store_true",
                    help="el sitio no oculta ninguna marca fuera de las del código")
    a.add_argument("--sin-firestore", action="store_true")
    a.add_argument("--firestore-base", default=None,
                   help="base de Firestore de los datos ((default) si se omite)")
    a.add_argument("--coleccion-oficiales", default=None)
    a.add_argument("--coleccion-decisiones", default=None)
    a.add_argument("--coleccion-publicados", default=None)
    a.add_argument("--marcas-yaml", default="data/brands.alpha.yaml")
    a.add_argument("--categorias-yaml", default="data/categories.alpha.yaml")
    return a.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _argumentos(argv)
    # Los módulos del panel arman nombres de tabla al importarse: que apunten
    # al proyecto pedido (el exportador usa los suyos, explícitos).
    os.environ["BQ_PROJECT"] = args.proyecto
    os.environ["BQ_DATASET"] = args.dataset
    os.environ.setdefault("GCP_PROJECT", args.proyecto)
    from google.cloud import bigquery

    from segunlaia import entorno
    from segunlaia import fuentes_oficiales as fo
    from segunlaia.api.panel import pin as pin_mod
    from segunlaia.api.panel import publicados
    from segunlaia.api.panel import store as st
    from segunlaia.api.panel.jerarquia import Jerarquia as JerarquiaYaml
    from segunlaia.cualitativa import consolidar

    pin = Pin(
        run_id=args.run_id, matcher_version=args.matcher,
        escenario_pesos=args.escenario,
        supresiones_version=pin_mod.supresiones_del_entorno(
            {"SUPRESIONES_VERSION": args.supresiones}),
        confianza_umbral=args.confianza or st.CONFIANZA_UMBRAL,
        extractor_version=args.extractor or pin_mod.extractor_del_entorno({}, args.run_id))
    if args.sin_firestore:
        moderacion: Moderacion = SinFirestore()
    else:
        env = {"BQ_PROJECT": args.proyecto,
               **({"FIRESTORE_DATABASE": args.firestore_base} if args.firestore_base else {})}
        moderacion = FirestoreSoloLectura(
            entorno.firestore_de_datos(env),
            oficiales=args.coleccion_oficiales or fo.COLECCION,
            decisiones=args.coleccion_decisiones or consolidar.COLECCION_DECISIONES,
            publicados=args.coleccion_publicados or publicados.COLECCION)
    if args.rubros:
        listados = [r.strip() for r in args.rubros.split(",") if r.strip()]
        origen = "--rubros"
    else:
        listados = moderacion.rubros_publicados()
        origen = "Firestore"
        if listados is None:
            listados, origen = list(st.CATEGORIAS_LISTADAS), "la lista del código"
    print(f"rubros publicados ({origen}): {len(listados)}", file=sys.stderr)
    jer = JerarquiaYaml.desde_yaml(Path(args.marcas_yaml), Path(args.categorias_yaml))
    lector = LectorBigQuery(bigquery.Client(project=args.proyecto))
    try:
        res = exportar(lector, pin=pin, proyecto=args.proyecto, dataset=args.dataset,
                       listados=listados, moderacion=moderacion, jerarquia=jer,
                       carpeta=args.destino, seco=args.seco,
                       umbral=args.umbral_cobertura,
                       tope_bytes=int(args.tope_gb * 1e9),
                       ocultas=ocultas_del_sitio_publico(args.ocultar))
    except (TopeExcedido, CoberturaExcedida, ColumnaFueraDeLista, EnVariasDistinto) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    if args.seco:
        return 0
    g = res.manifiesto["guardia_cobertura"]
    print(f"paquete escrito en {args.destino}: {len(res.manifiesto['archivos'])} archivos; "
          f"{res.facturado / 1e6:.1f} MB facturados en BigQuery; cobertura: promedio "
          f"{g['promedio']:.1%}, p95 {g['p95']:.1%}, máximo {g['maximo']:.1%} "
          f"({g['respuestas_medidas']} respuestas)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
