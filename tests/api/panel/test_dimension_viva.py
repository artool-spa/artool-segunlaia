"""La migración, medida contra el DATO VIVO y no contra una fixture.

**Por qué este archivo existe, y por qué no alcanza con los otros.** Una
fixture dice lo que yo escribí en ella. Tres cosas de esta migración no se
pueden comprobar así, y las tres son exactamente las que fallan en silencio:

1. **Que los líderes nuevos aparezcan.** El cambio de fórmula mueve el
   conjunto de cabeza en 17 de las 55 categorías. Si el podio NO cambiara en
   esas, el panel estaría leyendo la tabla vieja — y una fixture que yo
   escriba con los líderes nuevos pasaría igual leyendo cualquier cosa.
2. **Que D2 Confiabilidad no se cuele en Visibilidad.** La vista pública la
   CONTIENE, con `zona = 'publica'`, y el panel la sirve en su propio store:
   en el de Visibilidad no puede aparecer. Comprobarlo contra una fixture sin
   filas de D2 sería comprobar una intención; se comprueba contra la vista,
   que es donde D2 de verdad está.
3. **Que el join no multiplique filas y que la selección tenga datos.** Un
   join que multiplica pasa todos los demás criterios: los podios cambian
   igual, los líderes nuevos aparecen igual, el rótulo dice siete igual, y lo
   único que se ve es una marca repetida que parece un empate.

**Los dos tests vivos de cardinalidad, y por el mismo motivo que el de la
invariante de menciones:**

* **Una fila por (marca, categoría)** — detecta que la selección de fórmula
  quedó mal configurada. Un test de cardinalidad contra fixtures no sirve: el
  día que scoring escriba `vis-f3` en producción seguiría verde, porque la
  fixture no la tiene, y el duplicado saldría directo a la pantalla.
* **Al menos una fila por categoría** — detecta el desfase pin/dato. El
  panel pide una `formula_version` fijada (`store.FORMULA_VERSION`) y la
  tabla la puebla scoring por su cuenta.

**Ninguna cifra viva está congelada acá.** No se afirma que sean 17
categorías ni 427 marcas: la tabla se reescribe en su lugar. Se afirman
PROPIEDADES, y las dos cifras que se comparan se miden las dos en esta
corrida.

**Distinguir «no pasó nada» de «no pude mirar».** Sin acceso a BigQuery el
test no comprueba nada, y un `skip` silencioso se lee igual que un verde.
Por eso el salto dice por qué, y `PANEL_DIMENSION_VIVA=exigir` lo convierte
en un fallo — que es como debería correr en un pipeline.
"""
from __future__ import annotations

import os

import pytest

from segunlaia.api.panel import store as st
from segunlaia.api.panel import vistas

pytestmark = pytest.mark.servicio_real  # lee servicios reales: fuera por defecto

EXIGIR = os.environ.get("PANEL_DIMENSION_VIVA") == "exigir"

#: La tabla de la que el panel VIENE. No se consulta para servir nada: se
#: consulta para poder afirmar que el podio cambió, que es lo único que
#: distingue «migré» de «dije que migré».
TABLA_VIEJA = "mi-proyecto.segunlaia.visibilidad_marca"
MATCHER_VIEJO = "alias-v2"


def _saltar(motivo: str):
    if EXIGIR:
        pytest.fail(motivo)
    pytest.skip(motivo)


@pytest.fixture(scope="module")
def panel() -> st.BigQueryPanelStore:
    try:
        from google.cloud import bigquery

        s = st.BigQueryPanelStore(bigquery.Client(project="mi-proyecto"))
        s.validar_escenario()
        return s
    except Exception as e:  # credenciales ausentes, sin red, sin permiso
        _saltar(f"no se pudo abrir BigQuery para medir la migración: {e!r}")


@pytest.fixture(scope="module")
def medicion(panel) -> dict:
    try:
        return panel.validar_escenario()
    except Exception as e:
        _saltar(f"no se pudo validar la selección contra la tabla: {e!r}")


@pytest.fixture(scope="module")
def filas(panel) -> list[dict]:
    try:
        return panel.ranking()
    except Exception as e:
        _saltar(f"no se pudo leer el ranking de la tabla: {e!r}")


