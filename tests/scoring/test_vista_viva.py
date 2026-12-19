"""La vista, corrida POR BIGQUERY y no leída por mí.

**Por qué este archivo existe aparte.** Los tests de
`test_polaridad_bq.py` afirman la FORMA del SQL: que el `IF(estado =
'retirada', …)` está, que el filtro de dominio va antes del `QUALIFY`. Eso
cubre la regresión barata —alguien borra una línea— y no cubre la cara:
**que el SQL signifique lo que creemos.** `QUALIFY` + `LEFT JOIN` + `IFNULL`
interactúan de maneras que no se leen de un vistazo, y el defecto que esta
columna vino a arreglar era exactamente eso: un `WHERE` antes del
`ROW_NUMBER` que hacía que escribir 'pendiente' no revirtiera nada, y nadie
lo vio hasta probarlo.

Así que acá se arma la vista **real** —sin reescribirla— con las tres tablas
reemplazadas por datos en línea, y se la manda a BigQuery. **No lee ninguna
tabla y no escribe ninguna fila:** todo viaja en el `UNNEST`, y el costo es
cero bytes facturados.

**Y se arma DOS VECES, con el mismo predicado sobre los dos cuerpos**: el que
escribe el repo (`create_view_sql`) y el que BigQuery tiene guardado hoy para
`polaridad_consenso` (`get_table(...).view_query`). Hasta acá lo desplegado
solo se miraba por el NOMBRE de sus columnas, así que una deriva de FÓRMULA
—la vista vieja ignoraba `estado` y por lo tanto no sabía retirar una
decisión— no la veía nadie: el repo arreglado y la vista vieja pasaban los
mismos tests. Comparar los dos textos no sirve (difieren siempre en el
encabezado, en el proyecto y en los espacios); lo que se compara es el
RESULTADO de correrlos sobre las mismas filas.

**Sin credenciales se salta**, igual que `tests/api/panel/test_invariante_viva.py`.
Un salto silencioso se lee igual que un verde, así que `SEGUNLAIA_EXIGIR_VIVA=1`
lo convierte en rojo para cuando se quiera exigir.
"""
from __future__ import annotations

import os

import pytest

from segunlaia.scoring import polaridad_bq as B

pytestmark = pytest.mark.servicio_real  # lee servicios reales: fuera por defecto

EXIGIR = os.environ.get("SEGUNLAIA_EXIGIR_VIVA") == "1"

#: Tres jueces que dicen 'negativo' por unanimidad. El consenso es el fondo
#: contra el que se mide: si la retirada funciona, la vista cae acá.
CONSENSO = "negativo"

_VEREDICTOS = """SELECT * FROM UNNEST([
  STRUCT('A1' AS ancla_id, 'r1' AS run_id, 'resp' AS response_id,
         'b' AS brand_id, 1 AS pos_char, 'M' AS mencion, '1.1' AS reactivo_id,
         'chatgpt' AS platform, 'c' AS categoria, 'abstiene' AS regla_corte,
         'pol-a+p-1' AS juez_version, 'base' AS rol, 'negativo' AS polaridad,
         FALSE AS no_es_la_marca, 'openai' AS familia_juez),
  STRUCT('A1','r1','resp','b',1,'M','1.1','chatgpt','c','abstiene',
         'pol-b+p-1','base','negativo',FALSE,'google'),
  STRUCT('A1','r1','resp','b',1,'M','1.1','chatgpt','c','abstiene',
         'pol-c+p-1','base','negativo',FALSE,'anthropic')
])"""

#: Vacía: la revisión no participa de este caso, pero la vista la une igual.
_REVISION = ("SELECT * FROM UNNEST([STRUCT('' AS ancla_id, '' AS estado, "
             "TIMESTAMP '2020-01-01' AS decidido_en)]) WHERE FALSE")


#: La vista desplegada hoy (`con_dudosa=True`) cruza con `menciones` para traer
#: `dudosa_por`, `dudosa_tipo` y `ancla_hermana_id`. Una mención coherente con
#: el ancla A1 (mismas cuatro coordenadas) y SIN duda: estos casos miden la
#: retirada y el consenso, no el doble nombramiento (eso lo miden los de
#: `vista_con_duda`, más abajo). El tipado viaja en cada CAST, como en `_unnest`.
_MENCIONES_A1 = """SELECT * FROM UNNEST([STRUCT(
  'r1' AS run_id, 'resp' AS response_id, 'alias-v6+u-prueba' AS matcher_version,
  'b' AS brand_id, CAST(1 AS INT64) AS pos_char,
  CAST(NULL AS STRING) AS dudosa_por, CAST(NULL AS STRING) AS dudosa_tipo)])"""


def _decisiones(filas):
    if not filas:
        return ("SELECT * FROM UNNEST([STRUCT('' AS ancla_id, "
                "'' AS polaridad, '' AS estado, "
                "TIMESTAMP '2020-01-01' AS decidido_en)]) WHERE FALSE")
    partes = []
    for i, (pol, est, t) in enumerate(filas):
        partes.append(
            f"STRUCT('A1' AS ancla_id, '{pol}' AS polaridad, "
            f"'{est}' AS estado, TIMESTAMP '{t}' AS decidido_en)"
            if i == 0 else f"STRUCT('A1','{pol}','{est}',TIMESTAMP '{t}')")
    return "SELECT * FROM UNNEST([\n  " + ",\n  ".join(partes) + "\n])"


