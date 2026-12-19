"""Tests de `polaridad_bq` — schema, MERGE y la vista de consenso.

Sin red: lo que se verifica acá es la forma del SQL y del schema. El
comportamiento contra BigQuery se verifica **consultando la tabla**, que es
como se encontró que las 416 filas de D52 habían entrado con `creado_en` NULL
mientras la suite estaba verde.
"""
import re

import pytest

from segunlaia.scoring import polaridad as P
from segunlaia.scoring import polaridad_bq as B


def test_todas_las_columnas_tienen_descripcion():
    """C11: las advertencias viajan en el schema «porque la gente lee el
    schema», y además es el único canal que no depende de que una rama se
    fusione."""
    faltan = [f["name"] for f in B.SCHEMA if f["name"] not in B.DESCRIPCIONES]
    assert faltan == []
    vacias = [k for k, v in B.DESCRIPCIONES.items() if not v.strip()]
    assert vacias == []


def test_creado_en_es_required():
    """NULLABLE + convención ya falló: las 416 filas del piloto de D52
    entraron con `creado_en` NULL, el schema lo permitía, el MERGE no se
    quejó y la suite quedó verde."""
    campo = next(f for f in B.SCHEMA if f["name"] == "creado_en")
    assert campo["mode"] == "REQUIRED"


def test_polaridad_es_required():
    campo = next(f for f in B.SCHEMA if f["name"] == "polaridad")
    assert campo["mode"] == "REQUIRED"


def test_la_tabla_no_guarda_el_consenso():
    """El consenso es función de las filas de los jueces. Guardarlo además
    crearía dos verdades que se pueden desincronizar."""
    nombres = {f["name"] for f in B.SCHEMA}
    assert "consenso" not in nombres
    assert "motivo_pendiente" not in nombres
    assert "acuerdo" not in nombres


def test_el_merge_nunca_actualiza_ni_borra():
    sql = B.merge_sql("p.d.t", "p.d.s")
    assert "WHEN NOT MATCHED THEN INSERT" in sql
    for prohibido in ("WHEN MATCHED", "UPDATE SET", "DELETE", "TRUNCATE"):
        assert prohibido not in sql, (
            f"{prohibido!r} en el MERGE: retomar un job cortado volvería a "
            f"pagar o pisaría etiquetas ya pagadas")


def test_el_merge_cubre_exactamente_el_schema():
    """Una columna agregada al schema y olvidada en el MERGE entra NULL sin
    error. Es el mismo hueco que encontró la mutación en C11."""
    sql = B.merge_sql("p.d.t", "p.d.s")
    cols = sql.split("INSERT (")[1].split(")")[0]
    insertadas = [c.strip() for c in cols.split(",")]
    assert insertadas == [f["name"] for f in B.SCHEMA]


def test_la_vista_filtra_la_sonda():
    """La sonda de familia es el CONTROL, no la medición. Si entrara al
    consenso, el sesgo que se quiere medir estaría adentro del número que se
    usa para medirlo."""
    sql = B.create_view_sql("p", "d")
    assert "WHERE rol = 'base'" in sql


def test_la_vista_expone_cuenta_como_recomendacion():
    """Para que nadie lo reescriba como `polaridad != 'negativo'` en una
    fórmula: eso haría sumar a `pendiente`, que es justo lo que no se sabe.

    **Este test vigilaba la FORMA y hubo que corregirlo.** Pedía que la
    expresión dijera `n_jueces >= 2`, y ese guardia ya no está: la polaridad
    EFECTIVA vale `'pendiente'` cuando no hubo mayoría, así que exigir
    `= 'positivo'` ya excluye el caso — y con el guardia puesto, una
    aparición que una persona corrigió a positivo NO contaría, que es lo
    contrario de lo que queremos. Lo que importa es la propiedad: sin
    mayoría y sin persona, no suma. Verificado además contra la vista viva:
    idéntica en las 16.117 filas.
    """
    sql = B.create_view_sql("p", "d")
    assert "cuenta_como_recomendacion" in sql
    i = sql.index("AS cuenta_como_recomendacion")
    expr = sql[max(0, i - 200):i]
    # Pregunta por la polaridad EFECTIVA, no por la ganadora cruda.
    assert "IFNULL(d.polaridad, j.polaridad_juez) = 'positivo'" in expr
    # Y una mención eliminada no suma aunque sea positiva.
    assert "IFNULL(r.estado, '') != 'confirmado'" in expr
    # La propiedad que el guardia viejo protegía: sin mayoría, 'pendiente'.
    assert ("CASE WHEN b.n_jueces >= 2 AND e.empatadas = 1 THEN t.ganadora\n"
            "              ELSE 'pendiente' END AS polaridad_juez" in sql)


def test_el_clustering_lleva_los_predicados_obligatorios():
    assert B.CLUSTERING[0] == "run_id"
    assert "reactivo_id" in B.CLUSTERING, (
        "el desacuerdo se lee POR REACTIVO; sin reactivo_id en el cluster "
        "cada lectura escanea la tabla entera")


def test_la_clave_de_fila_lleva_el_juez_y_el_ancla():
    """`veredicto_id = sha256(ancla|juez_version)`: dos jueces sobre la misma
    mención son dos filas, no una colisión."""
    a = P.ancla_id("r", "resp", "marca", 10)
    vs = {P.veredicto_id(a, P.juez_version(j)) for j in P.JUECES_PILOTO}
    assert len(vs) == len(P.JUECES_PILOTO)


@pytest.mark.parametrize("campo", ["run_id", "reactivo_id", "juez_version"])
def test_los_predicados_obligatorios_estan_declarados_en_la_descripcion(campo):
    assert "PREDICADO OBLIGATORIO" in B.DESCRIPCIONES[campo], (
        f"{campo} es predicado obligatorio y la descripcion de columna tiene "
        f"que decirlo: es el unico canal que no depende de un merge")


