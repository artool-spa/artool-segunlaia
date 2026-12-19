"""El subconjunto de la ejecución de humo (`data/humo/`) es una copia exacta de
entradas del universo: si una marca o categoría cambia en el universo y no aquí,
el humo dejaría de probar las mismas preguntas que la captura."""
from pathlib import Path

import yaml

DATA = Path(__file__).resolve().parents[1] / "data"


def _por_id(ruta, lista, clave):
    return {x[clave]: x for x in yaml.safe_load((DATA / ruta).read_text())[lista]}


def test_marcas_del_humo_son_las_del_universo():
    humo = _por_id("humo/brands.humo.yaml", "brands", "brand_id")
    universo = _por_id("brands.alpha.yaml", "brands", "brand_id")
    assert humo and all(universo[k] == v for k, v in humo.items())


def test_categorias_del_humo_son_las_del_universo():
    humo = _por_id("humo/categories.humo.yaml", "categories", "category_id")
    universo = _por_id("categories.alpha.yaml", "categories", "category_id")
    assert humo and all(universo[k] == v for k, v in humo.items())