def _cabezas_del_panel(filas: list[dict]) -> dict[str, frozenset]:
    """El conjunto de cabeza de cada categoría **tal como el panel lo pinta**.

    Pasa por `vistas.grilla`, que es el mismo camino que `/api/grilla`: lo
    que se mide es la pantalla y no una consulta paralela que podría estar
    de acuerdo con la tabla y en desacuerdo con el panel.
    """
    cabezas = {}
    for tarjeta in vistas.grilla(filas):
        arriba = tarjeta["podio"]["arriba"]
        if arriba is None:
            continue
        if arriba["tipo"] == "marcas":
            cabezas[tarjeta["category_id"]] = frozenset(arriba["brand_ids"])
        else:
            # La banda de cabeza no cabe en el podio: el casillero no lleva
            # logo. Quiénes son sigue siendo una respuesta del dato, y se
            # saca de la primera banda de la lista.
            primera = min(
                f["posicion_categoria"]
                for f in filas if f["category_id"] == tarjeta["category_id"]
            )
            cabezas[tarjeta["category_id"]] = frozenset(
                f["brand_id"] for f in filas
                if f["category_id"] == tarjeta["category_id"]
                and f["posicion_categoria"] == primera
            )
    return cabezas


def _cabezas_de_la_tabla_nueva(panel) -> dict[str, frozenset]:
    """El conjunto de cabeza SEGÚN LA TABLA, con el predicado del panel.

    Es la consulta que el podio no hace: el podio llega al conjunto de
    cabeza agrupando por `posicion_categoria` del lado del panel. Comparar
    las dos es lo que hace que este test se rompa con el podio mal armado y
    no solo con la tabla equivocada.
    """
    from google.cloud import bigquery

    sql = f"""
    SELECT category_id, ARRAY_AGG(brand_id ORDER BY brand_id) AS cabeza
    FROM `{st.TABLA_DIMENSION}`
    WHERE {st._C11} AND posicion_categoria = 1
    GROUP BY category_id
    """
    cfg = bigquery.QueryJobConfig(query_parameters=[
        bigquery.ScalarQueryParameter(k, "STRING", v)
        for k, v in panel.huella.items()])
    return {r["category_id"]: frozenset(r["cabeza"])
            for r in panel._c.query(sql, job_config=cfg)}


def _cabezas_de_la_tabla_vieja(panel) -> dict[str, frozenset]:
    from google.cloud import bigquery

    sql = f"""
    SELECT category_id, ARRAY_AGG(brand_id ORDER BY brand_id) AS cabeza
    FROM `{TABLA_VIEJA}`
    WHERE run_id = @run_id AND matcher_version = @matcher_version
      AND escenario_pesos = @escenario_pesos AND posicion_categoria = 1
    GROUP BY category_id
    """
    cfg = bigquery.QueryJobConfig(query_parameters=[
        bigquery.ScalarQueryParameter("run_id", "STRING", panel.run_id),
        bigquery.ScalarQueryParameter("matcher_version", "STRING", MATCHER_VIEJO),
        bigquery.ScalarQueryParameter(
            "escenario_pesos", "STRING", panel.escenario_pesos),
    ])
    return {r["category_id"]: frozenset(r["cabeza"])
            for r in panel._c.query(sql, job_config=cfg)}


# ── 1 · Los líderes nuevos aparecen ───────────────────────────────────────


def test_el_podio_muestra_LOS_LIDERES_DE_LA_TABLA_NUEVA(panel, filas) -> None:
    """**El criterio que falla ruidoso si la migración no ocurrió.**

    El cambio de fórmula mueve el conjunto de cabeza en 17 de las 55
    categorías —medido, no afirmado acá: las dos cifras se miden en esta
    corrida—. En cada categoría donde las dos tablas discrepan, el podio
    tiene que mostrar la cabeza de la NUEVA.

    No se congela el 17: la tabla se reescribe en su lugar. Lo que se exige
    es que haya discrepancias —si no las hubiera, este test no probaría
    nada— y que el panel caiga del lado nuevo en todas.
    """
    try:
        viejas = _cabezas_de_la_tabla_vieja(panel)
        de_la_tabla = _cabezas_de_la_tabla_nueva(panel)
    except Exception as e:
        _saltar(f"no se pudo leer las tablas para comparar: {e!r}")
    en_pantalla = _cabezas_del_panel(filas)

    # 1 · La pantalla dice EXACTAMENTE lo que la tabla nueva dice. Es la
    #     mitad que se rompe con cualquier cosa: la tabla equivocada, el
    #     predicado incompleto, el podio mal armado.
    assert en_pantalla == de_la_tabla, (
        "El conjunto de cabeza que pinta el podio no es el de la tabla "
        "nueva. Difieren en: "
        + str(sorted(c for c in set(en_pantalla) | set(de_la_tabla)
                     if en_pantalla.get(c) != de_la_tabla.get(c))[:10]))

    # 2 · Y la tabla nueva dice algo DISTINTO de la vieja, o este test no
    #     distinguiría una migración de un cambio de nombre de variable.
    comunes = set(viejas) & set(de_la_tabla)
    assert comunes, (
        "Ninguna categoría está en las dos tablas: no hay comparación "
        "posible y este test no probaría nada.")
    movidas = {c for c in comunes if viejas[c] != de_la_tabla[c]}
    assert movidas, (
        "El conjunto de cabeza es IDÉNTICO al de `visibilidad_marca` en las "
        f"{len(comunes)} categorías comparables. O el panel sigue leyendo la "
        "tabla vieja, o la fórmula dejó de mover el podio — y lo segundo hay "
        "que verificarlo a mano antes de creerlo.")