def _consulta(cuerpo, proyecto, dataset, filas):
    """La vista REAL, con las tablas cambiadas por CTEs. No la reescribe.

    `cuerpo` es el cuerpo de la vista —lo que va después del `) AS`— venga del
    repo o de BigQuery; los dos son el mismo SQL salvo el encabezado del DDL y
    los nombres calificados, y por eso el mismo reemplazo sirve para los dos.
    """
    for ref, cte in ((B.TABLA, "ver"), (B.TABLA_REVISION, "rev"),
                     (B.TABLA_DECISION, "dec"), ("menciones", "men")):
        cuerpo = cuerpo.replace(f"`{proyecto}.{dataset}.{ref}`", cte)
    # Sin este assert, una tabla que se escapa del reemplazo haría que la
    # consulta leyera las 16 mil anclas de verdad: cobraría bytes y el
    # resultado no tendría nada que ver con las filas del caso.
    assert f"`{proyecto}.{dataset}." not in cuerpo, (
        "quedó una tabla real sin reemplazar")
    colgado = cuerpo.replace(
        "WITH votos AS (",
        f"WITH\nver AS ({_VEREDICTOS}),\nrev AS ({_REVISION}),\n"
        f"dec AS ({_decisiones(filas)}),\nmen AS ({_MENCIONES_A1}),\n"
        f"votos AS (", 1)
    # Y sin éste, un cuerpo que ya no empiece con `WITH votos AS (` se
    # mandaría sin los CTEs: rojo de sintaxis en vez de un diagnóstico.
    assert colgado != cuerpo, (
        "no apareció `WITH votos AS (` donde colgar los CTEs: el cuerpo "
        "cambió de forma y este arnés ya no lo sabe armar")
    return ("SELECT polaridad, polaridad_juez, decidida_por, motivo_pendiente "
            f"FROM (\n{colgado}\n)")


#: Los dos objetos sobre los que corre la MISMA batería. `repo` es el SQL que
#: `create_view_sql` escribiría; `desplegada` es el que está vivo en BigQuery.
#: Un caso que pasa en `repo` y falla en `desplegada` dice exactamente una
#: cosa: falta desplegar (o alguien desplegó a mano otra cosa).
FUENTES = ("repo", "desplegada")
#: Solo para `correr`: el SQL que el repo escribiría con `con_dudosa=True`, que
#: es el que se aplicó el 2026-10-10 y el verdadero par de `desplegada`.
FUENTES_CORRER = ("repo", "repo_dudosa", "desplegada")


def _fuente_repo(con_dudosa=False):
    sql = B.create_view_sql("p", "d", jueces=None, con_dudosa=con_dudosa)
    return sql[sql.index(") AS\n") + len(") AS\n"):], "p", "d"


def _fuente_desplegada(cliente):
    """El cuerpo GUARDADO de `polaridad_consenso`, tal cual lo sirve BigQuery.

    Se mira la vista cruda y no `polaridad_consenso_vigente` a propósito: la
    vigente lleva el filtro de los jueces de producción adentro, y los tres
    jueces de prueba de este archivo no están en esa lista — la batería
    devolvería cero filas y el rojo hablaría del filtro, no del consenso.
    """
    tabla = cliente.get_table(f"mi-proyecto.segunlaia.{B.VISTA}")
    cuerpo = tabla.view_query
    assert cuerpo, (
        f"`{B.VISTA}` no trae cuerpo de vista: o no existe o dejó de ser una "
        f"vista. Eso no es un salto, es un rojo")
    return cuerpo, tabla.project, tabla.dataset_id


@pytest.fixture(scope="module")
def cliente():
    try:
        from google.cloud import bigquery
        cliente = bigquery.Client(project="mi-proyecto")
        cliente.query("SELECT 1").result()
    except Exception as e:  # sin credenciales, sin red, proyecto sin permiso
        motivo = (f"no se pudo abrir BigQuery para correr la vista: {e!r} — "
                  f"queda sin verificar TODO este archivo: ni el SQL del repo "
                  f"ni el desplegado se corrieron")
        if EXIGIR:
            pytest.fail(motivo)
        pytest.skip(motivo)
    return cliente


@pytest.fixture(scope="module", params=FUENTES_CORRER)
def correr(request, cliente):
    """Devuelve el runner de UNA fuente. Cada caso de abajo corre tres veces."""
    if request.param in ("repo", "repo_dudosa"):
        cuerpo, proyecto, dataset = _fuente_repo(request.param == "repo_dudosa")
    else:
        try:
            cuerpo, proyecto, dataset = _fuente_desplegada(cliente)
        except AssertionError:
            raise
        except Exception as e:
            motivo = (f"no se pudo leer el cuerpo desplegado de `{B.VISTA}`: "
                      f"{e!r} — queda sin verificar que la vista VIVA se "
                      f"comporte como el repo; los casos de `repo` sí corrieron")
            if EXIGIR:
                pytest.fail(motivo)
            pytest.skip(motivo)

    def _correr(filas):
        consulta = _consulta(cuerpo, proyecto, dataset, filas)
        fila = list(cliente.query(consulta).result())
        assert len(fila) == 1, (
            f"la vista ({request.param}) devolvió {len(fila)} filas")
        return dict(fila[0])
    return _correr


T10 = "2026-10-06 10:00:00"
T11 = "2026-10-06 11:00:00"
T12 = "2026-10-06 12:00:00"


def test_caso_1_una_retirada_devuelve_el_ancla_al_consenso(correr):
    """`decidida@10h` → `retirada@11h`."""
    r = correr([("positivo", "decidida", T10),
                ("positivo", "retirada", T11)])
    assert r["decidida_por"] == "consenso"
    assert r["polaridad"] == CONSENSO == r["polaridad_juez"]


def test_caso_2_despues_de_retirar_se_puede_volver_a_decidir(correr):
    """`decidida@10h` → `retirada@11h` → `decidida@12h`: gana la última."""
    r = correr([("positivo", "decidida", T10),
                ("positivo", "retirada", T11),
                ("mixto", "decidida", T12)])
    assert r["decidida_por"] == "humano"
    assert r["polaridad"] == "mixto"
    assert r["polaridad_juez"] == CONSENSO, "los jueces no se tocan"


