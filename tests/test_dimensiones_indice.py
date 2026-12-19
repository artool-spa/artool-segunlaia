"""Las 7 dimensiones del índice, y por qué no se derivan del bloque.

`Reactivo.dimension` numera los BLOQUES de la batería (1..5) y está
persistido en `raw_responses.dimension`. `dimension_indice` es la dimensión
del ÍNDICE (1..7). Los dos campos conviven porque NO coinciden, y el test
decisivo de este archivo es exactamente ese: si alguna vez alguien
«simplifica» derivando uno del otro, se pone rojo.
"""
from __future__ import annotations

import io
from pathlib import Path

import pytest
import yaml

from segunlaia import config as cfg

YAML = Path("data/reactivos.alpha.yaml")

#: El modelo de siete dimensiones del índice.
#:
#: NO BORRAR POR «DUPLICADO». Sí, repite lo que dice el YAML, y esa
#: repetición es el punto: desde que `segunlaia/scoring/dimensiones.py` pasó
#: a LEER el bloque `dimensiones:` en vez de declararlo (2026-10-02), la
#: verificación cruzada de scoring compara el YAML consigo mismo. Esta
#: constante quedó como la ÚNICA fuente independiente del mapa — lo único
#: que puede decir que el YAML se apartó de lo que decidió el equipo, en vez de
#: confirmar que el YAML es igual al YAML.
#:
#: Acá se pinea el valor a propósito, al revés que en
#: `test_universo_version.py`, donde pinear la huella sería un error: aquello
#: es una cifra derivada que cambia sola con cada cambio legítimo; esto es
#: una decisión, y solo cambia cuando el equipo la cambia. Si este test cae, la
#: pregunta no es «actualizo la constante» sino «¿quién movió el modelo?».
MAPA_CERRADO = {
    "visibilidad": (1, "category", "publica", ["1.1"]),
    "confiabilidad": (2, "category", "publica", ["1.3"]),
    "recomendacion_espontanea": (3, "category", "publica", ["1.2", "1.4"]),
    "recomendacion_dirigida": (4, "brand", "publica", ["4.1", "4.3"]),
    "claridad_oferta": (5, "brand", "publica", ["2.1", "2.2"]),
    "consistencia_ficha": (6, "brand", "publica", ["5.1", "5.2"]),
    "riesgo_reputacional": (7, "brand", "privada", ["3.1", "3.2", "3.3"]),
}


@pytest.fixture
def copia(tmp_path):
    """Una copia editable del YAML real, para los casos que deben fallar."""
    def _hacer(transformar):
        d = yaml.safe_load(YAML.read_text(encoding="utf-8"))
        transformar(d)
        p = tmp_path / "reactivos.yaml"
        p.write_text(yaml.safe_dump(d, allow_unicode=True), encoding="utf-8")
        return p
    return _hacer


def test_son_siete_y_el_orden_no_tiene_saltos():
    dims = cfg.load_dimensiones_indice(YAML)
    assert len(dims) == 7
    assert [d.orden for d in dims] == list(range(1, 8))


def test_el_mapa_coincide_con_la_tabla_fijada():
    dims = {d.dimension_id: d for d in cfg.load_dimensiones_indice(YAML)}
    reactivos = cfg.load_reactivos(YAML)
    assert set(dims) == set(MAPA_CERRADO)
    for did, (orden, nivel, visib, esperados) in MAPA_CERRADO.items():
        d = dims[did]
        assert (d.orden, d.nivel, d.zona) == (orden, nivel, visib), did
        reales = sorted(r.reactivo_id for r in reactivos
                        if r.dimension_indice == did)
        assert reales == sorted(esperados), did


def test_todo_reactivo_activo_cae_en_una_dimension():
    reactivos = cfg.load_reactivos(YAML)
    assert len(reactivos) == 13
    declaradas = {d.dimension_id for d in cfg.load_dimensiones_indice(YAML)}
    for r in reactivos:
        assert r.dimension_indice in declaradas, r.reactivo_id


def test_seis_publicas_y_una_privada():
    dims = cfg.load_dimensiones_indice(YAML)
    assert sum(d.zona == "publica" for d in dims) == 6
    assert sum(d.zona == "privada" for d in dims) == 1


# --- EL TEST QUE JUSTIFICA QUE EXISTAN LOS DOS CAMPOS ---

def test_el_bloque_de_la_bateria_no_determina_la_dimension_del_indice():
    """Si uno se pudiera derivar del otro, el campo nuevo sobraría.

    No se puede: el bloque 1 (los cuatro reactivos de categoría) se reparte
    en TRES dimensiones del índice. Derivar el índice del bloque daría 5
    dimensiones donde hay 7, y fundiría las tres de categoría en una. El
    panel estuvo a punto de hacerlo.
    """
    reactivos = cfg.load_reactivos(YAML)
    por_bloque = {}
    for r in reactivos:
        por_bloque.setdefault(r.dimension, set()).add(r.dimension_indice)

    ambiguos = {b: sorted(ds) for b, ds in por_bloque.items() if len(ds) > 1}
    assert ambiguos, (
        "ningún bloque se parte en varias dimensiones: si eso fuera cierto, "
        "`dimension_indice` sería derivable y este campo no haría falta")
    assert ambiguos[1] == ["confiabilidad", "recomendacion_espontanea",
                           "visibilidad"]
    assert len(por_bloque) == 5 and len(MAPA_CERRADO) == 7


# --- lo que el cargador tiene que rechazar ---

def test_un_slug_no_declarado_falla_al_cargar(copia):
    def romper(d):
        d["reactivos"][0]["dimension_indice"] = "no_existe"
    with pytest.raises(cfg.AlphaConfigError, match="no declarado"):
        cfg.load_reactivos(copia(romper))


def test_una_dimension_sin_reactivos_falla_al_cargar(copia):
    """Una columna del índice que nunca se puede calcular."""
    def romper(d):
        d["dimensiones"].append({
            "id": "huerfana", "orden": 8, "nombre": "Huérfana",
            "nivel": "brand", "zona": "publica"})
    with pytest.raises(cfg.AlphaConfigError, match="sin ningún reactivo"):
        cfg.load_reactivos(copia(romper))


def test_nivel_inconsistente_entre_reactivo_y_dimension_falla(copia):
    """Una dimensión de categoría alimentada por un reactivo de marca se
    puntuaría sobre el universo equivocado, y después no hay cómo notarlo."""
    def romper(d):
        for r in d["reactivos"]:
            if r["id"] == "2.1":            # level=brand
                r["dimension_indice"] = "visibilidad"   # nivel=category
    with pytest.raises(cfg.AlphaConfigError, match="nivel="):
        cfg.load_reactivos(copia(romper))


def test_orden_con_saltos_falla(copia):
    def romper(d):
        d["dimensiones"][0]["orden"] = 99
    with pytest.raises(cfg.AlphaConfigError, match="orden"):
        cfg.load_dimensiones_indice(copia(romper))


@pytest.mark.parametrize("campo,valor", [
    ("nivel", "marca"), ("zona", "publico")])
def test_valores_invalidos_fallan(copia, campo, valor):
    def romper(d):
        d["dimensiones"][0][campo] = valor
    with pytest.raises(cfg.AlphaConfigError, match=campo):
        cfg.load_dimensiones_indice(copia(romper))