def test_el_antijoin_no_usa_marca_de_agua():
    """`ancla_id` es un SHA-256: una fila nueva cae en una posición
    uniformemente aleatoria del orden, así que una marca de agua saltaría
    filas en silencio."""
    sql = B.anclas_escritas_sql("p", "d")
    for prohibido in ("ORDER BY", "LIMIT", "MAX(", "> @desde"):
        assert prohibido not in sql, f"{prohibido!r}: eso es una marca de agua"


def test_cambiar_el_tercer_juez_cambia_la_politica():
    base = P.politica_piloto()
    from dataclasses import replace
    otros = P.con_tercero("claude-sonnet-5-5", 2.0, 10.0)
    nueva = replace(base, jueces=tuple(j.identidad for j in otros)
                    + tuple(j.identidad for j in P.SONDA_FAMILIA.values()))
    assert nueva.huella != base.huella


def test_la_vista_no_agrupa_por_politica():
    """Opción (b) del equipo: el conjunto de jueces es una LENTE DE LECTURA.

    Agrupar por `politica_version` obligaba a almacenar dos veces el mismo
    veredicto cada vez que se probaba un juez distinto, y el MERGE —que
    identifica por `sha256(ancla|juez_version)`— descartaba la copia en
    silencio: se pagaba y no se guardaba.
    """
    sql = B.create_view_sql("p", "d")
    assert "politica_version" not in sql
    assert "jueces" in sql, "la lente tiene que estar expuesta para filtrarla"


def test_politica_version_es_informativa_y_lo_dice_el_schema():
    campo = next(f for f in B.SCHEMA if f["name"] == "politica_version")
    assert campo["mode"] == "NULLABLE"
    d = B.DESCRIPCIONES["politica_version"]
    assert "NO IDENTIDAD" in d and "LENTE DE LECTURA" in d


def test_la_vista_da_mayoria_con_tres_y_unanimidad_con_dos():
    sql = B.create_view_sql("p", "d")
    assert "empatadas = 1" in sql, "una mayoría es el tope sin empatar"
    assert "'sin_mayoria'" in sql and "'desacuerdo'" in sql, (
        "tres votos distintos y dos votos distintos dimensionan colas "
        "distintas y no pueden salir con el mismo motivo")
    assert "n_jueces = 2" in sql


def test_la_vista_separa_unanime_de_mayoria():
    """Un 3-0 y un 2-1 producen la misma etiqueta; que una fórmula pueda
    exigir unanimidad sin tocar la vista."""
    sql = B.create_view_sql("p", "d")
    assert "AS unanime" in sql
    assert "votos_ganadora = b.n_jueces" in sql


def test_el_antijoin_no_filtra_por_politica():
    """Un veredicto pagado sirve para cualquier conjunto de jueces que lo
    incluya: `juez_version` ya lleva modelo, razonamiento y prompt adentro."""
    sql = B.anclas_escritas_sql("p", "d")
    assert "@run" in sql
    assert "politica" not in sql
    assert "ancla_id" in sql and "juez_version" in sql


def test_existe_una_lente_vigente_para_el_panel():
    """Para que el panel no escriba la lista de jueces a mano. C10 ya mostró
    cómo termina eso: la tupla `REACTIVOS_VISIBILIDAD` escrita a mano nueve
    días porque el consumidor no podía leer el contrato."""
    jueces = [P.juez_version(j) for j in P.JUECES_PILOTO]
    sql = B.create_view_vigente_sql("p", "d", jueces, decisiones_desde="2000-01-01T00:00:00+00:00")
    assert B.VISTA_VIGENTE in sql
    for jv in jueces:
        assert jv in sql


def test_la_vista_routea_la_sospecha_y_no_la_aplica():
    """«El veredicto del juez no se aplica solo». La vista expone la
    sospecha y el estado humano por separado, y solo `confirmado` elimina."""
    sql = B.create_view_sql("p", "d")
    assert "AS sospecha_no_es_la_marca" in sql
    assert "AS estado_revision" in sql
    assert "AS mencion_eliminada" in sql
    assert "'confirmado'" in sql


def test_una_mencion_eliminada_no_cuenta_como_recomendacion():
    """Aunque sea positiva por consenso: no es una mención."""
    sql = B.create_view_sql("p", "d")
    i = sql.index("AS cuenta_como_recomendacion")
    expr = sql[max(0, i - 260):i]
    assert "!= 'confirmado'" in expr


def test_la_revision_humana_vive_en_su_propia_tabla():
    """Una decisión de persona sobrevive a un cambio de prompt, de juez y de
    política; mezclarla con los veredictos haría que un repoblado se llevara
    puesto el trabajo de alguien."""
    assert B.TABLA_REVISION != B.TABLA
    nombres = {f["name"] for f in B.REVISION_SCHEMA}
    assert "ancla_id" in nombres, "la clave estable, no mencion_id"
    assert "alias_corregido" in nombres, (
        "la salida útil del trabajo humano: cada confirmación debería reducir "
        "el próximo lote")
    assert all(f["name"] in B.REVISION_DESCRIPCIONES for f in B.REVISION_SCHEMA)


def test_la_vista_toma_la_decision_humana_mas_reciente():
    sql = B.create_view_sql("p", "d")
    assert "ORDER BY decidido_en DESC" in sql and "ROW_NUMBER()" in sql


def test_mencion_eliminada_depende_de_la_REVISION_y_no_del_juez():
    """«El veredicto del juez no se aplica solo». Si `mencion_eliminada`
    se derivara de los votos, una sospecha borraría una mención sin que nadie
    la mirara — y eso cambia la PRESENCIA, que está publicada."""
    sql = B.create_view_sql("p", "d")
    i = sql.index("AS mencion_eliminada")
    expr = sql[max(0, i - 80):i]
    assert "r.estado" in expr, (
        "la eliminación tiene que leer la tabla de revisión humana")
    assert "nem_si" not in expr, (
        "no puede derivarse de los votos de los jueces")