def test_caso_4_pendiente_sigue_sin_poder_deshacer(correr):
    """La protección NO se aflojó para conseguir el deshacer. Escribir
    'pendiente' después de una decisión válida la deja publicada — que es
    exactamente el defecto que motivó `estado`, y sigue ahí a propósito:
    ahora hay una forma válida de retirar, así que ya no hace falta."""
    r = correr([("positivo", "decidida", T10),
                ("pendiente", "decidida", T11)])
    assert r["decidida_por"] == "humano"
    assert r["polaridad"] == "positivo"


def test_caso_4_bis_un_estado_mal_escrito_tampoco_le_gana(correr):
    """La mitad nueva de la misma protección: `estado` también tiene dominio,
    y una fila con uno inventado no debe pisar una decisión válida."""
    r = correr([("positivo", "decidida", T10),
                ("mixto", "anulada", T11)])
    assert r["decidida_por"] == "humano"
    assert r["polaridad"] == "positivo"


def test_sin_decisiones_manda_el_consenso(correr):
    """El fondo contra el que se leen los otros cuatro: sin este, un bug que
    hiciera caer todo al consenso pasaría los casos 1 y 2."""
    assert correr([])["decidida_por"] == "consenso"
    r = correr([("positivo", "decidida", T10)])
    assert r["decidida_por"] == "humano" and r["polaridad"] == "positivo"



# ------------------------------------------- el repo contra lo DESPLEGADO

def test_las_columnas_del_repo_son_las_de_la_vista_desplegada():
    """Los NOMBRES de las columnas desplegadas. La otra mitad de la deriva
    —que las FÓRMULAS signifiquen lo mismo— la mide la batería de arriba
    sobre la fuente `desplegada`; ninguna de las dos reemplaza a la otra, y
    de hecho miran vistas distintas: acá `polaridad_consenso_vigente`, que es
    la que leen las pantallas, y arriba `polaridad_consenso`, que es la misma
    SQL sin el filtro de jueces.

    Los tests de `test_polaridad_bq.py` comparan `VISTA_COLUMNAS` contra
    `VISTA_DESCRIPCIONES`: **el repo contra sí mismo**. La deriva contra lo
    que está desplegado no la mira nadie, y el síntoma es caro — un
    `CREATE OR REPLACE VIEW` desde un repo atrasado **borra** las columnas
    que la vista ganó y nadie se entera hasta que una pantalla queda vacía.
    Ya estuvo a punto: el repo tenía 21 columnas y la vista desplegada 25.

    Hoy coinciden las 28 (las 25 de `VISTA_COLUMNAS` + `dudosa_por`,
    `dudosa_tipo`, `ancla_hermana_id`, o sea `VISTA_COLUMNAS_DUDOSA`: la vista
    con `con_dudosa=True` que se aplicó el 2026-10-10), **y en el mismo orden**: el orden importa porque la
    lista de `VISTA_COLUMNAS` es la que escribe el DDL, así que una columna
    movida de lugar es una vista distinta.

    Un rojo acá significa una de dos cosas, y las dos piden una persona:
    alguien desplegó a mano algo que el repo no tiene, o el repo avanzó y
    falta desplegar. **No se arregla editando el test.**
    """
    try:
        from google.cloud import bigquery
        cliente = bigquery.Client(project="mi-proyecto")
        filas = list(cliente.query(
            "SELECT column_name FROM "
            "`mi-proyecto.segunlaia.INFORMATION_SCHEMA.COLUMNS` "
            "WHERE table_name = 'polaridad_consenso_vigente' "
            "ORDER BY ordinal_position").result())
    except Exception as e:
        motivo = f"no se pudo leer el schema desplegado: {e!r}"
        if EXIGIR:
            pytest.fail(motivo)
        pytest.skip(motivo)

    desplegada = tuple(f["column_name"] for f in filas)
    assert desplegada, (
        "la vista no existe en BigQuery: eso no es un salto, es un rojo")
    esperadas = B.VISTA_COLUMNAS_DUDOSA  # lo aplicado el 2026-10-10
    assert desplegada == esperadas, (
        f"el repo y la vista desplegada difieren.\n"
        f"  solo en el repo:     {sorted(set(esperadas) - set(desplegada))}\n"
        f"  solo desplegadas:    {sorted(set(desplegada) - set(esperadas))}\n"
        f"  orden repo:          {esperadas}\n"
        f"  orden desplegado:    {desplegada}")


def test_ninguna_columna_de_las_tablas_de_polaridad_quedo_sin_descripcion():
    """**El guard de verdad contra lo que pasó.** La migración de `estado`
    recreó `polaridad_decision` y se llevó puestas las siete descripciones
    **con el `CREATE` en 0**: ninguna llamada falló.

    El test unitario fija que la función las reponga; éste mira lo que
    realmente hay en BigQuery, que es lo único que ve quien hace un
    `DESCRIBE`. Son dos cosas distintas y las dos hacen falta: la función
    puede estar bien y la tabla haber quedado tocada por otra mano.

    Un rojo acá se repara con `python -m scripts.sincronizar_descripciones --ejecutar`,
    que desde este bloque conoce las cuatro tablas de polaridad y antes no.
    """
    tablas = [B.TABLA, B.TABLA_REVISION, B.TABLA_DECISION, B.TABLA_BITACORA]
    try:
        from google.cloud import bigquery
        cliente = bigquery.Client(project="mi-proyecto")
        filas = list(cliente.query(
            "SELECT table_name, field_path FROM "
            "`mi-proyecto.segunlaia.INFORMATION_SCHEMA.COLUMN_FIELD_PATHS` "
            "WHERE table_name IN UNNEST(@t) "
            "AND (description IS NULL OR TRIM(description) = '')",
            job_config=bigquery.QueryJobConfig(query_parameters=[
                bigquery.ArrayQueryParameter("t", "STRING", tablas)])).result())
        vistas = {f["table_name"] for f in list(cliente.query(
            "SELECT DISTINCT table_name FROM "
            "`mi-proyecto.segunlaia.INFORMATION_SCHEMA.COLUMN_FIELD_PATHS` "
            "WHERE table_name IN UNNEST(@t)",
            job_config=bigquery.QueryJobConfig(query_parameters=[
                bigquery.ArrayQueryParameter("t", "STRING", tablas)])).result())}
    except Exception as e:
        motivo = f"no se pudo leer el schema desplegado: {e!r}"
        if EXIGIR:
            pytest.fail(motivo)
        pytest.skip(motivo)

    # Si una tabla no está, cero columnas peladas es un falso verde.
    assert vistas == set(tablas), (
        f"faltan tablas en BigQuery: {sorted(set(tablas) - vistas)} — cero "
        f"columnas sin descripción no significa nada si la tabla no existe")
    peladas = [f"{f['table_name']}.{f['field_path']}" for f in filas]
    assert not peladas, (
        f"columnas sin descripción en BigQuery: {peladas}. La descripción es "
        f"parte del contrato —la gente lee el schema—. Reparar con "
        f"`python -m scripts.sincronizar_descripciones --ejecutar` (sin "
        f"`--ejecutar` es seco y no escribe).")


