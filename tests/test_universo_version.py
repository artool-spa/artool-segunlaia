"""La huella del universo distingue lo que el matcher ve de lo que no.

Lo que estos tests defienden NO es el valor de hoy —eso cambia cada vez que
el universo cambia legítimamente, que es el punto— sino las dos propiedades
que lo hacen confiable: que se mueva con todo lo semántico, y que NO se mueva
con lo cosmético. Un hash del archivo crudo pasa la primera y falla la
segunda; un hash de dos campos pasa la segunda y falla la primera.
"""
from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from segunlaia import config as cfg
from segunlaia.universo_version import (
    CAMPOS_SEMANTICOS, describir_universo, huella_universo)

YAML = Path("data/brands.alpha.yaml")


@pytest.fixture(scope="module")
def brands():
    return cfg.load_alpha_brands(YAML)


def test_el_universo_real_tiene_huella(brands):
    h = huella_universo(brands)
    assert h.startswith("u-") and len(h) == 14


# --- lo cosmético NO la mueve: si no, repoblar 140.000 filas por reformatear ---

def test_reordenar_las_marcas_no_cambia_la_huella(brands):
    assert huella_universo(list(reversed(brands))) == huella_universo(brands)


def test_reordenar_los_alias_de_una_marca_no_cambia_la_huella(brands):
    """El matcher los ordena por largo en runtime, así que el orden del YAML
    no es información."""
    tocada = next(b for b in brands if len(b.aliases or []) > 1)
    otras = [b for b in brands if b is not tocada]
    volteada = dataclasses.replace(tocada, aliases=list(reversed(tocada.aliases)))
    assert huella_universo(otras + [volteada]) == huella_universo(brands)


@pytest.mark.parametrize("campo,valor", [("segmento", "B2B"), ("grupo", "Otro")])
def test_la_metadata_de_reporte_no_mueve_la_huella(brands, campo, valor):
    """`segmento` y `grupo` cambian por razones de reporte. Si movieran la
    huella, cada ajuste de taxonomía obligaría a repoblar `menciones`."""
    tocada = brands[0]
    otras = [b for b in brands if b is not tocada]
    cambiada = dataclasses.replace(tocada, **{campo: valor})
    assert huella_universo(otras + [cambiada]) == huella_universo(brands)


# --- lo semántico SÍ la mueve: si no, la tabla mezcla inventarios en silencio ---

def test_agregar_un_alias_cambia_la_huella(brands):
    """El caso que motivó todo esto: D33 agregó 53 alias y `alias-v4` siguió
    llamándose igual."""
    tocada = brands[0]
    otras = [b for b in brands if b is not tocada]
    con_alias = dataclasses.replace(
        tocada, aliases=list(tocada.aliases or []) + ["Un Alias Nuevo"])
    assert huella_universo(otras + [con_alias]) != huella_universo(brands)


def test_quitar_un_alias_cambia_la_huella(brands):
    """Simétrico, y es un caso real: «Coca-Cola Andina» se RETIRÓ."""
    tocada = next(b for b in brands if b.aliases)
    otras = [b for b in brands if b is not tocada]
    sin_uno = dataclasses.replace(tocada, aliases=list(tocada.aliases)[1:])
    assert huella_universo(otras + [sin_uno]) != huella_universo(brands)


def test_mover_una_marca_de_categoria_cambia_la_huella(brands):
    """Visibilidad solo cuenta marcas de la categoría de la respuesta: la FK
    cambia el conteo aunque no toque un solo alias."""
    tocada = brands[0]
    otra_cat = next(b.category_id for b in brands
                    if b.category_id != tocada.category_id)
    otras = [b for b in brands if b is not tocada]
    movida = dataclasses.replace(tocada, category_id=otra_cat)
    assert huella_universo(otras + [movida]) != huella_universo(brands)


def test_todo_campo_declarado_semantico_mueve_la_huella(brands):
    """LA PRUEBA DE QUE LA LISTA NO MIENTE.

    `CAMPOS_SEMANTICOS` documenta qué entra en la huella. Si alguien agrega
    un campo a esa tupla pero no a `_canonico`, el módulo queda diciendo que
    cubre algo que no cubre — y el próximo cambio de ese campo pasa sin
    rótulo nuevo, que es exactamente el defecto que esto arregla.
    """
    base = huella_universo(brands)
    tocada, otras = brands[0], [b for b in brands if b is not brands[0]]
    for campo in CAMPOS_SEMANTICOS:
        actual = getattr(tocada, campo)
        if campo == "aliases":
            nuevo = list(actual or []) + ["centinela"]
        elif campo == "category_id":
            nuevo = next(b.category_id for b in brands
                         if b.category_id != actual)
        elif campo == "categorias_extra":
            nuevo = (*actual, "categoria-centinela")
        elif campo == "marca_madre":
            nuevo = brands[1].brand_id
        else:
            nuevo = f"{actual}-centinela"
        mutada = dataclasses.replace(tocada, **{campo: nuevo})
        assert huella_universo(otras + [mutada]) != base, (
            f"{campo} está declarado semántico pero no entra en la huella")


def test_describir_trae_con_que_se_calculo(brands):
    """Un hash suelto en un log no se puede auditar."""
    d = describir_universo(brands)
    assert d["universo_version"] == huella_universo(brands)
    assert d["marcas"] == len(brands)
    assert d["alias"] == sum(len(b.aliases or []) for b in brands)


def test_comentarios_y_formato_del_archivo_no_mueven_la_huella(tmp_path, brands):
    """«Contenido, no bytes», probado a nivel de archivo.

    Un hash del YAML crudo pasaría todos los tests de arriba y fallaría este
    — y obligaría a repoblar 140.000 filas por agregar un comentario.
    """
    crudo = YAML.read_text(encoding="utf-8")
    tocado = "# un comentario nuevo, que no le dice nada al matcher\n" + crudo
    tocado = tocado.replace('    segmento: B2C\n', '    segmento:   B2C\n', 1)
    copia = tmp_path / "brands.alpha.yaml"
    copia.write_text(tocado, encoding="utf-8")

    assert tocado != crudo, "la mutación del archivo no se aplicó"
    assert huella_universo(cfg.load_alpha_brands(copia)) == huella_universo(brands)