def test_la_lente_vigente_filtra_ANTES_de_agregar():
    """Un ancla acumula veredictos de varios experimentos, así que su lista de
    jueces casi nunca es exactamente la de producción.

    Medido: un lente escrito como `SELECT * FROM cruda WHERE jueces = '...'`
    devolvía **0 filas sobre 508 anclas que sí tenían a los tres**, y cero
    filas se ve igual que «todavía no hay datos».
    """
    jueces = [P.juez_version(j) for j in P.JUECES_PILOTO]
    sql = B.create_view_vigente_sql("p", "d", jueces, decisiones_desde="2000-01-01T00:00:00+00:00")
    assert B.VISTA_VIGENTE != B.VISTA
    assert f"`p.d.{B.VISTA_VIGENTE}`" in sql
    assert f"FROM `p.d.{B.VISTA}`" not in sql, (
        "la lente no se construye sobre la vista cruda: filtrar después de "
        "agregar no deja nada")
    a = sql.index("WHERE rol = 'base'")
    b = sql.index("),", a)
    assert "juez_version IN (" in sql[a:b], (
        "el filtro de jueces va en el CTE de votos, antes del GROUP BY")
    for jv in jueces:
        assert jv in sql


def test_la_vista_cruda_no_filtra_jueces():
    """La cruda es la que deja inspeccionar todos los experimentos."""
    assert "juez_version IN (" not in B.create_view_sql("p", "d")



# ------------------------------- descripciones de columna de la VISTA
#
# Mismo estándar que la tabla, y acá pesa más: la vista ES el contrato con el
# panel. C9/C11 — las advertencias viajan en la descripción de columna porque
# es el único canal que no depende de que alguien lea un `.md` ni de que una
# rama se fusione. La vista nació con las 21 columnas sin descripción y lo
# encontró el operador con `get_table`, no la suite.

def test_la_vista_declara_las_21_columnas_con_descripcion():
    assert set(B.VISTA_COLUMNAS) == set(B.VISTA_DESCRIPCIONES)
    vacias = [k for k, v in B.VISTA_DESCRIPCIONES.items() if len(v.strip()) < 20]
    assert vacias == [], f"descripciones vacías o de relleno: {vacias}"


def test_el_DDL_de_la_vista_lleva_las_descripciones():
    """En el DDL y no puestas a mano después: una vista recreada sin ellas las
    perdería en silencio, y `CREATE OR REPLACE VIEW` se recrea seguido."""
    for sql in (B.create_view_sql("p", "d"),
                B.create_view_vigente_sql("p", "d", ["j1"])):
        for col in B.VISTA_COLUMNAS:
            assert f"{col} OPTIONS(description=" in sql, col


def test_la_lista_de_columnas_del_DDL_es_obligatoria_y_ordenada():
    """BigQuery exige que la lista coincida en orden y cantidad con el SELECT.
    Es a propósito: una columna nueva sin descripción rompe el `CREATE VIEW`
    en vez de entrar callada."""
    sql = B.create_view_sql("p", "d")
    i = sql.index("(\n  ancla_id OPTIONS")
    j = sql.index(") AS\nWITH votos")
    bloque = sql[i:j]
    orden = [l.split(" OPTIONS")[0].strip()
             for l in bloque.split("\n") if " OPTIONS(description=" in l]
    assert orden == list(B.VISTA_COLUMNAS)


@pytest.mark.parametrize("col,trampa", [
    # Las que el operador enumeró porque su semántica se malinterpreta sola.
    ("cuenta_como_recomendacion", "polaridad != 'negativo'"),
    ("unanime", "2 contra 1"),
    ("mencion_eliminada", "NO los votos"),
    ("motivo_pendiente", "sin_mayoria"),
    ("polaridad", "NUNCA NULL"),
    ("regla_corte", "NO la etiqueta"),
    ("nem_si", "CONTEO DE VOTOS"),
    ("jueces", "LENTE"),
    ("ancla_id", "CLAVE ESTABLE"),
])
def test_la_advertencia_de_cada_columna_tramposa_esta_escrita(col, trampa):
    assert trampa in B.VISTA_DESCRIPCIONES[col], (
        f"la descripción de {col} tiene que decir «{trampa}»: es el error "
        f"que un consumidor comete solo, y que no levanta ninguna excepción")


# ------------------------------------------- la decision humana (cola D56)

def test_la_decision_humana_vive_en_su_propia_tabla():
    """**La contradiccion no se puede construir.**

    En una sola tabla se podria escribir `estado='confirmado'` —la persona
    dice que NO es la marca— y `polaridad='positivo'` en la MISMA fila. Eso
    no significa nada y nada lo impediria.

    **Este test afirmaba que `estado` no existia en decision, y eso dejo de
    ser cierto**: decision gano su propio `estado` para poder DESHACER. El
    argumento no cambio, lo que cambio es donde vive: no es que el nombre no
    se repita, es que **los dominios son disjuntos**. Una fila de decision
    sigue sin poder decir 'confirmado', que es lo unico que producia la
    contradiccion. Un test que siguiera mirando el nombre habria bloqueado el
    arreglo por una razon que ya no era la suya.
    """
    dec = {f["name"] for f in B.DECISION_SCHEMA}
    rev = {f["name"] for f in B.REVISION_SCHEMA}
    assert "polaridad" in dec and "polaridad" not in rev
    assert B.TABLA_DECISION != B.TABLA_REVISION
    # Los dos `estado` se llaman igual y NO son lo mismo: el de revision dice
    # si la mencion es la marca, el de decision si la etiqueta cuenta.
    assert not set(B.ESTADOS_DECISION) & set(B.ESTADOS_REVISION), (
        "si un valor viviera en los dos dominios, el nombre repetido pasaria "
        "de ser una molestia a ser un estado imposible escribible")
    for prohibido in ("confirmado", "rechazado", "sospecha"):
        assert prohibido not in B.ESTADOS_DECISION