# ==========================================================================
# El SQL NUEVO de las vistas y los lectores: retirada de Atribución (#110),
# doble nombramiento (#121) y clase de duda con fila hermana (#128).
#
# **Qué se prueba y con qué costo.** Igual que arriba: la vista y los lectores
# REALES (los que escribe el repo), con cada tabla cambiada por un CTE de datos
# en línea. Nada lee una tabla ni escribe una fila: `referenced_tables` de cada
# consulta tiene que ser vacío (se afirma), y el costo facturado es cero. Eso
# también significa que estos casos **no dependen de que las columnas nuevas
# existan en BigQuery**: `dudosa_por`, `dudosa_tipo` y el estado 'retirada'
# viajan dentro del `UNNEST`. Prueban que el SQL SIGNIFICA lo que creemos; no
# prueban que el DDL esté aplicado.
#
# Eso lo dice la última clase, `TestContraLasTablasReales`: manda cada SQL
# nuevo en **dry-run** (el motor lo valida y lo planifica, no lo ejecuta ni
# cobra) contra los nombres reales. Hoy el DDL de `menciones.dudosa_por` y
# `menciones.dudosa_tipo` NO está aplicado y la vista desplegada no honra la
# 'retirada' de `polaridad_revision`, así que ahí se esperan rojos, y cada
# uno dice por qué. No se les pone `xfail`: un rojo esperado que pasa a verde
# es la señal de que el DDL ya corrió.
# ==========================================================================
import hashlib  # noqa: E402

from segunlaia.scoring import supresiones as S  # noqa: E402

PROY, DS = "p", "d"


def _lit(valor, tipo):
    """Literal tipado: cada celda lleva su CAST, así una columna entera de
    NULL (o la primera fila con NULL) no fija un tipo que choque con las
    siguientes."""
    if valor is None:
        return f"CAST(NULL AS {tipo})"
    if tipo == "STRING":
        return "'" + str(valor).replace("\\", "\\\\").replace("'", "\\'") + "'"
    if tipo == "TIMESTAMP":
        return f"TIMESTAMP '{valor}'"
    return f"CAST({valor} AS {tipo})"


def _unnest(columnas, filas):
    """`SELECT * FROM UNNEST([STRUCT(...), ...])`; vacío → `WHERE FALSE` con el
    schema completo (sin filas el tipo de cada columna sale del CAST)."""
    def estructura(fila, con_alias):
        celdas = []
        for (nombre, tipo), v in zip(columnas, fila):
            lit = _lit(v, tipo)
            celdas.append(f"{lit} AS {nombre}" if con_alias else lit)
        return "STRUCT(" + ", ".join(celdas) + ")"

    if not filas:
        vacia = estructura([None] * len(columnas), True)
        return f"SELECT * FROM UNNEST([{vacia}]) WHERE FALSE"
    partes = [estructura(f, i == 0) for i, f in enumerate(filas)]
    return "SELECT * FROM UNNEST([\n  " + ",\n  ".join(partes) + "\n])"


def _ancla(run_id, response_id, brand_id, pos_char):
    """`sha256(run_id|response_id|brand_id|pos_char)` en hex minúscula: la
    misma cuenta que hace el SQL, hecha del otro lado para compararla."""
    return hashlib.sha256(
        f"{run_id}|{response_id}|{brand_id}|{pos_char}".encode()).hexdigest()


COLS_REVISION = [("ancla_id", "STRING"), ("run_id", "STRING"),
                 ("estado", "STRING"), ("alcance", "STRING"),
                 ("decidido_en", "TIMESTAMP")]
COLS_MENCIONES = [("run_id", "STRING"), ("response_id", "STRING"),
                  ("matcher_version", "STRING"), ("brand_id", "STRING"),
                  ("pos_char", "INT64"), ("dudosa_por", "STRING"),
                  ("dudosa_tipo", "STRING")]
MV = "alias-v6+u-prueba"


def _veredictos(polaridad, no_es_la_marca):
    """Los tres jueces de `_VEREDICTOS` (ancla 'A1') con la polaridad y la
    sospecha que el caso pide: `positivo` para medir
    `cuenta_como_recomendacion`; `no_es_la_marca` en los tres para que los
    JUECES sospechen (3 de 3)."""
    nem = "TRUE" if no_es_la_marca else "FALSE"
    return f"""SELECT * FROM UNNEST([
  STRUCT('A1' AS ancla_id, 'r1' AS run_id, 'resp' AS response_id,
         'b' AS brand_id, 1 AS pos_char, 'M' AS mencion, '1.1' AS reactivo_id,
         'chatgpt' AS platform, 'c' AS categoria, 'abstiene' AS regla_corte,
         'pol-a+p-1' AS juez_version, 'base' AS rol, '{polaridad}' AS polaridad,
         {nem} AS no_es_la_marca, 'openai' AS familia_juez),
  STRUCT('A1','r1','resp','b',1,'M','1.1','chatgpt','c','abstiene',
         'pol-b+p-1','base','{polaridad}',{nem},'google'),
  STRUCT('A1','r1','resp','b',1,'M','1.1','chatgpt','c','abstiene',
         'pol-c+p-1','base','{polaridad}',{nem},'anthropic')
])"""


