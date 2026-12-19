"""El rótulo `extractor_version` se deriva de sus insumos (C19)."""
import re

from segunlaia.cualitativa import esquema, prompt, taxonomia as T, version


def test_forma_del_rotulo():
    assert re.fullmatch(r"xc\d+-[0-9a-f]{12}", version.extractor_version())


def test_cambia_con_el_prompt(monkeypatch):
    antes = version.extractor_version()
    monkeypatch.setattr(prompt, "SISTEMA", prompt.SISTEMA + " ")
    assert version.extractor_version() != antes


def test_cambia_con_los_parametros_y_el_modelo(monkeypatch):
    antes = version.extractor_version()
    monkeypatch.setitem(version.PARAMETROS, "output_config_effort", "high")
    assert version.extractor_version() != antes
    monkeypatch.undo()
    monkeypatch.setattr(version, "MODELO", "otro")
    assert version.extractor_version() != antes


def test_cambia_con_la_taxonomia_y_el_esquema(monkeypatch):
    antes = version.extractor_version()
    monkeypatch.setattr(T, "TEMAS_EPISODIO", T.TEMAS_EPISODIO + ("nuevo",))
    assert version.extractor_version() != antes
    monkeypatch.undo()
    monkeypatch.setitem(esquema.ESQUEMA, "description", "x")
    assert version.extractor_version() != antes


def test_cambia_con_las_reglas(monkeypatch):
    monkeypatch.setattr(prompt, "REGLAS_VERSION", 2)
    assert version.extractor_version().startswith("xc2-")


def test_no_cambia_con_la_duracion_de_la_cache(monkeypatch):
    antes = version.extractor_version()
    monkeypatch.setattr(version, "CACHE_TTL", "1h")
    assert version.extractor_version() == antes