def test_la_decision_humana_lleva_run_id_obligatorio():
    """Lo aprendimos en supresiones: `ancla_id` lleva el run_id adentro pero
    un sha256 es de UNA SOLA VIA. Sin la columna, una decision de otra
    corrida entra en el conjunto de esta."""
    req = {f["name"] for f in B.DECISION_SCHEMA if f["mode"] == "REQUIRED"}
    assert {"ancla_id", "run_id", "polaridad", "revisor",
            "decidido_en"} <= req


def test_pendiente_no_es_una_polaridad_que_una_persona_pueda_escribir():
    """'pendiente' significa que los jueces no llegaron a mayoria. Una
    persona que mira el caso y no se decide no escribe fila: la ausencia YA
    es ese estado. Escribirlo seria indistinguible de no haber revisado."""
    assert "pendiente" not in B.POLARIDADES_HUMANAS
    assert set(B.POLARIDADES_HUMANAS) == {"positivo", "neutral", "negativo",
                                          "mixto"}
    # Y el dominio tiene que estar PUESTO en la SQL, no solo declarado.
    sql = B.create_view_sql("p", "d")
    assert "WHERE polaridad IN ('positivo', 'neutral', 'negativo', 'mixto')" \
        in sql


def test_la_humana_gana_pero_no_pisa_a_la_de_los_jueces():
    """**Cada decision humana es una etiqueta de oro gratis.**

    Con el set de evaluacion bloqueado, el par (polaridad_juez, polaridad)
    sobre `decidida_por='humano'` es la unica medida de exactitud del juez
    que vamos a tener. Si la humana pisara sin dejar rastro perderiamos
    exactamente el par que mide.
    """
    for c in ("polaridad", "polaridad_juez", "decidida_por"):
        assert c in B.VISTA_COLUMNAS
    sql = B.create_view_sql("p", "d")
    assert "IFNULL(d.polaridad, j.polaridad_juez) AS polaridad" in sql
    assert "j.polaridad_juez," in sql
    assert "IF(d.polaridad IS NULL, 'consenso', 'humano') AS decidida_por" in sql


def test_la_decision_humana_es_ultima_gana_por_ancla():
    """Append-only: corregir AGREGA FILA, no edita. Asi la cola conserva que
    alguien cambio de opinion, que es informacion sobre el caso.

    **Este test sobrevivio a su mutante en el primer intento y el ancla era
    el problema:** buscaba `sql.index(TABLA_DECISION)`, y el nombre de la
    tabla aparece ANTES en una DESCRIPCION DE COLUMNA, asi que el `sql[i:]`
    seguia conteniendo el `DESC` del join de revision y pasaba sin mirar
    nunca la subconsulta que decia vigilar. Ahora se ancla en el `FROM`.
    """
    sql = B.create_view_sql("p", "d")
    i = sql.index(f"FROM `p.d.{B.TABLA_DECISION}`")
    bloque = sql[i:sql.index(") d USING (ancla_id)", i)]
    assert "ORDER BY decidido_en DESC) = 1" in bloque
    assert "ASC" not in bloque


def test_una_eliminada_no_suma_aunque_una_persona_la_haya_puesto_positiva():
    """La combinacion que SI se puede construir: entre las dos tablas.

    Separarlas impide la contradiccion dentro de una fila, no entre ellas.
    La vista la resuelve sin inventar: la etiqueta se VE —es trabajo de una
    persona— y NO SUMA.
    """
    sql = B.create_view_sql("p", "d")
    assert ("(IFNULL(d.polaridad, j.polaridad_juez) = 'positivo'\n"
            "   AND IFNULL(r.estado, '') != 'confirmado')" in sql)


def test_una_decision_humana_deja_de_estar_pendiente():
    sql = B.create_view_sql("p", "d")
    assert "WHEN d.polaridad IS NOT NULL THEN NULL" in sql


def test_la_familia_de_la_superficie_sale_del_mapa_y_no_de_una_copia():
    """Sin ella la pantalla muestra un «2-2» plano en vez de «los dos de la
    casa contra los dos de afuera», que es el unico desacuerdo que de verdad
    necesita una persona. Y se vuelca desde `FAMILIA_SUPERFICIE` para que una
    superficie nueva no haya que acordarse de agregarla en dos lados."""
    from segunlaia.scoring.polaridad import FAMILIA_SUPERFICIE
    sql = B.create_view_sql("p", "d")
    for plataforma, familia in FAMILIA_SUPERFICIE.items():
        assert f"WHEN '{plataforma}' THEN '{familia}'" in sql
    assert "familias" in B.VISTA_COLUMNAS
    assert "familia_superficie" in B.VISTA_COLUMNAS
    # Por juez y alineada con `jueces`/`veredictos`, no un valor suelto.
    assert ("STRING_AGG(CONCAT(m.juez_version, '=', m.familia_juez), ' | '\n"
            "                    ORDER BY m.juez_version) AS familias" in sql)


def test_reactivo_id_dice_cuando_es_obligatorio_y_cuando_engaña():
    """La descripcion anterior decia «PREDICADO OBLIGATORIO» a secas y
    backoffice la leyo como «toda consulta parte por reactivo». Partir un
    CONTEO DE ENTIDADES por reactivo muestra el efecto cuatro veces mas
    chico: 157 pares globales contra 295 sumando por reactivo."""
    d = B.VISTA_DESCRIPCIONES["reactivo_id"]
    assert "no para toda consulta" in d
    assert "157" in d and "295" in d
    for t in ("TASA", "ENTIDADES"):
        assert t in d