def _revision(filas):
    """`filas`: [(estado, decidido_en), ...] del ancla A1 en la corrida r1."""
    return _unnest(COLS_REVISION, [
        ("A1", "r1", est, "aparicion", t) for est, t in filas])


def _vista_con_ctes(cuerpo, proyecto, dataset, *, veredictos, revision, men,
                    columnas):
    """El cuerpo REAL de la vista (repo o desplegada) con sus cuatro tablas
    cambiadas por CTEs. Mismas dos guardas que `_consulta`: que no quede una
    tabla real y que el cuerpo todavía tenga dónde colgar los CTEs."""
    for ref, cte in ((B.TABLA, "ver"), (B.TABLA_REVISION, "rev"),
                     (B.TABLA_DECISION, "dec"), ("menciones", "men")):
        cuerpo = cuerpo.replace(f"`{proyecto}.{dataset}.{ref}`", cte)
    assert f"`{proyecto}.{dataset}." not in cuerpo, (
        "quedó una tabla real sin reemplazar: la consulta leería tablas")
    dec = ("SELECT * FROM UNNEST([STRUCT('' AS ancla_id, '' AS polaridad, "
           "'' AS estado, TIMESTAMP '2020-01-01' AS decidido_en)]) WHERE FALSE")
    ctes = (f"WITH\nver AS ({veredictos}),\nrev AS ({revision}),\n"
            f"dec AS ({dec}),\nmen AS ({men}),\nvotos AS (")
    colgado = cuerpo.replace("WITH votos AS (", ctes, 1)
    assert colgado != cuerpo, (
        "no apareció `WITH votos AS (` donde colgar los CTEs")
    # `rev` de la vista solo lee ancla_id/estado/decidido_en: las columnas de
    # más del CTE (run_id, alcance) no estorban.
    return f"SELECT {columnas} FROM (\n{colgado}\n)"


def _ejecutar(cliente, consulta, parametros=()):
    from google.cloud import bigquery
    cfg = bigquery.QueryJobConfig(query_parameters=list(parametros),
                                  use_query_cache=False)
    job = cliente.query(consulta, job_config=cfg)
    filas = [dict(f) for f in job.result()]
    assert not job.referenced_tables, (
        f"la consulta leyó tablas reales {job.referenced_tables}: debía "
        f"viajar todo en el UNNEST (cero bytes)")
    return filas


@pytest.fixture(scope="module", params=FUENTES)
def vista(request, cliente):
    """La vista SIN `con_dudosa` (la de hoy, con la retirada de Atribución),
    sobre las dos fuentes: lo que el repo escribiría y lo desplegado."""
    if request.param == "repo":
        cuerpo, proyecto, dataset = _fuente_repo()
    else:
        try:
            cuerpo, proyecto, dataset = _fuente_desplegada(cliente)
        except AssertionError:
            raise
        except Exception as e:
            motivo = f"no se pudo leer el cuerpo desplegado: {e!r}"
            if EXIGIR:
                pytest.fail(motivo)
            pytest.skip(motivo)

    def _correr(revision, *, polaridad="negativo", no_es_la_marca=False,
                columnas="estado_revision, mencion_eliminada, "
                         "cuenta_como_recomendacion"):
        consulta = _vista_con_ctes(
            cuerpo, proyecto, dataset,
            veredictos=_veredictos(polaridad, no_es_la_marca),
            revision=_revision(revision),
            men=_unnest(COLS_MENCIONES, []), columnas=columnas)
        filas = _ejecutar(cliente, consulta)
        assert len(filas) == 1, (
            f"la vista ({request.param}) devolvió {len(filas)} filas")
        return filas[0]
    return _correr


@pytest.fixture(scope="module")
def vista_con_duda(cliente):
    """La vista de `create_view_sql(con_dudosa=True)`: SOLO la del repo. La
    desplegada no la tiene (ni puede tenerla hasta el DDL de `menciones`)."""
    sql = B.create_view_sql(PROY, DS, jueces=None, con_dudosa=True)
    cuerpo = sql[sql.index(") AS\n") + len(") AS\n"):]

    def _correr(menciones, *, revision=(), polaridad="positivo",
                no_es_la_marca=False,
                columnas="estado_revision, cuenta_como_recomendacion, "
                         "dudosa_por, dudosa_tipo, ancla_hermana_id"):
        consulta = _vista_con_ctes(
            cuerpo, PROY, DS,
            veredictos=_veredictos(polaridad, no_es_la_marca),
            revision=_revision(list(revision)),
            men=_unnest(COLS_MENCIONES, menciones), columnas=columnas)
        filas = _ejecutar(cliente, consulta)
        assert len(filas) == 1, f"la vista devolvió {len(filas)} filas"
        return filas[0]
    return _correr


# ----------------------------------------------------- retirada (#110)
# Contra `repo` y `desplegada`. Un rojo SOLO en `desplegada` dice una cosa:
# la vista viva todavía no lleva el DDL de
# `scripts/ddl/2026-10-08_polaridad_revision_retirada.sql` (hoy no aplicado).

def test_retirada_1_confirmado_sin_retirar_elimina_la_mencion(vista):
    """El fondo: sin la retirada, 'confirmado' elimina (control)."""
    r = vista([("confirmado", T10)], no_es_la_marca=True)
    assert r["estado_revision"] == "confirmado"
    assert r["mencion_eliminada"] is True


