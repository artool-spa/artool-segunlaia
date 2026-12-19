"""`rec-f3`: D3 con la lista de categorías fuera de la huella. Agregar una
categoría juzgada agrega filas y no cambia el rótulo. Sin red."""
from __future__ import annotations

import pytest

from segunlaia.scoring import formula as F
from segunlaia.scoring import recomendacion_juez as RJ
from scripts import dimension_alpha as DA
from scripts import recomendacion_jueces as J

DOCE = ("afp", "alimentos", "banca", "carnes-avicola", "clinicas",
        "farmacias", "lacteos", "mineria", "seguros", "supermercados",
        "telecomunicaciones", "tiendas-departamento")


def test_rec_f3_es_rec_f2_sin_categorias_en_la_huella():
    f3, f2 = F.rec_f3("D"), F.rec_f2("D")
    assert f3.version.startswith("rec-f3+f-")
    assert f3.regla_etiqueta.categorias == ()
    assert '"categorias"' not in f3.canonico()
    assert f3.regla_puesto == f2.regla_puesto
    from dataclasses import replace
    assert replace(f3, nombre="rec-f2",
                   regla_etiqueta=f2.regla_etiqueta) == f2


def test_las_publicadas_conservan_su_huella():
    assert F.rec_f1("D").version == "rec-f1+f-2fd48eb19d5e"
    assert F.rec_f2("D").version == "rec-f2+f-2007cfa1fabd"
    assert F.rec_f2("D").regla_etiqueta.categorias == DOCE


def test_de_dimension_calcula_rec_f5_que_es_rec_f4_con_rango_medio():
    from dataclasses import replace
    assert F.de_dimension("recomendacion_espontanea").nombre == "rec-f7"
    assert replace(F.rec_f5(), nombre="rec-f4", regla_empate=None,
                   nota=F.rec_f4().nota) == F.rec_f4()


def test_las_categorias_juzgadas_son_todos_los_rubros_puntuables():
    """Los 59 rubros de la batería v2 (55 en la v1: combustibles-gas y
    fintech-pagos se separaron en dos cada uno; 57 hasta que energía
    eléctrica se separó en tres, 2026-12-03)."""
    from segunlaia.scoring import categorias as CAT
    brands, cats = CAT.cargar_universo(DA.DATA_DIR)
    assert set(RJ.CATEGORIAS) == set(CAT.marcas_por_categoria(brands, cats))
    assert len(RJ.CATEGORIAS) == 59
    assert set(DOCE) | {"universidades"} <= set(RJ.CATEGORIAS)
    assert list(RJ.CATEGORIAS) == sorted(RJ.CATEGORIAS)
    assert RJ.CATEGORIAS_REC_F1 == DOCE


def test_agregar_una_categoria_no_mueve_el_rotulo(monkeypatch):
    antes = F.rec_f3("D").version
    datos = {c: [c] for c in RJ.CATEGORIAS + ("otra",)}
    assert set(DA.alcance(datos, F.rec_f3())) == set(RJ.CATEGORIAS)
    monkeypatch.setattr(RJ, "CATEGORIAS", RJ.CATEGORIAS + ("otra",))
    assert F.rec_f3("D").version == antes
    assert "otra" in DA.alcance(datos, F.rec_f3())


def test_rec_f2_sigue_con_sus_doce():
    datos = {c: [c] for c in RJ.CATEGORIAS}
    assert set(DA.alcance(datos, F.rec_f2())) == set(DOCE)


def test_regla_sin_categorias_solo_en_la_huella():
    with pytest.raises(F.ErrorFormula):
        F.ReglaEtiqueta(signos=(("neutra", 0),), dominios=(("1.2", ("neutra",)),),
                        excluidas=(), posicion="misma_etiqueta",
                        combinacion="promedio_simple",
                        categorias=("b", "a"), fuente="x")


def test_el_despacho_acota_por_categorias(monkeypatch):
    capturado = {}

    class Cliente:
        def query(self, sql, job_config=None):
            capturado.update({p.name: p for p in job_config.query_parameters})
            return type("J", (), {"result": lambda self: []})()

    J.traer(Cliente(), "run", "mv", ("universidades",))
    assert capturado["categorias"].values == ["universidades"]
    J.traer(Cliente(), "run", "mv")
    assert capturado["categorias"].values == list(RJ.CATEGORIAS)


@pytest.mark.servicio_real
def test_el_despacho_rechaza_una_categoria_que_no_existe():
    with pytest.raises(SystemExit):
        J.main(["--matcher-version", "mv", "--categorias", "no-existe"])