def _descripcion_en_el_DDL(sql: str, col: str) -> str:
    """La descripcion tal como VIAJA en el `CREATE OR REPLACE VIEW`.

    Leer el diccionario probaria que el string existe en Python; lo que hay
    que probar es que llega a BigQuery, que es donde lo lee un consumidor.
    """
    m = re.search(rf'\n  {col} OPTIONS\(description="""(.*?)"""\)', sql, re.S)
    assert m, f"{col} no tiene descripcion en el DDL de la vista"
    return m.group(1)


def test_el_DDL_avisa_que_1_1_esta_juzgado_al_1_2_por_ciento():
    """**La parcialidad de 1.1 no es detectable desde la vista.** Aca solo
    viven las anclas juzgadas, asi que 96 + 5.041 + 4.480 + 6.500 = 16.117
    cuadra exacto y ninguna de las 25 columnas expone el universo sin juzgar:
    un agregado sin filtro de reactivo mezcla tres poblaciones completas con
    una tajada del 1,2 % y no levanta ninguna excepcion. Ya costo dos
    discrepancias el 2026-10-06 — 16.117 contra 16.021 y 2.792 contra 2.755,
    y la diferencia es exactamente 1.1.

    El aviso tiene que viajar en las DOS vistas, porque el panel consume la
    vigente y nadie recrea las descripciones a mano.
    """
    for sql in (B.create_view_sql("p", "d"),
                B.create_view_vigente_sql("p", "d", ["j1"])):
        d = _descripcion_en_el_DDL(sql, "reactivo_id")

        # El dato primero: cuanto se juzgo, de cuanto, y a que tasa.
        m = re.search(r"(\S+) de (\S+) menciones", d)
        assert m, "falta «N de M menciones»: el porcentaje solo no es auditable"
        juzgadas, universo = (int(x.replace(".", "")) for x in m.groups())
        tasa = round(100 * juzgadas / universo, 1)
        assert tasa == 1.2, f"la tasa escrita no da 1,2 %: da {tasa}"
        assert f"{str(tasa).replace('.', ',')} %" in d

        # Los otros tres completos, y la suma que hace invisible el hueco.
        assert "100 %" in d
        suma = re.search(r"\(([\d. +]+) = ([\d.]+)\)", d)
        assert suma, "falta la suma que cuadra: es la razon por la que no se ve"
        sumandos = [int(x.replace(".", "")) for x in suma.group(1).split(" + ")]
        total = int(suma.group(2).replace(".", ""))
        assert sum(sumandos) == total, f"{sumandos} no suma {total}"
        assert juzgadas in sumandos, "las de 1.1 no son uno de los sumandos"
        assert len(sumandos) == 4, "son cuatro reactivos en la vista"

        # La cifra va con su alcance, y las dos discrepancias tienen que
        # RESTAR el 1.1 — si no, la advertencia esta contando otra cosa.
        pares = re.findall(r"([\d.]+) contra ([\d.]+)", d)
        assert len(pares) == 2, f"faltan las dos discrepancias del dia: {pares}"
        con, sin = (int(x.replace(".", "")) for x in pares[0])
        assert con == total, "la primera discrepancia es el total de la vista"
        assert con - sin == juzgadas, (
            f"{con} - {sin} tiene que dar exactamente las {juzgadas} del 1.1")
        otro_con, otro_sin = (int(x.replace(".", "")) for x in pares[1])
        assert 0 < otro_con - otro_sin < juzgadas, (
            "la segunda discrepancia sale de una SUBPOBLACION del 1.1: su "
            "diferencia tiene que ser positiva y menor que las del 1.1")

        # Y con su fecha y su run: una cifra sin ellos envejece sin avisar.
        assert "2026-10-06" in d
        assert "alpha-v1-20260919" in d

        # No lo vas a ver venir desde adentro, y el camino para reconstruirlo.
        assert "raw_responses" in d and "response_id" in d, (
            "sin el cruce que lo reconstruye la advertencia no se puede "
            "reverificar, y envejece sin que nadie lo note")
        assert "matcher_version" in d


# ------------------------- columnas que una decision humana SUPERA

#: Las que dejan de describir al caso cuando una persona decide: siguen
#: siendo ciertas sobre los jueces y **ya no responden la pregunta que un
#: consumidor les hace**. Las cuatro necesitan la advertencia fuerte, con el
#: filtro correcto adentro. `unanime` y `sospecha_no_es_la_marca` son el
#: mismo caso exacto: un hecho de los jueces que una decision humana supera
#: SIN CAMBIARLO, y por eso una cola filtrada por ellas nunca se vacia.
@pytest.mark.parametrize("col,filtro", [
    ("unanime", "unanime OR decidida_por = 'humano'"),
    ("sospecha_no_es_la_marca",
     "sospecha_no_es_la_marca AND estado_revision = 'sospecha'"),
])
def test_la_columna_que_una_decision_humana_supera_dice_el_filtro_correcto(
        col, filtro):
    """**El bug que esto atrapa ya ocurrio.** La cola de desacuerdos filtraba
    `unanime = FALSE AND polaridad != 'pendiente'`: despues de que una
    persona decide, `unanime` sigue en FALSE —describe a los votos— y
    `polaridad` pasa a ser la etiqueta humana, que no es 'pendiente'. **La
    fila vuelve a la cola, para siempre.**

    No alcanza con avisar que la columna habla de los jueces: hay que dar el
    filtro, porque quien arma una cola necesita uno y va a escribir alguno.
    """
    d = B.VISTA_DESCRIPCIONES[col]
    assert filtro in d, (
        f"la descripcion de {col} tiene que traer el filtro correcto para una "
        f"cola: sin el, quien arma una la escribe mal y no falla nada")
    assert "LOS JUECES" in d
    # **Y un solo filtro.** Una descripcion que da dos distintos deja elegir
    # el malo, y el final es donde se busca uno: `unanime` cerraba diciendo
    # "el filtro es `unanime`" DESPUES de haber avisado que no alcanza.
    assert "el filtro es `unanime` y no" not in d


