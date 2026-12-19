"""Corridas propias: `CORRIDAS_PROPIAS` apunta a un YAML que declara las
corridas de quien mide en su propio proyecto, sin editar el código.

Sin la variable el registro es el de siempre: una corrida no declarada sigue
levantando `CorridaDesconocida`.
"""
from __future__ import annotations

import pytest

from segunlaia.scoring import corridas as CORR


def _yaml(tmp_path, texto: str):
    ruta = tmp_path / "corridas.yaml"
    ruta.write_text(texto, encoding="utf-8")
    return ruta


def test_sin_la_variable_una_corrida_nueva_es_desconocida(monkeypatch):
    monkeypatch.delenv("CORRIDAS_PROPIAS", raising=False)
    with pytest.raises(CORR.CorridaDesconocida):
        CORR.exigir_bateria_del_indice("mi-medicion-1")


def test_una_corrida_declarada_en_el_yaml_entra_al_indice(monkeypatch, tmp_path):
    ruta = _yaml(tmp_path, """
- run_id: mi-medicion-1
  bateria: beta
  nota: Un rubro, seis superficies.
""")
    monkeypatch.setenv("CORRIDAS_PROPIAS", str(ruta))
    c = CORR.exigir_bateria_del_indice("mi-medicion-1")
    assert (c.run_id, c.tipo, c.bateria) == ("mi-medicion-1", CORR.MEDICION, CORR.BETA)
    assert CORR.puntuadas_en("mi-medicion-1") == {}


def test_puntuadas_en_se_lee_del_yaml(monkeypatch, tmp_path):
    ruta = _yaml(tmp_path, """
- run_id: mi-medicion-2
  bateria: beta
  nota: Alimentos con las marcas de carnes y lácteos.
  puntuadas_en: {carnes-avicola: alimentos, lacteos: alimentos}
""")
    monkeypatch.setenv("CORRIDAS_PROPIAS", str(ruta))
    assert CORR.puntuadas_en("mi-medicion-2") == {
        "carnes-avicola": "alimentos", "lacteos": "alimentos"}


@pytest.mark.parametrize("valor", ["[carnes-avicola, lacteos]", "{lacteos: 3}"])
def test_puntuadas_en_que_no_es_un_mapa_de_textos_no_se_acepta(
        monkeypatch, tmp_path, valor):
    ruta = _yaml(tmp_path, f"""
- run_id: mi-medicion-3
  bateria: beta
  nota: x
  puntuadas_en: {valor}
""")
    monkeypatch.setenv("CORRIDAS_PROPIAS", str(ruta))
    with pytest.raises(CORR.CorridasPropiasInvalidas, match="puntuadas_en"):
        CORR.puntuadas_en("mi-medicion-3")


def test_las_corridas_del_codigo_no_cambian(monkeypatch, tmp_path):
    ruta = _yaml(tmp_path, "- {run_id: mi-medicion-1, bateria: beta, nota: x}\n")
    monkeypatch.setenv("CORRIDAS_PROPIAS", str(ruta))
    assert len(CORR.CORRIDAS) == 10
    assert CORR.corrida("alpha-v1-20260919").bateria == CORR.ALPHA


@pytest.mark.parametrize("texto, error", [
    ("- {run_id: alpha-v1-20260919, bateria: beta, nota: x}\n", "ya está"),
    ("- {run_id: r, bateria: poc, nota: x}\n", "bateria"),
    ("- {run_id: r, bateria: beta}\n", "nota"),
    ("- {bateria: beta, nota: x}\n", "run_id"),
    ("- {run_id: r, bateria: beta, nota: x}\n- {run_id: r, bateria: beta, nota: y}\n",
     "repetida"),
    ("- {run_id: r, bateria: beta, nota: x, tipo: tecnica}\n", "tipo"),
    ("run_id: r\n", "lista"),
])
def test_un_yaml_mal_formado_se_rechaza_con_mensaje(monkeypatch, tmp_path,
                                                     texto, error):
    monkeypatch.setenv("CORRIDAS_PROPIAS", str(_yaml(tmp_path, texto)))
    with pytest.raises(CORR.CorridasPropiasInvalidas, match=error):
        CORR.corrida("r")


def test_la_variable_apunta_a_un_archivo_que_no_existe(monkeypatch, tmp_path):
    monkeypatch.setenv("CORRIDAS_PROPIAS", str(tmp_path / "no-esta.yaml"))
    with pytest.raises(CORR.CorridasPropiasInvalidas, match="no existe"):
        CORR.corrida("r")