def test_la_diferencia_la_pone_LA_FORMULA_y_no_el_matcher(panel) -> None:
    """La procedencia del test de arriba.

    El matcher también cambió —`alias-v2` → `alias-v4+u-…`— y podría
    explicar el movimiento del podio por sí solo. Medido contra la tabla
    vieja con los dos matchers, **no mueve ni un líder**. Si esto dejara de
    ser cierto, el test de arriba seguiría verde pero ya no estaría midiendo
    lo que dice medir.
    """
    from google.cloud import bigquery

    sql = f"""
    WITH v AS (
      SELECT category_id, ARRAY_AGG(brand_id ORDER BY brand_id) AS cab
      FROM `{TABLA_VIEJA}`
      WHERE run_id = @run_id AND matcher_version = @viejo
        AND escenario_pesos = @escenario_pesos AND posicion_categoria = 1
      GROUP BY category_id
    ), n AS (
      SELECT category_id, ARRAY_AGG(brand_id ORDER BY brand_id) AS cab
      FROM `{TABLA_VIEJA}`
      WHERE run_id = @run_id AND matcher_version = @nuevo
        AND escenario_pesos = @escenario_pesos AND posicion_categoria = 1
      GROUP BY category_id
    )
    SELECT COUNT(*) AS comparables,
           COUNTIF(TO_JSON_STRING(v.cab) != TO_JSON_STRING(n.cab)) AS movidas
    FROM v JOIN n USING (category_id)
    """
    # `alias-v4` a secas es el matcher corregido tal como quedó en la tabla
    # vieja; el rótulo compuesto `alias-v4+u-…` solo existe en la nueva.
    cfg = bigquery.QueryJobConfig(query_parameters=[
        bigquery.ScalarQueryParameter("run_id", "STRING", panel.run_id),
        bigquery.ScalarQueryParameter("viejo", "STRING", MATCHER_VIEJO),
        bigquery.ScalarQueryParameter("nuevo", "STRING", "alias-v4"),
        bigquery.ScalarQueryParameter(
            "escenario_pesos", "STRING", panel.escenario_pesos),
    ])
    try:
        fila = next(iter(panel._c.query(sql, job_config=cfg)))
    except Exception as e:
        _saltar(f"no se pudo medir el efecto del matcher: {e!r}")
    if not fila["comparables"]:
        _saltar("la tabla vieja ya no tiene los dos matchers que comparar")
    assert fila["movidas"] == 0, (
        f"El matcher solo ya mueve el conjunto de cabeza en "
        f"{fila['movidas']} de {fila['comparables']} categorías. El test de "
        "los líderes nuevos deja de poder atribuirle el movimiento a la "
        "fórmula: hay que volver a medir el delta antes de leerlo.")


# ── 5 · D2 Confiabilidad no aparece en ninguna pantalla ───────────────────


def test_LA_VISTA_PUBLICA_CONTIENE_D2(panel) -> None:
    """**Este test va primero porque el de abajo no vale sin él.**

    Si la vista no tuviera filas de `confiabilidad`, el test siguiente
    pasaría por vacuidad: estaría comprobando que no hay lo que no hay. La
    vista pública recorta por ZONA y las dos dimensiones calculadas son de
    zona pública, así que D2 está ahí — y lo que la deja afuera del panel es
    `dimension = @dimension`, no la vista.
    """
    from google.cloud import bigquery

    sql = f"""
    SELECT dimension, COUNT(*) AS filas
    FROM `{st.TABLA_DIMENSION}` WHERE run_id = @run_id GROUP BY dimension
    """
    cfg = bigquery.QueryJobConfig(query_parameters=[
        bigquery.ScalarQueryParameter("run_id", "STRING", panel.run_id)])
    try:
        por_dim = {r["dimension"]: r["filas"] for r in panel._c.query(sql, job_config=cfg)}
    except Exception as e:
        _saltar(f"no se pudo inventariar la vista pública: {e!r}")
    assert por_dim.get("confiabilidad", 0) > 0, (
        "La vista pública no trae filas de `confiabilidad`. El test de abajo "
        "pasaría por vacuidad: comprobaría que no se cuela lo que no está. "
        "Si D2 de verdad salió de la vista, este archivo tiene que cambiar a "
        "propósito y no quedarse pasando solo.")


