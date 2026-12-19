"""Tests de las dos tablas de D54. **Las tablas no existen todavía**: esto
fija la identidad, el grano y el DDL propuesto antes de crear nada.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

import pytest

from segunlaia.scoring import dimensiones as DIM
from segunlaia.scoring import indice_bq as I
from segunlaia.scoring.formula import VIGENTE as FORMULA, vis_f1, vis_f2
from segunlaia.scoring.ranking import ficha_categoria
from segunlaia.scoring.visibilidad import Respuesta

SUPERFICIES = ["chatgpt", "gemini", "claude", "copilot", "perplexity",
               "google_ai_mode"]


def clave(**kw):
    base = dict(run_id="alpha-v1-20260919", matcher_version="alias-v2",
                formula=FORMULA, dimension="visibilidad", brand_id="colun",
                category_id="lacteos", confianza="90")
    return I.Clave(**{**base, **kw})


@pytest.fixture
def ficha():
    rs = [Respuesta(f"r{i}", p, {"colun": 10, "b": 50, "c": 2000})
          for i, p in enumerate(SUPERFICIES)]
    f = ficha_categoria(rs, ["colun", "b", "c"], 5.8)["colun"]
    return dataclasses.replace(f, category_id="lacteos")


class TestLaIdentidadCubreElGranoCompleto:
    def test_las_siete_partes_cambian_el_id(self):
        base = clave().dimension_id
        assert clave(run_id="otra").dimension_id != base
        assert clave(matcher_version="alias-v4").dimension_id != base
        assert clave(formula=vis_f2("C")).dimension_id != base   # escenario
        assert clave(formula=vis_f1()).dimension_id != base      # fórmula
        assert clave(dimension="confiabilidad").dimension_id != base
        assert clave(brand_id="otra").dimension_id != base
        assert clave(category_id="alimentos").dimension_id != base
        assert len(base) == 64

    def test_la_misma_marca_en_DOS_categorias_son_dos_filas(self):
        """D42: Colun compite en lácteos y en alimentos y no le va igual. Con
        la categoría de atributo, una de las dos se perdía."""
        a = clave(category_id="lacteos").dimension_id
        b = clave(category_id="alimentos").dimension_id
        assert a != b

    def test_NO_acepta_la_formula_como_string(self):
        with pytest.raises(I.ErrorIndice, match="Formula"):
            clave(formula="vis-f2+f-ac306ef73522")

    def test_una_dimension_inventada_no_se_puede_rotular(self):
        """`dimension` entra al hash: un typo crearía una familia de filas
        fantasma que ninguna consulta encuentra y ninguna invariante cuenta."""
        with pytest.raises(DIM.ErrorDimensiones):
            clave(dimension="vissibilidad")

    def test_el_separador_no_se_puede_inyectar(self):
        """Sin esta guarda, ('a|b', 'c') y ('a', 'b|c') colisionan."""
        with pytest.raises(I.ErrorIndice, match=r"'\|'"):
            clave(brand_id="a|b")

    def test_clave_incompleta_levanta(self):
        with pytest.raises(I.ErrorIndice, match="category_id"):
            clave(category_id="")


class TestLaFilaNoPuedeContradecirSuClave:
    def test_brand_id_distinto_levanta(self, ficha):
        with pytest.raises(I.ErrorIndice, match="colun"):
            I.fila_comparable(ficha, clave(brand_id="otra"), nombre="X",
                              calculado_at=dt.datetime.now(dt.timezone.utc))

    def test_category_id_distinto_levanta(self, ficha):
        with pytest.raises(I.ErrorIndice, match="alimentos"):
            I.fila_comparable(ficha, clave(category_id="alimentos"),
                              nombre="X",
                              calculado_at=dt.datetime.now(dt.timezone.utc))


class TestElRepartoEntreLasDosTablas:
    def test_lo_comparable_NO_trae_lo_propio_de_LA_ANATOMIA(self):
        """`presencia_efectiva` y `prominencia` sólo existen en las
        dimensiones medidas por quién aparece; ponerlas en la comparable
        obligaría a D4–D7 a llevarlas en NULL.

        `umbral_empate_categoria` SÍ está en la comparable, y es un cambio a
        propósito: no es propio de una anatomía, es la vara con la que se
        rankeó, y sin ella `posicion_categoria` no se puede interpretar desde
        la tabla que la trae."""
        campos = {f["name"] for f in I.COMPARABLE_SCHEMA}
        for propio in ("presencia", "presencia_efectiva", "prominencia"):
            assert propio not in campos, (
                f"{propio} es propio de una anatomía y rompe la comparabilidad")
        assert {"umbral_empate_categoria", "confianza_umbral"} <= campos

    def test_el_detalle_NO_duplica_ninguna_METRICA_de_la_comparable(self):
        """`superficies` y `superficies.plataforma` están en las dos porque
        son la JUNTA, no una métrica. Lo que no puede repetirse es un número:
        dos copias de un puntaje divergen y nadie sabe cuál manda."""
        JUNTA = {"dimension_id", "superficies", "superficies.plataforma"}

        def hojas(campos, pre=""):
            out = set()
            for f in campos:
                out.add(pre + f["name"])
                if f["type"] == "RECORD":
                    out |= hojas(f["fields"], pre + f["name"] + ".")
            return out
        comun = hojas(I.COMPARABLE_SCHEMA) & hojas(I.DETALLE_SCHEMA)
        assert comun == JUNTA, f"métrica duplicada: {sorted(comun - JUNTA)}"

    def test_las_dos_se_unen_por_dimension_id(self, ficha):
        k = clave()
        c = I.fila_comparable(ficha, k, nombre="Colun",
                              calculado_at=dt.datetime.now(dt.timezone.utc))
        d = I.fila_detalle(ficha, k)
        assert c["dimension_id"] == d["dimension_id"] == k.dimension_id

    def test_sensibilidad_alta_se_puede_RECALCULAR_desde_la_comparable(self):
        """Era la deuda: la bandera vivía en el detalle porque dependía del
        umbral, y el umbral vivía allá. Con `umbral_empate_categoria` y
        `factor_sensibilidad` en la comparable, los TRES términos viajan en
        la misma fila y quien quiera otro corte lo recalcula sin repoblar."""
        comp = {f["name"] for f in I.COMPARABLE_SCHEMA}
        assert {"sensibilidad_pesos", "sensibilidad_alta",
                "umbral_empate_categoria", "factor_sensibilidad"} <= comp
        det = {f["name"] for f in I.DETALLE_SCHEMA}
        assert "sensibilidad_alta" not in det, "no se duplica"
        assert "umbral_empate_categoria" not in det


class TestLaFilaCUBRE_EXACTAMENTE_elSchema:
    """**Encontrado por mutación.** Sacar `confianza_umbral` de
    `Clave.columnas()` no ponía nada rojo: el schema seguía declarándola
    REQUIRED y la fila ya no la traía. El error habría aparecido recién en el
    `load`, contra una tabla ya creada y con la mitad del lote adentro."""

    @pytest.mark.parametrize("cual", ["comparable", "detalle"])
    def test_ninguna_columna_del_schema_falta_en_la_fila(self, ficha, cual):
        k = clave()
        if cual == "comparable":
            fila = I.fila_comparable(ficha, k, nombre="Colun",
                                     calculado_at=dt.datetime(2026, 10, 2,
                                                              tzinfo=dt.timezone.utc))
            schema = I.COMPARABLE_SCHEMA
        else:
            fila = I.fila_detalle(ficha, k)
            schema = I.DETALLE_SCHEMA
        declaradas = {f["name"] for f in schema}
        assert set(fila) == declaradas, (
            f"faltan {sorted(declaradas - set(fila))}, "
            f"sobran {sorted(set(fila) - declaradas)}")
        for f in schema:
            if f["mode"] == "REQUIRED":
                assert fila[f["name"]] is not None, f["name"]

    def test_los_sub_campos_REQUIRED_de_superficies_tampoco_faltan(self, ficha):
        k = clave()
        for fila, schema in (
                (I.fila_comparable(ficha, k, nombre="Colun",
                                   calculado_at=dt.datetime(2026, 10, 2,
                                                            tzinfo=dt.timezone.utc)),
                 I.COMPARABLE_SCHEMA),
                (I.fila_detalle(ficha, k), I.DETALLE_SCHEMA)):
            sub = next(f for f in schema if f["name"] == "superficies")
            for s in fila["superficies"]:
                assert set(s) == {g["name"] for g in sub["fields"]}
                for g in sub["fields"]:
                    if g["mode"] == "REQUIRED":
                        assert s[g["name"]] is not None, g["name"]


class TestElSchemaSeDescribeASiMismo:
    def test_toda_columna_tiene_descripcion(self):
        def recorrer(campos):
            for f in campos:
                assert f.get("description", "").strip(), f["name"]
                if f["type"] == "RECORD":
                    recorrer(f["fields"])
        recorrer(I.schema_comparable())
        recorrer(I.schema_detalle())

    def test_la_trampa_de_contar_esta_EN_EL_SCHEMA(self):
        """«La gente lee el schema.» Una advertencia que vive solo en el .md
        no existe para quien hace un DESCRIBE."""
        d = {f["name"]: f["description"] for f in I.schema_comparable()}
        assert "CUENTA DOBLE" in d["category_id"]
        assert "COUNT(DISTINCT brand_id)" in d["category_id"]
        assert "CLAVE Y NO ATRIBUTO" in d["category_id"]

    def test_el_puntaje_avisa_que_se_repite_en_las_de_marca(self):
        d = {f["name"]: f["description"] for f in I.schema_comparable()}
        assert "SE REPITE" in d["puntaje"]

    def test_el_percentil_NO_se_llama_percentil_global(self):
        """Revivir el nombre deprecado en una tabla nueva sería repetir en
        limpio el defecto que está en baja por falso."""
        campos = {f["name"] for f in I.COMPARABLE_SCHEMA}
        assert "percentil_global" not in campos
        assert "percentil_en_categoria" in campos

    def test_la_zona_trae_su_MOTIVO_y_no_solo_la_etiqueta(self):
        d = {f["name"]: f["description"] for f in I.schema_comparable()}
        assert "ADVERSO" in d["zona"]
        assert I.VISTA_PUBLICA in d["zona"]


class TestLaVistaPublicaSeDefinePorElAtributo:
    def test_filtra_por_zona_y_NO_enumera_dimensiones(self):
        sql = I.ddl_vista_publica("p", "d")
        assert "WHERE zona = 'publica'" in sql
        for dim in DIM.DIMENSIONES:
            assert f"'{dim.clave}'" not in sql, (
                f"la vista nombra {dim.clave}: si una dimensión cambia de "
                f"zona hay que acordarse de editar la vista")
        assert "dimension IN" not in sql

    def test_se_nombra_por_lo_que_contiene_y_no_por_cuantas_son(self):
        assert I.VISTA_PUBLICA == "dimension_marca_publica"
        for n in ("cinco", "5", "siete", "7"):
            assert n not in I.VISTA_PUBLICA

    def test_no_filtra_columnas(self):
        """Una lista de columnas sería una copia más del schema."""
        assert "SELECT *" in I.ddl_vista_publica("p", "d")


class TestElDdlDiceCualEsLaClave:
    def test_el_grano_viaja_en_la_descripcion_de_la_tabla(self):
        sql = I.ddl_comparable("p", "d")
        assert "GRANO:" in sql
        assert "LA CATEGORIA ES CLAVE, NO ATRIBUTO" in sql
        assert "15 filas donde el modelo viejo tenia 1" in sql

    def test_agrupa_y_no_particiona(self):
        sql = I.ddl_comparable("p", "d")
        assert "CLUSTER BY run_id, dimension, category_id" in sql
        assert "PARTITION BY" not in sql

    def test_el_detalle_dice_por_donde_se_une(self):
        assert "dimension_id" in I.ddl_detalle("p", "d")
        assert "GRANO:" in I.ddl_detalle("p", "d")

    def test_una_descripcion_con_comillas_triples_se_rechaza(self):
        """Antes que escapar: una descripción que necesita escapes es una que
        alguien va a leer mal en la consola."""
        with pytest.raises(I.ErrorIndice, match="comillas triples"):
            I._lit("una " + "'''" + " adentro")