#: La clase MENOR, y va distinguida a proposito: estas NO cambian de
#: significado cuando una persona decide —siguen describiendo bien a los
#: jueces—. El riesgo es que se lean como «la evidencia detras de la etiqueta
#: publicada». Ponerles la advertencia fuerte la diluye, y una advertencia
#: diluida se gasta.
@pytest.mark.parametrize("col", ["n_jueces", "jueces", "veredictos", "nem_si"])
def test_las_columnas_de_los_jueces_avisan_sin_la_advertencia_fuerte(col):
    d = B.VISTA_DESCRIPCIONES[col]
    assert "Describe a LOS JUECES" in d
    assert "PARA SIEMPRE" not in d, (
        f"{col} no es el caso de `unanime`: su significado NO cambia cuando "
        f"una persona decide. Igualar las dos advertencias gasta la fuerte")


def test_ningun_consumidor_del_repo_filtra_una_cola_por_la_columna_superada():
    """**La revision que la regla manda**, hecha sobre el codigo y no sobre
    la memoria: cuando una columna gana un vecino que la supera hay que ir a
    buscar quien consumia a la primera.

    Lo caro es que un cambio de semantica **no rompe nada**: no hay
    compilador que proteste, ni test que falle, ni fila rara. Solo hay un
    resultado que dejo de significar lo que significaba, y sigue siendo
    plausible. Por eso lo vigila un test y no una costumbre.
    """
    import pathlib
    raiz = pathlib.Path(__file__).resolve().parents[2]
    malos = []
    for f in sorted((raiz / "scripts").glob("*.py")):
        txt = f.read_text()
        for i, linea in enumerate(txt.splitlines(), start=1):
            if "sospecha_no_es_la_marca" not in linea:
                continue
            if "WHERE" not in linea and "AND" not in linea:
                continue          # no es un filtro, es una proyeccion
            # Un filtro por la sospecha tiene que acotar el estado tambien.
            ventana = "\n".join(txt.splitlines()[max(0, i - 4):i + 4])
            if "estado_revision" not in ventana:
                malos.append(f"{f.name}:{i}")
    assert not malos, (
        f"filtran por la sospecha sin mirar estado_revision en {malos}: "
        f"devuelve para siempre las que una persona ya rechazo")


# ---------------------------------------------------- camino de batch

def test_perplexity_no_tiene_camino_de_batch():
    """Verificado contra el proveedor: `/async/chat/completions` con
    `sonar-pro` devuelve `400 invalid_model`. Que la fachada lo diga con un
    error claro evita que alguien lo agregue a un despacho y espere
    resultados que nunca van a llegar."""
    from segunlaia.scoring import polaridad_batch as PB
    assert "perplexity" not in PB.DESPACHO
    with pytest.raises(ValueError, match="sin camino de batch"):
        PB.despachar(P.SONDA_FAMILIA["perplexity"], "k", [], "etq")


def test_los_tres_jueces_de_base_si_tienen_camino_de_batch():
    from segunlaia.scoring import polaridad_batch as PB
    for j in P.JUECES_PILOTO:
        assert j.proveedor in PB.DESPACHO, j.modelo
        assert j.proveedor in PB.ESTADO
        assert j.proveedor in PB.RECOLECCION


def test_cada_proveedor_tiene_su_propia_funcion_de_estado():
    """Tres formas que no se parecen en nada: un `if` adentro de una sola
    función es cómo `estado_google` terminó llamando a `_http` sin headers y
    nadie lo vio hasta que corrió."""
    from segunlaia.scoring import polaridad_batch as PB
    assert len({PB.ESTADO[k] for k in PB.ESTADO}) == len(PB.ESTADO)
    assert len({PB.RECOLECCION[k] for k in PB.RECOLECCION}) == len(PB.RECOLECCION)


@pytest.mark.parametrize("proveedor,ident", [
    ("openai", "batch_x"), ("google", "batches/x"), ("anthropic", "msgbatch_x"),
])
def test_cada_consulta_de_estado_se_EJECUTA_contra_la_red_stubbeada(
        proveedor, ident, monkeypatch):
    """Stubeo `_http`, que es la RED, y ejecuto de verdad.

    Un test que solo mire la firma de `estado_google` no encuentra el bug que
    tuvo: la firma estaba bien y la llamada interna a `_http` iba sin
    `headers`. Lo único que lo atrapa es ejecutar la función.
    """
    from segunlaia.scoring import polaridad_batch as PB
    vistas = []

    def falso(metodo, url, headers, cuerpo=None, binario=None, timeout=600):
        vistas.append((metodo, url, headers))
        return 200, {"status": "completed", "processing_status": "ended",
                     "metadata": {"state": "BATCH_STATE_SUCCEEDED"}}

    monkeypatch.setattr(PB, "_http", falso)
    estado, listo, crudo = PB.ESTADO[proveedor]("clave-falsa", ident)
    assert vistas, "no llamó a la red: el test no probó nada"
    metodo, url, headers = vistas[0]
    assert metodo == "GET" and isinstance(headers, dict)
    assert listo is True and estado