def test_NINGUNA_FILA_SERVIDA_ES_DE_D2(panel, filas, medicion) -> None:
    """D2 Confiabilidad **no entra en el store de Visibilidad**: tiene el suyo.

    Se comprueba contra lo que el panel de verdad sirve —el mismo
    `ranking()` que alimenta la grilla— y no contra la intención de la
    consulta. Y se comprueba en las dos puntas: en las filas y en el conteo
    por dimensión de la validación.
    """
    assert filas, "El ranking vino vacío: no hay nada que comprobar."
    dimensiones = {f["dimension"] for f in filas}
    assert dimensiones == {st.DIMENSION}, (
        f"El panel está sirviendo {sorted(dimensiones)}. La vista pública "
        "contiene también `confiabilidad`: pública es la ZONA, no el permiso "
        "de mostrarla.")
    assert medicion["dimensiones_servidas"] == 1
    assert medicion["dimension_rara"] == 0
    assert medicion["fuera_de_la_zona_publica"] == 0


def test_el_rotulo_de_LA_PANTALLA_nombra_la_dimension_que_se_sirve(filas) -> None:
    """La otra punta: lo que el rótulo DICE que se está mostrando."""
    r = vistas.rotulo(filas)
    assert r["coherente"] is True
    assert r["dimension"] == st.DIMENSION


# ── Los dos tests vivos de cardinalidad ───────────────────────────────────


def test_UNA_FILA_POR_MARCA_Y_CATEGORIA(medicion) -> None:
    """**El test vivo de la selección de fórmula.**

    `dimension_marca` tiene una fila por (marca, categoría) y no por marca:
    desde D42 una marca puede competir en dos categorías. Si el predicado no
    fijara `formula_version` y `confianza_umbral`, el día que convivan dos
    fórmulas la selección trae dos filas por marca — y el podio dibuja una
    marca repetida, o una de dos cálculos elegida por el planificador.

    Hoy pasa con el predicado corto también, porque hay una sola fórmula por
    (dimensión, escenario). **Ese es el punto**: el defecto es latente, y
    ninguna fixture lo vería. Este test se pone rojo el día que deje de
    serlo, contra el dato de producción y no contra el que yo escriba.
    """
    assert medicion["filas"] > 0, "La selección no trajo ni una fila."
    assert medicion["filas"] == medicion["marcas_por_categoria"], (
        f"{medicion['filas']} filas para {medicion['marcas_por_categoria']} "
        "pares (marca, categoría): la selección trae más de un cálculo por "
        "marca. Revisar `formula_version` y `confianza_umbral` en el "
        "predicado — y el join a `detalle_presencia`.")
    assert medicion["formulas_servidas"] == 1, (
        f"La selección trae {medicion['formulas_servidas']} fórmulas.")
    assert medicion["confianzas_servidas"] == 1, (
        f"La selección trae {medicion['confianzas_servidas']} niveles de "
        "confianza: el umbral de empate de las filas no es el mismo.")


def test_AL_MENOS_UNA_FILA_POR_CATEGORIA(panel, filas, medicion) -> None:
    """**El test vivo del desfase código/dato.**

    El panel pide una `formula_version` fijada (`store.FORMULA_VERSION`); la
    tabla la puebla scoring por su cuenta. Si alguien mueve el pin antes de
    que existan sus filas —o scoring retira las que el pin nombra— el
    predicado selecciona una huella que no está en la tabla.

    El síntoma sería una grilla vacía, o una a la que le faltan categorías
    sin que nada avise. No se congela cuántas son: se exige que las
    categorías que la tabla tiene para esta corrida estén TODAS en lo que el
    panel sirve.
    """
    from google.cloud import bigquery

    sql = f"""
    SELECT DISTINCT category_id FROM `{st.TABLA_DIMENSION}`
    WHERE run_id = @run_id AND dimension = @dimension
      AND confianza_umbral = @confianza_umbral
    """
    # Con la misma `confianza_umbral` que el panel: las filas del pin sin margen
    # (otra confianza) traen una categoría más que no son de este pin.
    cfg = bigquery.QueryJobConfig(query_parameters=[
        bigquery.ScalarQueryParameter("run_id", "STRING", panel.run_id),
        bigquery.ScalarQueryParameter("dimension", "STRING", panel.dimension),
        bigquery.ScalarQueryParameter(
            "confianza_umbral", "STRING", panel.confianza_umbral)])
    try:
        en_la_tabla = {r["category_id"] for r in panel._c.query(sql, job_config=cfg)}
    except Exception as e:
        _saltar(f"no se pudo inventariar las categorías de la tabla: {e!r}")
    servidas = {f["category_id"] for f in filas}
    assert en_la_tabla, "La tabla no tiene categorías para esta corrida."
    faltan = en_la_tabla - servidas
    assert not faltan, (
        f"{len(faltan)} categorías de la tabla no llegan al panel: "
        f"{sorted(faltan)[:10]}. La huella que el panel pide "
        f"({panel.formula_version}) no cubre esas filas.")
    # `validar_escenario` mide la selección entera.
    assert medicion["categorias"] == len(en_la_tabla)


