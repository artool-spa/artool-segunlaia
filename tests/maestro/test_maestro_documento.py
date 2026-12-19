"""Documentos del maestro ↔ filas de la instantánea
(docs/diseno-maestro-marcas.md §2). Lo que es solo presentación o auditoría
no llega a la instantánea; lo retirado no está en el universo."""
from __future__ import annotations

from pathlib import Path

import pytest

from segunlaia.config import load_alpha_brands, load_alpha_categories
from segunlaia.maestro import Instantanea
from segunlaia.maestro.documento import (
    DocumentoInvalido,
    documento_de_categoria,
    documento_de_marca,
    filas_del_maestro,
)

DATA = Path(__file__).resolve().parents[2] / "data"


@pytest.fixture(scope="module")
def universo():
    cats = load_alpha_categories(DATA / "categories.alpha.yaml")
    return load_alpha_brands(DATA / "brands.alpha.yaml", cats), cats


@pytest.fixture(scope="module")
def docs(universo):
    marcas, cats = universo
    return ([documento_de_marca(b) for b in marcas],
            [documento_de_categoria(c, i) for i, c in enumerate(cats)])


def test_el_maestro_sembrado_reproduce_la_huella_y_las_marcas(universo, docs):
    marcas, cats = universo
    fm, fc = filas_del_maestro(*docs)
    inst = Instantanea.desde_filas(fm, fc)
    assert inst.huella == Instantanea.desde_universo(marcas, cats).huella
    por_id = {b.brand_id: b for b in marcas}
    for b in inst.marcas:
        o = por_id[b.brand_id]
        assert (b.name, b.aliases, b.category_ids, b.marca_madre,
                b.riesgo_matching, b.segmento) == (
            o.name, o.aliases, o.category_ids, o.marca_madre,
            o.riesgo_matching, o.segmento), b.brand_id
    assert list(inst.categorias) == cats


def test_grupo_no_se_migra(docs):
    assert all("grupo" not in d for d in docs[0])


def test_nombre_visible_y_auditoria_no_llegan_a_la_instantanea(docs):
    ms, cs = [dict(d) for d in docs[0]], docs[1]
    base = Instantanea.desde_filas(*filas_del_maestro(ms, cs))
    ms[0].update(nombre_visible="Otro nombre", revision=9,
                 cambiado_por="a@ejemplo.org", cambiado_en="2026-11-02T00:00:00Z")
    otra = Instantanea.desde_filas(*filas_del_maestro(ms, cs))
    assert otra.id == base.id, (
        "nombre_visible es solo presentación y la auditoría no es contenido: "
        "no pueden cambiar la instantánea")


def test_lo_retirado_no_esta_en_el_universo(docs):
    ms = [dict(d) for d in docs[0]]
    hoja = next(d for d in ms if not any(x["marca_madre"] == d["brand_id"]
                                        for x in ms))
    hoja["estado"] = "retirada"
    fm, _ = filas_del_maestro(ms, docs[1])
    assert hoja["brand_id"] not in {f["brand_id"] for f in fm}
    assert len(fm) == len(ms) - 1


def test_orden_marcas_por_id_y_categorias_por_orden(docs):
    ms = list(reversed(docs[0]))
    cs = list(reversed(docs[1]))
    fm, fc = filas_del_maestro(ms, cs)
    assert [f["brand_id"] for f in fm] == sorted(f["brand_id"] for f in fm)
    assert [f["category_id"] for f in fc] == [d["category_id"] for d in docs[1]]


def test_estado_desconocido_se_rechaza(docs):
    ms = [dict(d) for d in docs[0]]
    ms[0]["estado"] = "borrada"
    with pytest.raises(DocumentoInvalido, match="estado desconocido"):
        filas_del_maestro(ms, docs[1])


def test_campo_faltante_se_rechaza(docs):
    ms = [dict(d) for d in docs[0]]
    del ms[0]["aliases"]
    with pytest.raises(DocumentoInvalido, match="faltan campos"):
        filas_del_maestro(ms, docs[1])


def test_categoria_sin_orden_se_rechaza(docs):
    cs = [dict(d) for d in docs[1]]
    cs[0]["orden"] = None
    with pytest.raises(DocumentoInvalido, match="orden"):
        filas_del_maestro(docs[0], cs)
