"""La instantánea del universo: se congela, se verifica y reproduce el
universo de los YAML (docs/diseno-maestro-marcas.md §3).

La propiedad central: un universo congelado y vuelto a cargar es el MISMO
universo (mismas `Brand`, mismas `Category`, misma huella), y cualquier
cambio en lo guardado se detecta al cargar en vez de servirse o medirse.
"""
from __future__ import annotations

import copy
from pathlib import Path

import pytest

from segunlaia.config import load_alpha_brands, load_alpha_categories
from segunlaia.maestro import Instantanea, InstantaneaAlterada
from segunlaia.maestro.instantanea import es_id_de_instantanea, json_canonico
from segunlaia.universo_version import huella_universo

DATA = Path(__file__).resolve().parents[2] / "data"


@pytest.fixture(scope="module")
def universo():
    cats = load_alpha_categories(DATA / "categories.alpha.yaml")
    return load_alpha_brands(DATA / "brands.alpha.yaml", cats), cats


@pytest.fixture(scope="module")
def inst(universo):
    return Instantanea.desde_universo(*universo, metadatos={"etiqueta": "t"})


def test_reconstruye_exactamente_el_universo_de_los_yaml(universo, inst):
    marcas, cats = universo
    assert list(inst.marcas) == marcas, (
        "las marcas de la instantánea tienen que ser las mismas Brand, en el "
        "mismo orden: si no, la generación mediría otro universo")
    assert list(inst.categorias) == cats
    assert inst.huella == huella_universo(marcas)


def test_la_huella_es_la_del_arbol(inst):
    # La misma que fija tests/test_multicategoria_madre.py::HUELLA_VIGENTE:
    # congelar no mueve la huella que viaja en matcher_version.
    from tests.test_multicategoria_madre import HUELLA_VIGENTE
    assert inst.huella == HUELLA_VIGENTE


def test_ida_y_vuelta_por_el_documento(universo, inst):
    otra = Instantanea.desde_documento(inst.a_documento(), id_esperado=inst.id)
    assert (otra.id, otra.contenido_sha, otra.huella) == (
        inst.id, inst.contenido_sha, inst.huella)
    assert list(otra.marcas) == universo[0]
    assert list(otra.categorias) == universo[1]
    assert dict(otra.metadatos) == {"etiqueta": "t"}


def test_el_id_es_el_prefijo_del_sha(inst):
    assert es_id_de_instantanea(inst.id)
    assert inst.id == "i-" + inst.contenido_sha[:12]


def test_los_metadatos_no_mueven_el_id(universo, inst):
    otra = Instantanea.desde_universo(*universo, metadatos={"etiqueta": "x",
                                                            "congelada_por": "a"})
    assert otra.id == inst.id


def test_el_orden_de_las_claves_no_mueve_el_hash(inst):
    doc = inst.a_documento()
    doc["marcas"] = [dict(reversed(list(f.items()))) for f in doc["marcas"]]
    assert Instantanea.desde_documento(doc).id == inst.id


def test_el_orden_de_las_marcas_es_contenido(inst):
    m = list(inst.filas_marcas)
    m[0], m[1] = m[1], m[0]
    otra = Instantanea.desde_filas(m, inst.filas_categorias)
    assert otra.id != inst.id
    assert otra.huella == inst.huella, (
        "el orden no es semántico para el matcher: la huella no cambia, "
        "el id sí")


def test_el_orden_de_las_categorias_de_una_marca_es_contenido(inst):
    # El árbol no tiene hoy una marca con dos categorías preguntables: se
    # arma una (la misma marca, con [x, y] y con [y, x]).
    preg = [c.category_id for c in inst.categorias if c.preguntable]
    m = [dict(f) for f in inst.filas_marcas]
    i = next(k for k, f in enumerate(m) if f["category_ids"] == [preg[0]])
    m[i]["category_ids"] = [preg[0], preg[1]]
    xy = Instantanea.desde_filas(m, inst.filas_categorias)
    m[i]["category_ids"] = [preg[1], preg[0]]
    yx = Instantanea.desde_filas(m, inst.filas_categorias)
    assert xy.id != yx.id
    assert (xy.marcas[i].category_id, yx.marcas[i].category_id) == (
        preg[0], preg[1]), (
        "la categoría principal es la primera preguntable: el orden importa")


