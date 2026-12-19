"""El párrafo «Universo:» de docs/ARQUITECTURA.md declara cifras; los YAML
de `data/` son la fuente. Si divergen, el documento quedó atrás."""
import re
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parent.parent
DOC = (RAIZ / "docs" / "ARQUITECTURA.md").read_text(encoding="utf-8")


def _yaml(nombre):
    return yaml.safe_load((RAIZ / "data" / nombre).read_text(encoding="utf-8"))


def _parrafo_universo() -> str:
    m = re.search(r"^Universo:.*$", DOC, re.M)
    assert m, "docs/ARQUITECTURA.md no tiene un párrafo «Universo:»"
    return m.group(0)


def _cifra(patron: str) -> int:
    m = re.search(patron, _parrafo_universo())
    assert m, f"el párrafo «Universo:» no declara {patron!r}"
    return int(m.group(1).replace(".", ""))


def es_madre(marca: dict) -> bool:
    """Madre: todas sus categorías son «Grupos o Holdings». Una marca declara
    `category_id` (una) o `category_ids` (varias); sin ninguna no es madre."""
    cats = [marca["category_id"]] if marca.get("category_id") else marca.get("category_ids", [])
    return bool(cats) and all(c == "grupos-holdings" for c in cats)


def test_marca_con_solo_category_ids_no_es_madre():
    multicategoria = {"brand_id": "x", "category_ids": ["alimentos", "grupos-holdings"]}
    solo_grupos = {"brand_id": "y", "category_ids": ["grupos-holdings"]}
    simple = {"brand_id": "z", "category_id": "afp"}
    madre_simple = {"brand_id": "w", "category_id": "grupos-holdings"}
    assert not es_madre(multicategoria)
    assert not es_madre(simple)
    assert es_madre(solo_grupos)
    assert es_madre(madre_simple)


def _medidas():
    marcas = _yaml("brands.alpha.yaml")["brands"]
    cats = _yaml("categories.alpha.yaml")["categories"]
    reac = _yaml("reactivos.alpha.yaml")
    preguntables = [c for c in cats if not c.get("especial")]
    return {
        "marcas": len(marcas),
        "preguntables": sum(1 for b in marcas if not es_madre(b)),
        "madres": sum(1 for b in marcas if es_madre(b)),
        "categorias": len(preguntables),
        "especiales": len(cats) - len(preguntables),
        "reactivos": len(reac["reactivos"]),
        "registros": len(reac["registros"]),
    }


def test_universo_declarado_coincide_con_los_datos():
    m = _medidas()
    assert m["especiales"] == 1  # «Grupos o Holdings»
    assert _cifra(r"Universo: ([\d.]+) marcas") == m["marcas"]
    assert _cifra(r"\(([\d.]+) preguntables") == m["preguntables"]
    assert _cifra(r"y ([\d.]+) madres") == m["madres"]
    assert _cifra(r"([\d.]+) categorías preguntables") == m["categorias"]
    assert _cifra(r"([\d.]+) reactivos") == m["reactivos"]
    assert _cifra(r"([\d.]+) registros") == m["registros"]


def test_indice_completo_declara_las_categorias_vigentes():
    m = _medidas()
    hallazgo = re.search(r"índice completo de las ([\d.]+) categorías", DOC)
    assert hallazgo, "ARQUITECTURA.md ya no menciona «índice completo de las N categorías»"
    assert int(hallazgo.group(1)) == m["categorias"]