@pytest.mark.parametrize("proveedor", ["openai", "google", "anthropic"])
def test_una_consulta_de_estado_en_curso_no_se_declara_lista(
        proveedor, monkeypatch):
    """La contracara, en su propio test: «no terminó» tiene que distinguirse
    de «terminó», o el recolector escribe de menos y se va contento."""
    from segunlaia.scoring import polaridad_batch as PB
    monkeypatch.setattr(PB, "_http", lambda *a, **k: (200, {
        "status": "in_progress", "processing_status": "in_progress",
        "metadata": {"state": "BATCH_STATE_RUNNING"}}))
    _, listo, _ = PB.ESTADO[proveedor]("k", "id")
    assert listo is False


# ------------------------------- "cero trabajo" no es "todo el trabajo"



# ------------------------------------------- deshacer una decision (estado)

def test_una_persona_puede_retirar_su_decision_y_no_solo_cambiarla():
    """**El hueco:** `polaridad_revision` tiene 'rechazado' —la persona dice
    que SI es la marca— y `polaridad_decision` no tenia equivalente. Se podia
    cambiar de opinion; no se podia retirarla.

    Peor: escribir 'pendiente' para deshacer **ni siquiera revertia**. La
    vista descarta el valor fuera de dominio ANTES del ROW_NUMBER —proteccion
    deliberada, sigue puesta— asi que la decision anterior quedaba publicada
    y la persona creia haberla deshecho.
    """
    assert "estado" in {f["name"] for f in B.DECISION_SCHEMA}
    assert B.ESTADOS_DECISION == ("decidida", "retirada")


def test_el_deshacer_NO_es_un_valor_mas_de_polaridad():
    """`polaridad` es una ETIQUETA. Meterle un no-valor es la misma
    conflacion que ya se rechazo con 'pendiente': confunde «que dijo la
    persona» con «si lo que dijo cuenta»."""
    assert "retirada" not in B.POLARIDADES_HUMANAS
    assert set(B.POLARIDADES_HUMANAS) == {"positivo", "neutral", "negativo",
                                          "mixto"}


def test_una_fila_retirada_conserva_su_polaridad():
    """**Caso 3.** Dice QUE se retiro, que es historia del caso. Por eso
    `polaridad` sigue REQUIRED: para deshacer no se manda una etiqueta vacia
    ni 'pendiente', se manda `estado='retirada'` con la que se retira."""
    req = {f["name"] for f in B.DECISION_SCHEMA if f["mode"] == "REQUIRED"}
    assert "polaridad" in req and "estado" in req
    d = B.DECISION_DESCRIPCIONES["estado"]
    assert "CONSERVA SU POLARIDAD" in d
    assert "estado='retirada'" in d, (
        "la descripcion tiene que decir COMO se consultan las retiradas: en "
        "la vista no se ven, porque la vista publica lo que cuenta")


def test_la_vista_anula_la_etiqueta_de_una_retirada_y_vuelve_al_consenso():
    """**Casos 1 y 2.** La retirada ES del dominio —por eso no la descarta el
    filtro— y gana por ser la mas reciente; lo unico que hace es anular la
    etiqueta. De ahi en adelante todo cae solo por el `IFNULL` que ya estaba:
    `polaridad` vuelve al consenso, `decidida_por` a 'consenso' y
    `motivo_pendiente` a describir a los jueces. **No hay una segunda regla
    que mantener sincronizada**, que es el punto del diseno.
    """
    sql = B.create_view_sql("p", "d")
    i = sql.index(f"FROM `p.d.{B.TABLA_DECISION}`")
    bloque = sql[i:sql.index(") d USING (ancla_id)", i)]
    assert "IF(estado = 'retirada', NULL, polaridad) AS polaridad" in sql[:i], (
        "la retirada tiene que anular la etiqueta en la proyeccion")
    assert "AND estado IN ('decidida', 'retirada')" in bloque
    # Y nadie puso una regla paralela: la caida al consenso sigue siendo el
    # mismo IFNULL de siempre.
    assert "IFNULL(d.polaridad, j.polaridad_juez) AS polaridad" in sql
    assert "IF(d.polaridad IS NULL, 'consenso', 'humano') AS decidida_por" in sql


def test_la_proteccion_contra_el_valor_mal_escrito_sigue_puesta():
    """**Caso 4.** Lo que cambio es que ahora hay una forma VALIDA de
    retirar; lo que NO cambio es que una fila fuera de dominio no le gana a
    una decision valida anterior. Las dos mitades, porque aflojar la segunda
    para conseguir la primera era el error facil."""
    sql = B.create_view_sql("p", "d")
    i = sql.index(f"FROM `p.d.{B.TABLA_DECISION}`")
    bloque = sql[i:sql.index(") d USING (ancla_id)", i)]
    assert "WHERE polaridad IN ('positivo', 'neutral', 'negativo', 'mixto')" \
        in bloque
    assert "'pendiente'" not in bloque
    # El filtro va ANTES del ROW_NUMBER, que es lo que lo hace proteccion y
    # no decoracion.
    assert bloque.index("WHERE polaridad IN") < bloque.index("QUALIFY")


def test_los_dos_estado_se_llaman_igual_y_tienen_dominios_disjuntos():
    """El riesgo que esta columna introduce, escrito donde se ve: dos tablas
    hermanas con una columna `estado` que **no significa lo mismo**. Aca si
    la mencion ES la marca; alla si la etiqueta cuenta."""
    assert not set(B.ESTADOS_DECISION) & set(B.ESTADOS_REVISION)
    assert set(B.ESTADOS_REVISION) == {"sospecha", "confirmado", "rechazado"}


def test_la_descripcion_de_estado_dice_el_PORQUE_y_no_solo_los_valores():
    """Una enumeracion de valores no explica por que la columna existe, y el
    porque es lo que impide que alguien la 'simplifique' de vuelta a un valor
    de `polaridad`."""
    d = B.DECISION_DESCRIPCIONES["estado"]
    assert "'pendiente' no sirve para deshacer" in d
    assert "LOS JUECES" in d, (
        "tiene que decir que 'pendiente' es un hecho de los jueces y no una "
        "accion de una persona — ese es el argumento entero")
    assert "polaridad_revision" in d, "la simetria entre las dos tablas"