def test_retirada_2_la_retirada_devuelve_la_aparicion_a_sospecha(vista):
    """`confirmado@10h` → `retirada@11h`, con los jueces sospechando: el ancla
    vuelve a 'sospecha' y ya no está eliminada. La vista nunca publica
    'retirada'."""
    r = vista([("confirmado", T10), ("retirada", T11)], no_es_la_marca=True)
    assert r["estado_revision"] == "sospecha"
    assert r["mencion_eliminada"] is False


def test_retirada_3_sin_sospecha_de_los_jueces_vuelve_a_nulo(vista):
    """Los jueces NO sospechaban: tras la retirada, `estado_revision` es NULL
    ('nadie decidió'), no 'retirada' ni 'confirmado'."""
    r = vista([("confirmado", T10), ("retirada", T11)], no_es_la_marca=False)
    assert r["estado_revision"] is None
    assert r["mencion_eliminada"] is False


def test_retirada_4_se_puede_volver_a_decidir_despues(vista):
    """`confirmado` → `retirada` → `rechazado`: gana la última por fecha, y
    una retirada es una fila más (no se filtra antes del ROW_NUMBER)."""
    r = vista([("confirmado", T10), ("retirada", T11), ("rechazado", T12)],
              no_es_la_marca=True)
    assert r["estado_revision"] == "rechazado"
    assert r["mencion_eliminada"] is False


def test_retirada_5_una_retirada_suelta_no_inventa_una_decision(vista):
    """Una retirada sin decisión anterior: igual que sin filas."""
    suelta = vista([("retirada", T10)], no_es_la_marca=True)
    sin = vista([], no_es_la_marca=True)
    assert suelta == sin
    assert suelta["estado_revision"] == "sospecha"


def test_retirada_6_retirar_una_positiva_la_devuelve_a_las_recomendaciones(vista):
    """`confirmado` la sacaba de `cuenta_como_recomendacion`; retirarla la
    devuelve (positiva por unanimidad de los jueces)."""
    con = vista([("confirmado", T10)], polaridad="positivo",
                no_es_la_marca=True)
    assert con["cuenta_como_recomendacion"] is False
    retirada = vista([("confirmado", T10), ("retirada", T11)],
                     polaridad="positivo", no_es_la_marca=True)
    assert retirada["cuenta_como_recomendacion"] is True


def test_retirada_7_el_lector_de_supresiones_la_respeta(cliente):
    """`supresiones.vigentes_sql` (lo que suprime del scoring): una
    'confirmado' retirada después ya no suprime, y volver a confirmar sí."""
    from google.cloud import bigquery

    def suprimidas(filas):
        rev = _unnest(COLS_REVISION, [
            ("A1", "r1", est, alc, t) for est, alc, t in filas])
        sql = S.vigentes_sql(PROY, DS).replace(
            f"`{PROY}.{DS}.polaridad_revision`", "rev")
        assert "`p.d." not in sql
        consulta = f"WITH rev AS ({rev})\n{sql}"
        return [f["ancla_id"] for f in _ejecutar(
            cliente, consulta,
            [bigquery.ScalarQueryParameter("run_id", "STRING", "r1")])]

    assert suprimidas([("confirmado", "aparicion", T10)]) == ["A1"]
    assert suprimidas([("confirmado", "aparicion", T10),
                       ("retirada", "aparicion", T11)]) == []
    assert suprimidas([("confirmado", "aparicion", T10),
                       ("retirada", "aparicion", T11),
                       ("confirmado", "aparicion", T12)]) == ["A1"]
    # Control del filtro de alcance: una confirmación de alcance `alias` ya la
    # aplicó el matcher corregido; volver a restarla la descontaría dos veces.
    assert suprimidas([("confirmado", "alias", T10)]) == []


# ------------------------------------- doble nombramiento (#121)
# El lector de las fórmulas sin regla de atribución:
# `supresiones.menciones_sin_regla_de_atribucion_sql`. Una mención con duda NO
# cuenta para su marca mientras nadie decida; cuenta si la persona dijo
# 'rechazado' (= sí es la marca); una retirada la devuelve a «nadie decidió».
# El lector con regla de atribución está en `test_atribucion_viva.py`.

def _cuentan(cliente, menciones, revision):
    from google.cloud import bigquery
    sub = S.menciones_sin_regla_de_atribucion_sql(PROY, DS)
    sub = (sub.replace(f"`{PROY}.{DS}.menciones`", "men")
              .replace(f"`{PROY}.{DS}.polaridad_revision`", "rev"))
    assert "`p.d." not in sub
    consulta = (f"WITH men AS ({_unnest(COLS_MENCIONES, menciones)}),\n"
                f"rev AS ({revision})\n"
                f"SELECT brand_id, pos_char FROM {sub} ORDER BY pos_char")
    filas = _ejecutar(cliente, consulta, [
        bigquery.ScalarQueryParameter("run_id", "STRING", "r1"),
        bigquery.ScalarQueryParameter("matcher_version", "STRING", MV)])
    return [(f["brand_id"], f["pos_char"]) for f in filas]


#: Dos menciones de `b` en la misma respuesta: la 1 sin duda, la 5 dudosa
#: (la marca larga `bb` la contiene). Una tercera de OTRA matcher_version no
#: debe aparecer jamás.
_M = [("r1", "resp", MV, "b", 1, None, None),
      ("r1", "resp", MV, "b", 5, "bb", "nombre_largo"),
      ("r1", "resp", "alias-v4+u-vieja", "b", 9, None, None)]


def _rev_de_la_5(filas):
    a = _ancla("r1", "resp", "b", 5)
    return _unnest(COLS_REVISION, [(a, "r1", est, "aparicion", t)
                                   for est, t in filas])


