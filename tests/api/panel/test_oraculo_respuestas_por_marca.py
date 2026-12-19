"""Oráculo de «Las respuestas de la IA» contra el dato vivo (solo lectura).

El predicado de la cuenta a mano está escrito con literales (la corrida
`alpha-v1-20260919`, `status = 'ok'`, `web_search` distinto de falso) y NO sale
de `store.py`: si el store y el oráculo se equivocaran igual, esto no se
enteraría, y por eso el oráculo cuenta con otra consulta.

Sin acceso a BigQuery se salta diciendo por qué; `PANEL_DIMENSION_VIVA=exigir`
lo convierte en fallo. Solo `SELECT`.
"""
from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import BigQueryPanelStore
from tests.api.panel.altas_falsas import resolutor_del_equipo_y_altas

pytestmark = pytest.mark.servicio_real  # lee servicios reales: fuera por defecto

EXIGIR = os.environ.get("PANEL_DIMENSION_VIVA") == "exigir"
MARCA = "falabella"
EXTERNO = "invitada@cliente.cl"
TOKENS = {"t-equipo": {"email": "miembro-1@ejemplo.org", "email_verified": True},
          "t-externo": {"email": EXTERNO, "email_verified": True}}

#: Las que se cuentan a mano. `{quien}` lo arma cada caso con literales.
SQL = """
SELECT COUNT(*) AS n FROM `mi-proyecto.segunlaia.raw_responses`
WHERE run_id = 'alpha-v1-20260919' AND status = 'ok'
  AND (web_search IS NULL OR web_search = TRUE)
  AND platform = '{plataforma}' AND reactivo_id = '{reactivo}'
  AND IFNULL(registro, 'base') = '{registro}' AND {quien}
"""


def _saltar(motivo: str):
    if EXIGIR:
        pytest.fail(motivo)
    pytest.skip(motivo)


@pytest.fixture(scope="module")
def bq():
    try:
        from google.cloud import bigquery

        c = bigquery.Client(project="mi-proyecto")
        list(c.query("SELECT 1").result())
        return c
    except Exception as e:
        _saltar(f"no se pudo abrir BigQuery para el oráculo de respuestas: {e!r}")


def _cliente(bq, token: str) -> TestClient:
    def verificar(t):
        if t not in TOKENS:
            raise ValueError("token inválido")
        return TOKENS[t]

    app = create_panel_app(
        BigQueryPanelStore(bq), logos=CatalogoLogos(), token_verifier=verificar,
        resolutor=resolutor_del_equipo_y_altas([EXTERNO]))
    c = TestClient(app)
    c.headers.update({"Authorization": f"Bearer {token}"})
    return c


def _a_mano(bq, plataforma, reactivo, registro, quien) -> int:
    sql = SQL.format(plataforma=plataforma, reactivo=reactivo,
                     registro=registro, quien=quien)
    return list(bq.query(sql).result())[0]["n"]


def test_falabella_gemini_rubro_trae_tres_corridas_con_la_marca(bq) -> None:
    c = _cliente(bq, "t-externo")
    d = c.get(f"/api/marca/{MARCA}/respuestas",
              params={"plataforma": "gemini", "pregunta": "1.1"}).json()
    assert len(d["respuestas"]) == 3, d
    assert [x["corrida"] for x in d["respuestas"]] == [1, 2, 3]
    assert all(x["aparece"] for x in d["respuestas"])
    assert all("<mark" in x["html"] for x in d["respuestas"])
    a_mano = _a_mano(bq, "gemini", "1.1", "base",
                     f"level = 'category' AND category_id = '{d['category_id']}'")
    assert a_mano == 3


def test_falabella_copilot_en_una_pregunta_de_marca_no_tiene_respuestas(bq) -> None:
    c = _cliente(bq, "t-externo")
    r = c.get(f"/api/marca/{MARCA}/respuestas",
              params={"plataforma": "copilot", "pregunta": "2.1"})
    assert r.status_code == 200
    assert r.json()["respuestas"] == []
    assert _a_mano(bq, "copilot", "2.1", "base",
                   f"level = 'brand' AND brand_id = '{MARCA}'") == 0


def test_falabella_gemini_2_1_laboral_trae_una(bq) -> None:
    c = _cliente(bq, "t-externo")
    d = c.get(f"/api/marca/{MARCA}/respuestas",
              params={"plataforma": "gemini", "pregunta": "2.1",
                      "perfil": "laboral"}).json()
    assert len(d["respuestas"]) == 1
    assert d["respuestas"][0]["total_corridas"] == 1
    assert _a_mano(bq, "gemini", "2.1", "laboral",
                   f"level = 'brand' AND brand_id = '{MARCA}'") == 1


def test_el_catalogo_del_externo_no_tiene_privadas_y_el_del_equipo_si(bq) -> None:
    ext = _cliente(bq, "t-externo").get(
        f"/api/marca/{MARCA}/respuestas/opciones").json()
    eq = _cliente(bq, "t-equipo").get(
        f"/api/marca/{MARCA}/respuestas/opciones").json()
    ids_ext = {p["id"] for p in ext["preguntas"]}
    ids_eq = {p["id"] for p in eq["preguntas"]}
    assert not ids_ext & {"3.1", "3.2", "3.3"}
    assert ids_ext <= {"1.1", "1.2", "1.3", "1.4", "2.1", "2.2", "4.1", "4.3",
                       "5.1", "5.2"}
    assert ids_eq - ids_ext <= {"3.1", "3.2", "3.3"}
    assert ids_eq - ids_ext, "el equipo no ve ninguna privada: ¿hay datos?"
    assert [p["id"] for p in ext["plataformas"]].count("copilot") == 1
    r = _cliente(bq, "t-externo").get(
        f"/api/marca/{MARCA}/respuestas",
        params={"plataforma": "gemini", "pregunta": "3.1"})
    assert r.status_code == 404


def test_el_equipo_no_recibe_nunca_una_variante_sin_busqueda(bq) -> None:
    c = _cliente(bq, "t-equipo")
    for pregunta in ("3.1", "3.2", "3.3"):
        for plataforma in ("gemini", "chatgpt", "claude"):
            d = c.get(f"/api/marca/{MARCA}/respuestas",
                      params={"plataforma": plataforma,
                              "pregunta": pregunta}).json()
            assert all(x["web_search"] is not False for x in d["respuestas"])
            if d["respuestas"]:
                a_mano = _a_mano(bq, plataforma, pregunta, "base",
                                 f"level = 'brand' AND brand_id = '{MARCA}'")
                assert len(d["respuestas"]) == a_mano