# --------------------------------------------------- la migracion de `estado`

class _TablaFalsa:
    """Lo justo de una `bigquery.Table`: un schema con `name` y `description`."""

    def __init__(self, campos):
        self.schema = [type("F", (), {"name": n, "description": d})()
                       for n, d in campos]


class _BigQueryFalso:
    """**Modela las dos partes que nos mordieron.**

    1. Un `CREATE TABLE` crea las columnas **SIN descripción**. Es lo que
       BigQuery hace de verdad, y es por lo que un `DROP` + `CREATE` se lleva
       el contrato puesto con el job en 0.
    2. `get_table` devuelve una **copia**, como cualquier lectura del
       servidor. Si devolviera el mismo objeto que `update_table` mutó, una
       verificación que relee pasaría sin haber ido a ningún lado — y el
       punto de la verificación es justamente no creerle a la escritura.
    """

    def __init__(self, campos, filas=0, *, update_funciona=True):
        self.campos = list(campos) if campos is not None else None
        self.filas = filas
        self.update_funciona = update_funciona
        self.consultas = []

    def get_table(self, ref):
        if self.campos is None:
            raise RuntimeError("404")
        return _TablaFalsa(self.campos)

    def update_table(self, tabla, campos):
        if self.update_funciona:
            self.campos = [(f.name, f.description) for f in tabla.schema]
        return self.get_table(None)

    def query(self, sql):
        self.consultas.append(sql)
        if sql.startswith("DROP TABLE"):
            self.campos = None
        elif sql.lstrip().startswith("CREATE TABLE"):
            # Sin descripciones, como BigQuery.
            self.campos = [(f["name"], None) for f in B.DECISION_SCHEMA]
        n = self.filas
        return type("J", (), {"result": lambda _: [{"n": n}]})()


SIN_ESTADO = [(f["name"], "algo") for f in B.DECISION_SCHEMA
              if f["name"] != "estado"]


def test_la_migracion_de_estado_se_planta_si_la_tabla_tiene_filas():
    """**La ventana es que `polaridad_decision` está en 0 filas.** `estado` es
    REQUIRED y BigQuery no deja agregar una REQUIRED a una tabla existente, así
    que hay que recrear — y recrear una tabla con datos los pierde.

    Mejor enterarse por una excepción que por una tabla vaciada: si alguien
    escribió primero, la migración correcta es otra (copiar con
    `estado='decidida'` y renombrar) y ésta no la hace.
    """
    c = _BigQueryFalso(SIN_ESTADO, filas=3)
    with pytest.raises(RuntimeError, match="3 filas"):
        B.migrar_decision_estado(c, "p", "d")
    assert not any("DROP" in q for q in c.consultas), (
        "se plantó DESPUÉS de tirar la tabla, que es justo lo que no puede pasar")


def test_la_migracion_no_deja_ninguna_columna_sin_descripcion():
    """**Esto ya falló en producción.** La primera corrida recreó la tabla y
    se llevó puestas las SIETE descripciones, en silencio y con el `CREATE` en
    0; hubo que repararlas a mano.

    Es el mismo modo de falla que en las vistas —«una vista recreada sin la
    lista pierde las descripciones en silencio»— pero ahí la protección es el
    propio BigQuery, que **rompe el `CREATE`** si falta una de la lista del
    DDL. **En una tabla no hay esa protección**: el `CREATE TABLE` acepta
    columnas sin descripción sin chistar, y recrear es justo el camino que las
    borra.
    """
    c = _BigQueryFalso(SIN_ESTADO, filas=0)
    assert "descripciones" in B.migrar_decision_estado(c, "p", "d")
    assert any("DROP TABLE" in q for q in c.consultas)
    sin = [n for n, d in c.campos if not (d or "").strip()]
    assert not sin, f"la migración dejó sin descripción: {sin}"
    assert len(c.campos) == len(B.DECISION_SCHEMA)


def test_la_migracion_VERIFICA_y_no_confia_en_que_el_update_salio_bien():
    """«Una migración que deja la tabla sin contrato no terminó bien aunque el
    `CREATE` haya salido 0.» Por eso relee de BigQuery después de escribir en
    vez de dar por hecho que `update_table` hizo algo: el fallo que nos pasó
    no tiró ninguna excepción."""
    c = _BigQueryFalso(SIN_ESTADO, filas=0, update_funciona=False)
    with pytest.raises(RuntimeError, match="SIN DESCRIPCION"):
        B.migrar_decision_estado(c, "p", "d")


def test_la_migracion_crea_con_descripciones_si_la_tabla_no_existe():
    """La otra rama, que tenía el mismo agujero y nadie había mirado."""
    c = _BigQueryFalso(None, filas=0)
    B.migrar_decision_estado(c, "p", "d")
    assert not [n for n, d in c.campos if not d]


def test_crear_y_la_migracion_miran_la_MISMA_lista_de_tablas():
    """Una tabla que se agrega en un lado y se olvida en el otro es
    exactamente como `polaridad_decision` quedó sin descripciones."""
    tablas = {t for t, _, _ in B.tablas_descritas()}
    assert tablas == {B.TABLA, B.TABLA_REVISION, B.TABLA_DECISION,
                      B.TABLA_BITACORA}
    for tabla, ddl, schema_fn in B.tablas_descritas():
        campos = schema_fn()
        assert campos, tabla
        sin = [f["name"] for f in campos
               if not (f.get("description") or "").strip()]
        assert not sin, f"{tabla} declara campos sin descripcion: {sin}"