def test_doble_1_sin_decision_la_dudosa_no_cuenta(cliente):
    assert _cuentan(cliente, _M, _rev_de_la_5([])) == [("b", 1)]


def test_doble_2_sospecha_o_confirmado_no_la_hacen_contar(cliente):
    assert _cuentan(cliente, _M, _rev_de_la_5([("sospecha", T10)])) == [("b", 1)]
    assert _cuentan(cliente, _M, _rev_de_la_5([("confirmado", T10)])) == [("b", 1)]


def test_doble_3_rechazado_si_es_la_marca_la_hace_contar(cliente):
    assert _cuentan(cliente, _M, _rev_de_la_5([("rechazado", T10)])) == [
        ("b", 1), ("b", 5)]


def test_doble_4_la_retirada_la_devuelve_a_no_contar(cliente):
    assert _cuentan(cliente, _M, _rev_de_la_5(
        [("rechazado", T10), ("retirada", T11)])) == [("b", 1)]
    assert _cuentan(cliente, _M, _rev_de_la_5(
        [("rechazado", T10), ("retirada", T11), ("rechazado", T12)])) == [
        ("b", 1), ("b", 5)]


def test_doble_5_la_decision_de_otra_aparicion_no_arrastra(cliente):
    """El ancla lleva `pos_char`: un 'rechazado' de la aparición 1 no hace
    contar a la 5."""
    a1 = _ancla("r1", "resp", "b", 1)
    rev = _unnest(COLS_REVISION, [(a1, "r1", "rechazado", "aparicion", T10)])
    assert _cuentan(cliente, _M, rev) == [("b", 1)]


def test_doble_6_la_vista_la_trae_como_sospecha_y_no_recomienda(vista_con_duda):
    """`con_dudosa=True`: una aparición con duda entra como 'sospecha' aunque
    los jueces NO sospechen, y no cuenta como recomendación (positiva por
    unanimidad) mientras nadie decida."""
    m = [("r1", "resp", MV, "b", 1, "bb", "nombre_largo")]
    r = vista_con_duda(m)
    assert r["estado_revision"] == "sospecha"
    assert r["cuenta_como_recomendacion"] is False
    assert (r["dudosa_por"], r["dudosa_tipo"]) == ("bb", "nombre_largo")


def test_doble_7_la_vista_con_rechazado_la_hace_recomendar(vista_con_duda):
    m = [("r1", "resp", MV, "b", 1, "bb", "nombre_largo")]
    r = vista_con_duda(m, revision=[("rechazado", T10)])
    assert r["estado_revision"] == "rechazado"
    assert r["cuenta_como_recomendacion"] is True
    # y 'confirmado' (no es la marca) no la hace recomendar
    r = vista_con_duda(m, revision=[("confirmado", T10)])
    assert r["cuenta_como_recomendacion"] is False
    # la retirada la devuelve a 'sospecha' por la duda del matcher
    r = vista_con_duda(m, revision=[("rechazado", T10), ("retirada", T11)])
    assert r["estado_revision"] == "sospecha"
    assert r["cuenta_como_recomendacion"] is False


def test_doble_8_sin_duda_la_vista_con_duda_no_cambia_nada(vista_con_duda):
    """Control: sin filas dudosas, la vista de `con_dudosa=True` da lo mismo
    que la de hoy para una aparición positiva sin sospecha."""
    r = vista_con_duda([])
    assert r["estado_revision"] is None
    assert r["cuenta_como_recomendacion"] is True
    assert r["dudosa_por"] is None and r["dudosa_tipo"] is None


# ------------------------------- clase de duda y fila hermana (#128)

def _par(tipo="alias_compartido", extra=()):
    """Las dos filas de un alias compartido: `b` (la del ancla A1) y `c`, la
    otra marca, en el mismo tramo y recíprocas."""
    return [("r1", "resp", MV, "b", 1, "c", tipo),
            ("r1", "resp", MV, "c", 1, "b", tipo), *extra]


def test_hermana_1_con_exactamente_dos_marcas_apunta_a_la_otra(vista_con_duda):
    r = vista_con_duda(_par())
    assert r["dudosa_tipo"] == "alias_compartido"
    assert r["dudosa_por"] == "c"
    assert r["ancla_hermana_id"] == _ancla("r1", "resp", "c", 1)


def test_hermana_2_con_tres_marcas_no_hay_hermana(vista_con_duda):
    """Un tercero en el tramo: la elección en un paso no es inequívoca, la
    hermana es NULL (la pantalla no ofrece elegir entre dos)."""
    tres = _par(extra=[("r1", "resp", MV, "d", 1, "b", "alias_compartido")])
    r = vista_con_duda(tres)
    assert r["dudosa_tipo"] == "alias_compartido"
    assert r["ancla_hermana_id"] is None


def test_hermana_3_sin_reciprocidad_no_hay_hermana(vista_con_duda):
    """`c` apunta a otra marca, no a `b`: no son hermanas."""
    m = [("r1", "resp", MV, "b", 1, "c", "alias_compartido"),
         ("r1", "resp", MV, "c", 1, "z", "alias_compartido")]
    assert vista_con_duda(m)["ancla_hermana_id"] is None


def test_hermana_4_otra_matcher_version_no_cuenta_como_hermana(vista_con_duda):
    """La hermana es de la MISMA `matcher_version`: la fila de `c` de otra
    versión no la fabrica."""
    m = [("r1", "resp", MV, "b", 1, "c", "alias_compartido"),
         ("r1", "resp", "alias-v6+u-otra", "c", 1, "b", "alias_compartido")]
    assert vista_con_duda(m)["ancla_hermana_id"] is None


def test_hermana_5_nombre_largo_nunca_tiene_hermana(vista_con_duda):
    r = vista_con_duda(_par(tipo="nombre_largo"))
    assert r["dudosa_tipo"] == "nombre_largo"
    assert r["ancla_hermana_id"] is None


