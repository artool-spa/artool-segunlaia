"""Numeración visible de las preguntas de rubro: Confianza reciente se ve como
1.2 y Recomendación espontánea como 1.3, sin tocar los `reactivo_id` (están
persistidos con el significado antiguo) ni nada que entre en una identidad."""
from __future__ import annotations

import pytest

from segunlaia.api.panel import respuestas as R
from segunlaia.api.panel import vistas
from segunlaia.config import DATA_DIR, AlphaConfigError, load_reactivos

YAML = DATA_DIR / "reactivos.alpha.yaml"


def _filas(*ids):
    return [{"reactivo_id": i, "registro": "base", "plataforma": "chatgpt",
             "prompt_text": f"texto {i}"} for i in ids]


def test_el_numero_visible_de_confianza_es_1_2_y_el_de_recomendacion_1_3():
    assert R.numero_de("1.3") == "1.2"   # id persistido 1.3 = Confianza reciente
    assert R.numero_de("1.2") == "1.3"   # id persistido 1.2 = Recomendación
    assert R.numero_de("1.1") == "1.1" and R.numero_de("2.1") == "2.1"


def test_los_ids_internos_y_su_significado_no_cambian():
    nombres = {r.reactivo_id: r.nombre for r in load_reactivos(YAML)}
    assert list(nombres)[:4] == ["1.1", "1.2", "1.3", "1.4"]
    assert nombres["1.2"] == "Recomendación espontánea"
    assert nombres["1.3"] == "Confianza reciente"


def test_el_catalogo_sale_ordenado_por_numero_visible():
    pregs = R.catalogo(_filas("1.1", "1.2", "1.3", "1.4"),
                       ve_privadas=True, es_privada=lambda _: False)
    assert [(p["id"], p["numero"]) for p in pregs] == [
        ("1.1", "1.1"), ("1.3", "1.2"), ("1.2", "1.3"), ("1.4", "1.4")]


def test_la_apertura_por_reactivo_lleva_numero_y_orden_visibles():
    s = {"plataforma": "chatgpt", "presencia": 50.0, "respuestas": 6}
    ap = [{"plataforma": "chatgpt", "reactivo_id": i, "apariciones": 1,
           "respuestas": 3} for i in ("1.2", "1.3")]
    out = vistas.superficie(s, ap)
    assert [(a["reactivo_id"], a["numero"]) for a in out["por_reactivo"]] == [
        ("1.3", "1.2"), ("1.2", "1.3")]


def test_un_numero_visible_repetido_falla_al_cargar(tmp_path):
    texto = YAML.read_text(encoding="utf-8").replace(
        'numero: "1.2"', 'numero: "1.3"', 1)
    f = tmp_path / "reactivos.alpha.yaml"
    f.write_text(texto, encoding="utf-8")
    with pytest.raises(AlphaConfigError, match="número visible"):
        load_reactivos(f)
