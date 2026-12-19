"""SQL y esquema de las tablas de C19 (sin BigQuery)."""
import pytest

from segunlaia.cualitativa import bq as XB


def test_merge_nunca_reemplaza_ok():
    sql = XB.merge_sql(XB.T_RESPUESTAS, "p.d.t", "p.d.s")
    assert "WHEN NOT MATCHED THEN INSERT" in sql
    assert "WHEN MATCHED AND T.estado IN ('error') THEN UPDATE" in sql
    assert "'ok'" not in sql
    with pytest.raises(ValueError):
        XB.merge_sql(XB.T_RESPUESTAS, "p.d.t", "p.d.s", reemplazar=("ok",))


def test_merge_con_reintento_reemplaza_solo_lo_pedido():
    sql = XB.merge_sql(XB.T_RESPUESTAS, "p.d.t", "p.d.s", reemplazar=("truncada",))
    assert "T.estado IN ('error', 'truncada')" in sql and "invalida" not in sql


def test_merge_de_items_es_solo_insercion_por_item_id():
    sql = XB.merge_sql(XB.T_ITEMS, "p.d.t", "p.d.s")
    assert "ON T.item_id = S.item_id" in sql and "UPDATE" not in sql


def test_merge_de_respuestas_por_respuesta_y_version():
    sql = XB.merge_sql(XB.T_RESPUESTAS, "p.d.t", "p.d.s")
    assert "ON T.response_id = S.response_id AND T.extractor_version = S.extractor_version" in sql


@pytest.mark.parametrize("tabla", [XB.T_RESPUESTAS, XB.T_ITEMS])
def test_ddl_tiene_cada_columna_con_su_modo(tabla):
    d = XB.ddl(tabla)
    assert d.startswith(f"CREATE TABLE IF NOT EXISTS `mi-proyecto.segunlaia.{tabla}`")
    for n, t, m, _ in XB.ESQUEMAS[tabla]:
        linea = next(x for x in d.splitlines() if x.strip().startswith(n + " "))
        assert f"{n} {t}" in linea and (("NOT NULL" in linea) == (m == "REQUIRED"))
    assert "CLUSTER BY" in d and "DROP" not in d and "OR REPLACE" not in d


def test_seleccion_lleva_los_predicados_obligatorios():
    sql = XB.seleccion_sql()
    for p in ("r.run_id = @run_id", "r.level = 'brand'", "r.status = 'ok'",
              "r.reactivo_id IN UNNEST(@reactivos)", "r.brand_id IN UNNEST(@marcas)",
              "e.extractor_version = @version", "e.estado IN UNNEST(@pagados)",
              "`mi-proyecto.segunlaia.fuentes`", "WHERE run_id = @run_id AND level = 'brand'"):
        assert p in sql, p
    assert "sources" not in sql  # las fuentes solo por la vista (C12)


def test_seleccion_sin_anti_join_no_nombra_la_tabla_de_extracciones():
    assert XB.T_RESPUESTAS not in XB.seleccion_sql(con_anti_join=False)


def test_las_claves_estan_en_el_esquema():
    for t, clave in XB.CLAVE.items():
        nombres = {n for n, *_ in XB.ESQUEMAS[t]}
        assert set(clave) <= nombres
        assert all(m == "REQUIRED" for n, _, m, _ in XB.ESQUEMAS[t] if n in clave)


def test_migracion_agrega_la_version_del_verificador_sin_recrear():
    sql, = XB.ddl_migracion(XB.T_ITEMS)
    assert sql.startswith("ALTER TABLE `mi-proyecto.segunlaia.extraccion_items` ADD COLUMN IF NOT EXISTS verificador_version STRING")
    assert XB.ddl_migracion(XB.T_RESPUESTAS) == []
    modo = next(m for n, _, m, _ in XB.ESQUEMA_ITEMS if n == "verificador_version")
    assert modo == "NULLABLE"


def test_actualizar_solo_actualiza_columnas_de_la_cita_y_nunca_inserta():
    sql = XB.actualizar_sql(XB.T_ITEMS, "p.d.t", "p.d.s")
    assert "WHEN MATCHED THEN UPDATE SET" in sql and "INSERT" not in sql and "DELETE" not in sql
    assert "ON T.item_id = S.item_id" in sql
    for c in ("verificacion", "verificador_version", "pos_char", "cita"):
        assert f"{c} = S.{c}" in sql
    for c in ("valor", "tema", "seccion", "brand_id"):
        assert f"{c} = S.{c}" not in sql
    r = XB.actualizar_sql(XB.T_RESPUESTAS, "p.d.t", "p.d.s")
    assert "n_citas_no_encontradas = S.n_citas_no_encontradas" in r and "estado" not in r