def test_hermana_6_fila_anterior_a_la_columna_es_tipo_desconocido(vista_con_duda):
    """`dudosa_por` sin `dudosa_tipo` (escrita antes de la columna): el tipo
    sale NULL, no se infiere, y no hay hermana."""
    r = vista_con_duda([("r1", "resp", MV, "b", 1, "c", None)])
    assert r["dudosa_por"] == "c"
    assert r["dudosa_tipo"] is None
    assert r["ancla_hermana_id"] is None
    assert r["estado_revision"] == "sospecha"


def test_hermana_7_la_hermana_no_hace_falta_que_este_en_la_vista(vista_con_duda):
    """La vista solo trae el ancla A1 (la de `b`); la hermana se nombra por
    su id aunque su fila no esté en la vista."""
    r = vista_con_duda(_par(), columnas="ancla_id, ancla_hermana_id")
    assert r["ancla_id"] == "A1"
    assert r["ancla_hermana_id"] == _ancla("r1", "resp", "c", 1)


# ------------------------------- contra las TABLAS reales (dry-run)

class TestContraLasTablasReales:
    """Cada SQL nuevo mandado en **dry-run** contra los nombres reales: el
    motor lo analiza y lo planifica y NO lo ejecuta ni lo cobra (los
    `total_bytes_processed` que devuelve son una estimación, no un cobro).

    Estado al 2026-10-10: el DDL de `menciones.dudosa_por`/`dudosa_tipo` y la
    vista nueva YA están aplicados, así que los dos «rojo_esperado» pasan (son
    la señal de que el DDL corrió; los nombres quedan por historia).

    * los dos «control» deben pasar hoy y después: son el SQL de siempre
      sobre columnas que ya existen, y sirven para distinguir «el dry-run
      funciona» de «falta una columna».
    """

    @staticmethod
    def _dry(cliente, sql, parametros=()):
        from google.cloud import bigquery
        cfg = bigquery.QueryJobConfig(dry_run=True, use_query_cache=False,
                                      query_parameters=list(parametros))
        job = cliente.query(sql, job_config=cfg)
        assert job.total_bytes_processed is not None
        return job

    @staticmethod
    def _cuerpo(sql):
        return sql[sql.index(") AS\n") + len(") AS\n"):]

    def test_control_la_vista_de_hoy_compila_contra_las_tablas_reales(
            self, cliente):
        sql = B.create_view_sql("mi-proyecto", "segunlaia", jueces=None)
        self._dry(cliente, self._cuerpo(sql))

    def test_control_el_lector_de_supresiones_compila(self, cliente):
        from google.cloud import bigquery
        self._dry(cliente, S.vigentes_sql("mi-proyecto", "segunlaia"),
                  [bigquery.ScalarQueryParameter("run_id", "STRING", "r1")])

    def test_rojo_esperado_la_vista_con_duda_necesita_las_columnas_de_menciones(
            self, cliente):
        """ROJO ESPERADO hasta aplicar los dos DDL de `menciones`: la vista
        `con_dudosa=True` lee `menciones.dudosa_por` y `dudosa_tipo`."""
        sql = B.create_view_sql("mi-proyecto", "segunlaia", jueces=None,
                                con_dudosa=True)
        self._dry(cliente, self._cuerpo(sql))

    def test_rojo_esperado_el_lector_de_dudosas_necesita_dudosa_por(
            self, cliente):
        """ROJO ESPERADO hasta aplicar `2026-10-08_menciones_dudosa_por.sql`:
        `menciones_sin_regla_de_atribucion_sql` filtra por `m.dudosa_por`
        (lo usan `visibilidad_alpha` y `sensibilidad_pesos` con `vis-f2` y un
        matcher con supresión de solapes)."""
        from google.cloud import bigquery
        sub = S.menciones_sin_regla_de_atribucion_sql("mi-proyecto",
                                                       "segunlaia")
        self._dry(cliente, f"SELECT brand_id FROM {sub}", [
            bigquery.ScalarQueryParameter("run_id", "STRING", "r1"),
            bigquery.ScalarQueryParameter("matcher_version", "STRING", MV)])


# ------------------------- la duda de UNA generación (vista fijada)

def test_generacion_la_vista_fijada_toma_la_duda_solo_de_su_generacion(
        cliente):
    """Dos generaciones con fila en el mismo ancla: la vieja la marca dudosa,
    la fijada no. Sin fijar, la duda vieja se cuela (ANY_VALUE) y el ancla
    entra como 'sospecha' sin recomendar; fijada, no hay duda."""
    v7 = "alias-v7+u-prueba"
    men = [("r1", "resp", MV, "b", 1, "bb", "nombre_largo"),
           ("r1", "resp", v7, "b", 1, None, None)]

    def correr(matcher_version):
        sql = B.create_view_sql(PROY, DS, jueces=None, con_dudosa=True,
                                matcher_version=matcher_version)
        cuerpo = sql[sql.index(") AS\n") + len(") AS\n"):]
        consulta = _vista_con_ctes(
            cuerpo, PROY, DS, veredictos=_veredictos("positivo", False),
            revision=_revision([]), men=_unnest(COLS_MENCIONES, men),
            columnas="estado_revision, cuenta_como_recomendacion, dudosa_por")
        filas = _ejecutar(cliente, consulta)
        assert len(filas) == 1
        return filas[0]

    sin = correr(None)
    assert (sin["dudosa_por"], sin["estado_revision"],
            sin["cuenta_como_recomendacion"]) == ("bb", "sospecha", False)
    fija = correr(v7)
    assert (fija["dudosa_por"], fija["estado_revision"],
            fija["cuenta_como_recomendacion"]) == (None, None, True)
    vieja = correr(MV)
    assert vieja["dudosa_por"] == "bb"
