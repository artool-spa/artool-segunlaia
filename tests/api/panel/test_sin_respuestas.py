"""El panel sin respuestas completas: `create_panel_app(con_respuestas=False)`.

Es el panel de un paquete de datos (`docs/PAQUETE_DE_DATOS.md`, «La bandera
`con_respuestas`»): las rutas que sirven respuestas no se registran y
`/auth/config` lo dice. Se prueba sobre un almacén que SÍ trae respuestas,
para que el 404 sea de la bandera y no de un almacén vacío.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel.app import RUTAS_ABIERTAS, RUTAS_DE_RESPUESTAS
from tests.api.panel import test_modo_publico as MP

#: Un ejemplo de cada ruta de respuestas, con datos que existen en `MP._datos()`.
EJEMPLOS = {
    **{r: MP.EJEMPLOS[r] for _, r in RUTAS_DE_RESPUESTAS if r in MP.EJEMPLOS},
    "/api/validacion": "/api/validacion",
}
CON_SESION = {"Authorization": "Bearer token-de-prueba"}


def test_las_rutas_de_respuestas_son_las_seis_que_dice_el_contrato():
    """La celda de una superficie, el catálogo y la lista de respuestas, la
    respuesta por id, la foto de un lugar y la validación."""
    assert {r for _, r in RUTAS_DE_RESPUESTAS} == {
        "/api/marca/{brand_id}/superficie/{plataforma}",
        "/api/marca/{brand_id}/respuestas/opciones",
        "/api/marca/{brand_id}/respuestas",
        "/api/respuesta/{response_id}",
        "/api/foto-lugar/{data_cid}",
        "/api/validacion",
    }
    assert set(EJEMPLOS) == {r for _, r in RUTAS_DE_RESPUESTAS}


def test_con_la_bandera_en_falso_faltan_exactamente_esas_rutas():
    """Ni una ruta de más ni de menos: lo demás del panel sigue igual."""
    con = MP._rutas_api(MP._app(portada_publica=True))
    sin = MP._rutas_api(MP._app(portada_publica=True, con_respuestas=False))
    assert con - sin == set(RUTAS_DE_RESPUESTAS), (
        "con_respuestas=False debe quitar justo las rutas de respuestas")
    assert sin <= con


@pytest.mark.parametrize("plantilla", sorted(EJEMPLOS))
def test_con_la_bandera_en_falso_las_rutas_de_respuestas_dan_404(plantilla):
    url = EJEMPLOS[plantilla]
    con = TestClient(MP._app(portada_publica=True))
    sin = TestClient(MP._app(portada_publica=True, con_respuestas=False))
    # Con la bandera en verdadero la ruta existe (no es 404): el 404 de
    # abajo es de la bandera, no de un dato que falta.
    assert con.get(url, headers=CON_SESION).status_code != 404, url
    r = sin.get(url, headers=CON_SESION)
    assert r.status_code == 404, (url, r.status_code, r.text[:200])


def test_con_la_bandera_en_falso_lo_demas_responde():
    sin = TestClient(MP._app(portada_publica=True, con_respuestas=False))
    for _, plantilla in sorted(RUTAS_ABIERTAS - RUTAS_DE_RESPUESTAS):
        url = MP.EJEMPLOS[plantilla]
        assert sin.get(url).status_code == 200, url


@pytest.mark.parametrize("valor", [True, False])
def test_auth_config_dice_la_bandera(valor):
    cfg = TestClient(MP._app(con_respuestas=valor)).get("/auth/config").json()
    assert cfg["con_respuestas"] is valor


def test_por_omision_hay_respuestas():
    cfg = TestClient(MP._app()).get("/auth/config").json()
    assert cfg["con_respuestas"] is True
