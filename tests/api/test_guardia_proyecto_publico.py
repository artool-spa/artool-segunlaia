"""El back-office y el panel interno no arrancan contra un proyecto que no es el de la medición interna;
el panel público de producción (que vive ahí) sí."""
from __future__ import annotations

import pytest

from segunlaia import entorno

INTERNO = entorno._proyecto_por_defecto()
PUBLICO = "otro-proyecto-publico"  # cualquier id distinto del interno


@pytest.mark.parametrize("env", [
    {"BQ_PROJECT": PUBLICO},
    {"GCP_PROJECT": PUBLICO},
    # la precedencia no esconde el bloqueo
    {"BQ_PROJECT": INTERNO, "GCP_PROJECT": PUBLICO},
    {"BQ_PROJECT": PUBLICO, "GCP_PROJECT": INTERNO},
])
def test_servicio_interno_aborta_en_el_proyecto_publico(env):
    with pytest.raises(SystemExit, match="en un servicio interno"):
        entorno.prohibir_proyecto_publico(env, interno=True)


@pytest.mark.parametrize("env", [
    {}, {"BQ_PROJECT": INTERNO}, {"GCP_PROJECT": INTERNO},
])
def test_servicio_interno_arranca_en_artool_segunlaia(env):
    assert entorno.prohibir_proyecto_publico(env, interno=True) is None


def test_el_panel_publico_no_aborta():
    env = {"BQ_PROJECT": PUBLICO, "GCP_PROJECT": PUBLICO}
    assert not entorno.modo_interno(env)
    assert entorno.prohibir_proyecto_publico(env, interno=entorno.modo_interno(env)) is None


@pytest.mark.parametrize("valor,interno", [("1", True), ("", False), ("0", False)])
def test_modo_interno_solo_con_1(valor, interno):
    assert entorno.modo_interno({"MODO_INTERNO": valor}) is interno


def test_main_del_panel_aborta_en_modo_interno_y_no_en_el_publico(monkeypatch):
    from segunlaia.api.panel import __main__ as pm

    class Llego(Exception):
        pass

    def parar(env):
        raise Llego

    monkeypatch.setattr(pm, "verificador_y_host", parar)
    for k in ("BQ_PROJECT", "GCP_PROJECT", "MODO_INTERNO"):
        monkeypatch.delenv(k, raising=False)
    # `GCP_PROJECT` fija cuál es el proyecto «propio»: en el árbol exportado no
    # hay proyecto por omisión y la guardia lo toma de ahí.
    monkeypatch.setenv("GCP_PROJECT", INTERNO)
    monkeypatch.setenv("BQ_PROJECT", PUBLICO)
    with pytest.raises(Llego):          # público: pasa la guardia
        pm.main()
    monkeypatch.setenv("MODO_INTERNO", "1")
    with pytest.raises(SystemExit):     # interno: aborta antes
        pm.main()