def test_EL_JOIN_A_DETALLE_NO_MULTIPLICA_NI_PIERDE_FILAS(medicion) -> None:
    """**Filas antes = filas después.**

    `presencia` y `prominencia` se fueron a `detalle_presencia` y se traen
    por `dimension_id`. Un join que multiplica filas pasa todos los demás
    criterios de aceptación: los podios cambian igual, los líderes nuevos
    aparecen igual, el rótulo dice siete igual. Lo único que se ve en
    pantalla es una marca repetida, que parece un empate.

    Las dos cifras se miden en la MISMA consulta, para que no puedan
    referirse a dos momentos distintos de una tabla que se reescribe en su
    lugar.
    """
    assert medicion["filas_comparables"] > 0
    assert medicion["filas"] == medicion["filas_comparables"], (
        f"La tabla comparable tiene {medicion['filas_comparables']} filas y "
        f"después del join quedan {medicion['filas']}. "
        + ("El join MULTIPLICA: `detalle_presencia` tiene más de una fila por "
           "`dimension_id`."
           if medicion["filas"] > medicion["filas_comparables"] else
           "El join PIERDE filas: hay marcas sin su detalle de presencia, y "
           "la ficha las dibujaría con presencia y prominencia en blanco."))
    assert medicion["cardinalidad_intacta"] is True


def test_la_anatomia_de_presencia_LLEGA_Y_ES_COHERENTE(panel, medicion) -> None:
    """Que el join traiga filas no alcanza: tiene que traer los VALORES.

    `prominencia` es NULL exactamente cuando `presencia_efectiva` es 0 —«qué
    tan arriba sale cuando sale» no tiene respuesta si no salió—, y esa
    coherencia la mide la validación sobre la tabla unida. Un join que
    devolviera todo nulo conservaría la cardinalidad y rompería esto.
    """
    assert medicion["prominencia_incoherente"] == 0, (
        f"{medicion['prominencia_incoherente']} filas tienen `prominencia` y "
        "`presencia_efectiva` en desacuerdo.")
    primera = next(iter(panel.ranking()))
    sup = panel.superficies(primera["brand_id"], primera["category_id"])
    assert sup, "La apertura por superficie vino vacía."
    assert all("presencia" in s and "prominencia" in s for s in sup)
    assert any(s["presencia"] is not None for s in sup), (
        "Ninguna superficie trajo presencia: la subconsulta a "
        "`detalle_presencia.superficies` no está cruzando por plataforma.")


def test_el_corpus_que_LA_TABLA_DECLARA_cuadra_con_la_formula(panel, filas) -> None:
    """La frase del corpus, contra el dato vivo.

    `respuestas` lo escribe scoring en cada fila. La ficha lo descompone en
    superficies × reactivos × repeticiones, y los reactivos salen de la
    fórmula. Si scoring cambiara el corpus sin cambiar la fórmula —o al
    revés— la multiplicación dejaría de dar, y la pantalla lo diría.
    """
    marca = filas[0]
    sup = [vistas.superficie(s) for s in panel.superficies(
        marca["brand_id"], marca["category_id"])]
    apertura = panel.apertura_por_reactivo(
        marca["brand_id"], marca["category_id"])
    c = vistas.corpus(marca, sup, apertura)
    assert c["cuadra"] is True, (
        f"La descomposición del corpus no cuadra contra la tabla: {c}. La "
        "ficha va a decir el total sin desglose.")
    assert c["reactivos"] == len(panel.reactivos)