def test_una_categoria_que_solo_cambia_gramatica_comparte_huella(inst):
    c = [dict(f) for f in inst.filas_categorias]
    j = next(k for k, f in enumerate(c) if f.get("especial") is None)
    c[j]["phrase_plural_simple"] = c[j]["phrase_plural_simple"] + " x"
    otra = Instantanea.desde_filas(inst.filas_marcas, c)
    assert otra.id != inst.id and otra.huella == inst.huella


def _alterado(inst, f):
    doc = copy.deepcopy(inst.a_documento())
    f(doc)
    return doc


@pytest.mark.parametrize("como", [
    "alias", "nombre", "madre", "categoria", "gramatica", "id", "sha", "huella",
])
def test_cualquier_alteracion_se_detecta(inst, como):
    def alias(d): d["marcas"][0]["aliases"].append("Otro alias")
    def nombre(d): d["marcas"][0]["name"] += " S.A."
    def madre(d):
        f = next(x for x in d["marcas"] if x["marca_madre"])
        f["marca_madre"] = None
    def categoria(d): d["marcas"][0]["riesgo_matching"] = "alto"
    def gramatica(d):
        f = next(x for x in d["categorias"] if x.get("especial") is None)
        f["regulador"] = "otro regulador"
    def id_(d): d["id"] = "i-" + "0" * 12
    def sha(d): d["contenido_sha"] = "0" * 64
    def huella(d): d["huella"] = "u-000000000000"
    f = {"alias": alias, "nombre": nombre, "madre": madre,
         "categoria": categoria, "gramatica": gramatica, "id": id_,
         "sha": sha, "huella": huella}[como]
    with pytest.raises(InstantaneaAlterada, match="no se verifica"):
        Instantanea.desde_documento(_alterado(inst, f), id_esperado=inst.id)


def test_contenido_valido_con_otro_id_pedido_no_se_acepta(universo, inst):
    with pytest.raises(InstantaneaAlterada, match="id pedido"):
        Instantanea.desde_documento(inst.a_documento(),
                                    id_esperado="i-" + "a" * 12)


def test_filas_que_no_pasan_las_validaciones_se_rechazan(inst):
    m = [dict(f) for f in inst.filas_marcas]
    m[0]["marca_madre"] = m[0]["brand_id"]   # su propia madre
    with pytest.raises(InstantaneaAlterada, match="validaciones"):
        Instantanea.desde_filas(m, inst.filas_categorias)


def test_formato_desconocido_se_rechaza(inst):
    doc = inst.a_documento()
    doc["formato"] = 2
    with pytest.raises(InstantaneaAlterada, match="formato"):
        Instantanea.desde_documento(doc)


def test_falta_un_campo_se_rechaza(inst):
    doc = inst.a_documento()
    del doc["huella"]
    with pytest.raises(InstantaneaAlterada, match="faltan"):
        Instantanea.desde_documento(doc)


def test_el_json_canonico_es_estable():
    a = json_canonico([{"b": 1, "a": "ñ"}], [])
    assert a == '{"categorias":[],"formato":1,"marcas":[{"a":"ñ","b":1}]}'


def test_grupo_viaja_solo_si_existe(inst):
    con = [f for f in inst.filas_marcas if "grupo" in f]
    assert con and all(f["grupo"] is not None for f in con)
    sin = [b for b in inst.marcas if b.grupo is None]
    assert all("grupo" not in f for f, b in zip(inst.filas_marcas, inst.marcas)
               if b.grupo is None) and sin


def test_no_se_congela_lo_que_no_se_reconstruye(universo):
    # Una Brand armada a mano con «Grupos o Holdings» como principal y otra
    # categoría preguntable detrás: al reparsear, el cargador pone primero la
    # preguntable. La instantánea no reproduciría lo que se quiso congelar.
    import dataclasses
    marcas, cats = universo
    preg = next(c.category_id for c in cats if c.preguntable)
    i = next(k for k, b in enumerate(marcas)
             if b.category_ids == ("grupos-holdings",))
    torcida = dataclasses.replace(marcas[i], category_id="grupos-holdings",
                                  categorias_extra=(preg,))
    otras = marcas[:i] + [torcida] + marcas[i + 1:]
    with pytest.raises(InstantaneaAlterada, match="no reconstruyen"):
        Instantanea.desde_universo(otras, cats)
