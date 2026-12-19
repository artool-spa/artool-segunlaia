"""Tests del ranking y la ficha técnica de Visibilidad (C11)."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest

from segunlaia.config import DATA_DIR, load_alpha_brands
from segunlaia.scoring import pesos as PESOS
from segunlaia.scoring.menciones import MatcherAlias
from segunlaia.scoring.formula import VIGENTE as FORMULA, vis_f1
from segunlaia.scoring.ranking import (
    DIMENSION, DIMENSIONES_DEL_INDICE, FACTOR_SENSIBILIDAD, FichaMarca,
    es_sensible, ficha_categoria, verificar,
)
from segunlaia.scoring.ranking_bq import (
    CLUSTERING, MARCA_SCHEMA, TABLA, create_table_sql, fila, merge_sql,
    visibilidad_id,
)
from segunlaia.scoring.visibilidad import ErrorVisibilidad, Respuesta

AHORA = dt.datetime(2026, 9, 25, 12, 0, tzinfo=dt.timezone.utc)


def r(rid, plat, **men):
    return Respuesta(rid, plat, dict(men))


# --------------------------------------------------------------------------
# Que nadie confunda esto con el índice
# --------------------------------------------------------------------------


class TestNoEsElIndice:
    """Hoy existe 1 de las 5 dimensiones. El nombre y el dato tienen que
    decirlo solos: un campo llamado `score` invita a graficarlo como si fuera
    el índice completo."""

    def test_la_tabla_se_llama_visibilidad(self):
        assert TABLA == "visibilidad_marca"
        assert "score" not in TABLA and "ranking" not in TABLA

    def test_ningun_campo_se_llama_score_ni_ranking(self):
        nombres = {f["name"] for f in MARCA_SCHEMA}
        nombres |= {g["name"] for f in MARCA_SCHEMA
                    if f["type"] == "RECORD" for g in f["fields"]}
        for n in nombres:
            assert "score" not in n, f"{n} invita a leerse como el índice"
            assert n != "ranking"

# --------------------------------------------------------------------------
# Ranking por categoría
# --------------------------------------------------------------------------


class TestRankingPorCategoria:
    def test_el_empate_viaja_en_el_dato(self):
        """Si el consumidor tuviera que aplicar el umbral por su cuenta,
        alguien se va a olvidar.

        `c` no se menciona, así que saca 0 y queda lejos del grupo; `a` (1ª,
        100 pts) y `b` (2ª, 70 pts) están a 30, por debajo del umbral."""
        rs = [r("c1", "chatgpt", a=1, b=2)]
        f = ficha_categoria(rs, ["a", "b", "c"], umbral=40.0)
        assert f["a"].posicion_categoria == f["b"].posicion_categoria == 1
        assert f["a"].empatada_con == ["b"]
        assert f["b"].empatada_con == ["a"]
        assert f["c"].empatada_con == []

    def test_las_posiciones_saltan_como_en_deporte(self):
        rs = [r("c1", "chatgpt", a=1, b=2)]
        f = ficha_categoria(rs, ["a", "b", "c"], umbral=40.0)
        assert sorted(x.posicion_categoria for x in f.values()) == [1, 1, 3]

    def test_umbral_cero_no_empata_a_nadie(self):
        rs = [r("c1", "chatgpt", a=1, b=2)]
        f = ficha_categoria(rs, ["a", "b", "c"], umbral=0.0)
        assert all(not x.empatada_con for x in f.values())

    def test_umbral_negativo_es_error(self):
        """Lo atrapa la guarda de la ficha —que dice de dónde vino el
        umbral— y no la de `agrupar_empates` más abajo."""
        with pytest.raises(ErrorVisibilidad, match="umbral de la categoría"):
            ficha_categoria([r("c1", "chatgpt", a=1)], ["a"], umbral=-1.0)

    def test_categoria_vacia_es_error(self):
        with pytest.raises(ErrorVisibilidad):
            ficha_categoria([r("c1", "chatgpt")], [], umbral=5.0)

    def test_el_umbral_de_la_categoria_viaja_en_cada_fila(self):
        f = ficha_categoria([r("c1", "chatgpt", a=1)], ["a"], umbral=7.25)
        assert f["a"].umbral_empate_categoria == 7.25


class TestPercentilEnCategoria:
    def test_es_hazen_y_nunca_toca_los_bordes(self):
        """D29: el textual da solo 3 valores en las categorías de 3 marcas y
        deja el ranking global arrancando con un empate de 55."""
        rs = [r("c1", "chatgpt", a=1, b=2, c=3)]
        f = ficha_categoria(rs, ["a", "b", "c"], umbral=0.0)
        assert f["a"].percentil_en_categoria == pytest.approx(83.33, abs=0.01)
        assert f["c"].percentil_en_categoria == pytest.approx(16.67, abs=0.01)
        for x in f.values():
            assert 0 < x.percentil_en_categoria < 100

    def test_el_percentil_hereda_el_empate(self):
        rs = [r("c1", "chatgpt", a=1, b=2)]
        f = ficha_categoria(rs, ["a", "b", "c"], umbral=40.0)
        assert f["a"].percentil_en_categoria == f["b"].percentil_en_categoria


# --------------------------------------------------------------------------
# Apertura por superficie y cobertura
# --------------------------------------------------------------------------


class TestAperturaPorSuperficie:
    def test_una_fila_por_superficie_presente(self):
        rs = [r("c1", "chatgpt", a=1), r("g1", "gemini", a=1),
              r("p1", "perplexity")]
        f = ficha_categoria(rs, ["a"], umbral=5.0)["a"]
        assert [s.plataforma for s in f.superficies] == [
            "chatgpt", "gemini", "perplexity"]

    def test_distingue_a_la_marca_pareja_de_la_concentrada(self):
        """Es lo que hace accionable la ficha: 80 % en una superficie y 10 %
        en otra es un problema distinto a 45 % en todas."""
        rs = [r("c1", "chatgpt", a=1, b=50), r("g1", "gemini", b=1)]
        f = ficha_categoria(rs, ["a", "b"], umbral=5.0)
        conc = {s.plataforma: s.visibilidad for s in f["a"].superficies}
        pareja = {s.plataforma: s.visibilidad for s in f["b"].superficies}
        # `a` solo existe en ChatGPT: el 100 y el 0 conviven en la misma ficha.
        assert conc["chatgpt"] == 100.0 and conc["gemini"] == 0.0
        # `b` aparece en las dos: ninguna superficie en cero.
        assert min(pareja.values()) > 0
        assert max(conc.values()) - min(conc.values()) > (
            max(pareja.values()) - min(pareja.values()))

    def test_cada_superficie_trae_su_peso_y_si_es_juicio(self):
        """**El panel deriva una etiqueta visible de este booleano.** Desde
        D48 ninguna superficie es juicio: la ola nueva del estudio midió
        Google AI Mode, que era la única. El test fija el VALOR y no la
        intención, que es lo que pedía el encargo: si alguien vuelve a poner
        `JUICIO` en `PROCEDENCIA` sin tocar el peso, esto se cae."""
        rs = [r("c1", "chatgpt", a=1), r("g1", "google_ai_mode", a=1)]
        f = ficha_categoria(rs, ["a"], umbral=5.0)["a"]
        por = {s.plataforma: s for s in f.superficies}
        assert por["google_ai_mode"].peso_es_juicio is False
        assert por["chatgpt"].peso_es_juicio is False
        assert all(s.peso_es_juicio is False for s in f.superficies)
        assert por["chatgpt"].peso == pytest.approx(
            PESOS.normalizados()["chatgpt"])

    def test_la_cobertura_viaja_por_superficie_y_en_total(self):
        """Una marca medida sobre 36 respuestas y otra sobre 12 no merecen la
        misma confianza."""
        rs = [r("c1", "chatgpt", a=1), r("c2", "chatgpt", a=1),
              r("g1", "gemini", a=1)]
        f = ficha_categoria(rs, ["a"], umbral=5.0)["a"]
        assert f.respuestas == 3
        assert {s.plataforma: s.respuestas for s in f.superficies} == {
            "chatgpt": 2, "gemini": 1}


# --------------------------------------------------------------------------
# Sensibilidad al peso
# --------------------------------------------------------------------------


class TestSensibilidadAlPeso:
    def test_el_factor_es_dos(self):
        """A 1× la bandera se enciende en el 37 % de las filas y deja de ser
        una advertencia."""
        assert FACTOR_SENSIBILIDAD == 2.0

    def test_predicado_puro(self):
        assert es_sensible(11.0, 5.0) is True
        assert es_sensible(9.0, 5.0) is False
        assert es_sensible(9.0, 5.0, factor=1.0) is True

    def test_es_relativo_a_la_categoria(self):
        """10 puntos de rango pesan distinto donde el piso es 3,6 que donde
        es 9,5."""
        assert es_sensible(10.0, 3.6) is True
        assert es_sensible(10.0, 9.5) is False

    def test_una_marca_concentrada_es_sensible(self):
        rs = [r("c1", "chatgpt", a=1), r("p1", "perplexity", a=1, b=1),
              r("g1", "gemini", b=1)]
        f = ficha_categoria(rs, ["a", "b"], umbral=1.0)
        assert f["a"].sensibilidad_pesos > 0
        assert f["a"].sensibilidad_alta is True

    def test_una_marca_ausente_de_todas_no_es_sensible(self):
        rs = [r("c1", "chatgpt", b=1), r("g1", "gemini", b=1)]
        f = ficha_categoria(rs, ["a", "b"], umbral=1.0)
        assert f["a"].sensibilidad_pesos == 0.0
        assert f["a"].sensibilidad_alta is False


# --------------------------------------------------------------------------
# Invariantes del ranking
# --------------------------------------------------------------------------


def _ficha(bid, cat="c", pos=1, pct=50.0, emp=()):
    return FichaMarca(brand_id=bid, category_id=cat, categoria_marcas=3,
                      visibilidad=10.0, presencia_efectiva=10.0, prominencia=100.0,
                      posicion_categoria=pos, empatada_con=list(emp),
                      percentil_en_categoria=pct, umbral_empate_categoria=5.0,
                      respuestas=6)


class TestInvariantes:
    def test_universo_completo_y_una_sola_vez(self):
        verificar([_ficha("a"), _ficha("b")], {"a", "b"})

    def test_marca_repetida(self):
        with pytest.raises(ErrorVisibilidad, match="repetidas"):
            verificar([_ficha("a"), _ficha("a")], {"a"})

    def test_marca_faltante(self):
        with pytest.raises(ErrorVisibilidad, match="no cubre el universo"):
            verificar([_ficha("a")], {"a", "b"})

    def test_marca_de_mas(self):
        with pytest.raises(ErrorVisibilidad, match="no cubre el universo"):
            verificar([_ficha("a"), _ficha("z")], {"a"})

    @pytest.mark.parametrize("pct", [0.0, 100.0, -1.0, 101.0])
    def test_percentil_fuera_del_intervalo_abierto(self, pct):
        with pytest.raises(ErrorVisibilidad, match="percentil"):
            verificar([_ficha("a", pct=pct)], {"a"})

    def test_empate_con_una_marca_de_otra_categoria(self):
        fichas = [_ficha("a", cat="c1", emp=["b"]), _ficha("b", cat="c2")]
        with pytest.raises(ErrorVisibilidad, match="no está en su categoría"):
            verificar(fichas, {"a", "b"})

    def test_empatadas_con_posiciones_distintas(self):
        fichas = [_ficha("a", pos=1, emp=["b"]), _ficha("b", pos=2, emp=["a"])]
        with pytest.raises(ErrorVisibilidad, match="posiciones"):
            verificar(fichas, {"a", "b"})

# --------------------------------------------------------------------------
# Persistencia
# --------------------------------------------------------------------------


class TestPersistencia:
    def test_la_identidad_lleva_version_escenario_Y_FORMULA(self):
        """Varias configuraciones conviven en la tabla, igual que en C10.

        La fórmula entra a la identidad (D51): sin eso, cambiar la tabla de
        tramos reescribía las filas vigentes con un número que mide otra
        cosa, y el MERGE reportaba éxito.
        """
        base = visibilidad_id("r", "alias-v2", "D", FORMULA, "bci")
        assert base != visibilidad_id("r", "alias-v1", "D", FORMULA, "bci")
        assert base != visibilidad_id("r", "alias-v2", "C", FORMULA, "bci")
        assert base != visibilidad_id("r2", "alias-v2", "D", FORMULA, "bci")
        assert base != visibilidad_id("r", "alias-v2", "D", FORMULA, "otra")
        assert base != visibilidad_id("r", "alias-v2", "D", vis_f1(), "bci")
        assert len(base) == 64

    def test_la_identidad_NO_acepta_el_rotulo_como_string(self):
        """El rótulo se deriva de la fórmula que corrió. Si se pudiera pasar
        suelto, se podría escribir una fila calculada con una fórmula y
        rotulada con otra — que es exactamente lo que D51 vino a hacer
        imposible."""
        with pytest.raises(TypeError, match="Formula"):
            visibilidad_id("r", "alias-v2", "D", "vis-f2+f-ac306ef73522", "bci")

    def test_el_merge_ACTUALIZA_a_diferencia_de_C10(self):
        """C10 es insert-if-absent porque una mención observada no cambia.
        Una fila de C11 es un cálculo derivado que se rehace cuando llegan
        respuestas nuevas."""
        sql = merge_sql("t", "s")
        assert "WHEN MATCHED THEN UPDATE SET" in sql
        assert "WHEN NOT MATCHED THEN INSERT" in sql
        assert "DELETE" not in sql and "TRUNCATE" not in sql

    def test_el_merge_actualiza_el_puntaje_y_la_posicion(self):
        sql = merge_sql("t", "s")
        for campo in ("visibilidad", "presencia", "presencia_efectiva",
                      "posicion_categoria",
                      "percentil_global", "superficies", "calculado_at"):
            assert f"{campo} = S.{campo}" in sql

    def test_el_ddl_agrupa_y_no_particiona(self):
        ddl = create_table_sql("p", "d")
        assert f"CLUSTER BY {', '.join(CLUSTERING)}" in ddl
        assert "PARTITION BY" not in ddl

    def test_prominencia_nula_sobrevive_a_la_serializacion(self):
        f = ficha_categoria([r("c1", "chatgpt", b=1)], ["a", "b"],
                            umbral=5.0)["a"]
        d = fila(f, run_id="r", matcher_version="v", formula=FORMULA,
                 nombre="A", calculado_at=AHORA)
        assert d["prominencia"] is None
        assert d["presencia"] == 0.0


class TestElPercentilPromedia50PorIdentidad:
    """Con **rango medio** del grupo de empate (D37), el percentil promedia
    **50,00 exacto**. No es una propiedad de estos datos: es álgebra.

    La suma de rangos medios de una categoría es `n(n+1)/2` **pase lo que
    pase con los empates** —conservar la suma es justamente la razón por la
    que el rango medio es la convención estándar—, así que el rango promedio
    es `(n+1)/2` y el percentil de Hazen promedio da
    `(n − (n+1)/2 + 0,5)/n = 0,5` para cualquier `n` y cualquier patrón.

    **Por eso este test NO fija valores medidos.** La versión anterior
    fosilizaba cuatro promedios (56,72, 55,55, 56,27, 56,43) y el problema de
    un valor fósil no es que envejezca: es que **cuando falla no dice qué
    pasó** — si se rompió el cálculo o si creció la corrida. Acá no hay
    ambigüedad posible: si no da 50, el cálculo está roto.
    """

    @pytest.mark.parametrize("n", [1, 2, 3, 5, 8, 11, 18])
    def test_promedia_50_para_cualquier_tamano_de_categoria(self, n):
        marcas = [f"m{i}" for i in range(n)]
        rs = [r("c1", "chatgpt", **{m: (i + 1) * 10 for i, m in enumerate(marcas)})]
        f = ficha_categoria(rs, marcas, umbral=5.8)
        media = sum(x.percentil_en_categoria for x in f.values()) / len(f)
        assert media == pytest.approx(50.0, abs=1e-9), f"n={n}"

    def test_promedia_50_aunque_empaten_TODAS(self):
        """El caso extremo: un solo grupo con las n marcas."""
        marcas = [f"m{i}" for i in range(7)]
        rs = [r("c1", "chatgpt", **{m: 1 for m in marcas})]
        f = ficha_categoria(rs, marcas, umbral=100.0)
        assert len({x.posicion_categoria for x in f.values()}) == 1
        media = sum(x.percentil_en_categoria for x in f.values()) / len(f)
        assert media == pytest.approx(50.0, abs=1e-9)


class TestAliasDeprecado:
    """D38: los dos nombres conviven hasta el 2026-10-16."""

    def test_la_tabla_tiene_las_dos_columnas(self):
        nombres = {f["name"] for f in MARCA_SCHEMA}
        assert "percentil_en_categoria" in nombres
        assert "percentil_global" in nombres

    def test_el_alias_GRITA_en_su_descripcion_de_columna(self):
        """No alcanza con decirlo en el contrato: la gente lee el schema."""
        from segunlaia.scoring.ranking_bq import DESCRIPCIONES
        d = DESCRIPCIONES["percentil_global"]
        assert "DEPRECADO" in d
        assert "EL NOMBRE ES FALSO" in d
        assert "percentil_en_categoria" in d

    def test_la_fecha_de_corte_es_ABSOLUTA(self):
        """«Una versión» envejece igual que la prosa, y nadie sabe cuál
        versión es la suya cuando lee el schema."""
        from segunlaia.scoring.ranking_bq import DESCRIPCIONES
        assert "2026-10-16" in DESCRIPCIONES["percentil_global"]

    def test_el_nombre_nuevo_dice_que_es_dentro_de_la_categoria(self):
        from segunlaia.scoring.ranking_bq import DESCRIPCIONES
        d = DESCRIPCIONES["percentil_en_categoria"]
        assert "LA CATEGORÍA" in d and "no 427" in d
        assert "NO ES ORDEN DE VISIBILIDAD" in d


class TestElMergeNoDependeDelOrdenDeColumnas:
    """`INSERT ROW` mapea por POSICIÓN. Basta con que el orden de la tabla
    viva difiera del schema declarado —y difiere apenas alguien agrega una
    columna con `ALTER TABLE ADD COLUMN`, que la deja al final— para que el
    MERGE **entero** falle, incluida la rama que sí se usa.

    Pasó de verdad al entrar D38: el error fue «Value has type FLOAT64 which
    cannot be inserted into column respuestas», que no menciona ni la columna
    nueva ni el orden. Por eso la inserción lista las columnas explícitamente.
    """

    def test_no_usa_INSERT_ROW(self):
        sql = merge_sql("t", "s")
        assert "INSERT ROW" not in sql

    def test_lista_todas_las_columnas_en_la_insercion(self):
        sql = merge_sql("t", "s")
        cola = sql[sql.index("WHEN NOT MATCHED"):]
        for f in MARCA_SCHEMA:
            assert f["name"] in cola, f"falta {f['name']} en el INSERT"
            assert f"S.{f['name']}" in cola, f"falta S.{f['name']}"

    def test_columnas_y_valores_en_la_misma_cantidad(self):
        sql = merge_sql("t", "s")
        cola = sql[sql.index("WHEN NOT MATCHED"):]
        cols = cola[cola.index("(") + 1:cola.index(")")].split(",")
        vals = cola[cola.index("VALUES (") + 8:].rstrip().rstrip(")").split(",")
        assert len(cols) == len(vals) == len(MARCA_SCHEMA)


class TestElUpdateSeteaTodoLoQueCambia:
    """Una columna que el `UPDATE` del MERGE no setea **queda con su valor
    viejo, o NULL si es nueva** — y el job reporta éxito igual.

    Pasó de verdad al entrar D38: `percentil_en_categoria` quedó NULL en las
    1.708 filas mientras la salida del job decía «percentil medio 50.00»,
    porque el promedio se calcula en Python antes de escribir. El síntoma
    aparece recién al consultar la tabla.
    """

    #: Lo que NO puede cambiar sin cambiar la identidad de la fila.
    INMUTABLES = {"visibilidad_id", "run_id", "matcher_version",
                  "escenario_pesos", "formula_version", "brand_id",
                  "dimension", "dimensiones_del_indice"}

    def test_el_update_setea_toda_columna_mutable(self):
        sql = merge_sql("t", "s")
        bloque = sql[sql.index("WHEN MATCHED"):sql.index("WHEN NOT MATCHED")]
        faltan = [f["name"] for f in MARCA_SCHEMA
                  if f["name"] not in self.INMUTABLES
                  and f"{f['name']} = S.{f['name']}" not in bloque]
        assert not faltan, (
            f"el UPDATE no setea {faltan}: esas columnas se quedarían con su "
            f"valor viejo y el job reportaría éxito")

    def test_no_setea_la_identidad(self):
        """Tocar `visibilidad_id` en el UPDATE rompería la correspondencia
        entre la fila y su propio hash."""
        bloque = merge_sql("t", "s")
        bloque = bloque[bloque.index("WHEN MATCHED"):bloque.index("WHEN NOT MATCHED")]
        assert "visibilidad_id = S." not in bloque

    def test_las_inmutables_existen_en_el_schema(self):
        """Si alguien renombra una columna inmutable, este test avisa antes
        de que la lista de arriba deje de proteger nada."""
        nombres = {f["name"] for f in MARCA_SCHEMA}
        assert self.INMUTABLES <= nombres


