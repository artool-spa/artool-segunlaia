"""Oráculo de la zona cualitativa contra el dato vivo (solo lectura).

Con el pin del panel (corrida `alpha-v1-20260919`, `extractor_version`
`xc1-2bc42aaf102f`), la ruta `/api/marca/{id}/cualitativa` de `banco-de-chile` y
`unab`, por el camino real (almacén de BigQuery, consolidación de C19 y
adaptación a la pantalla):

* para una cuenta de la organización trae `publica` y `privada` con ítems, y cada cita
  apunta a un `response_id` que existe en `extraccion_respuestas` (de esa
  marca, corrida y versión);
* para un invitado no aparece nada privado;
* un conteo independiente, con SQL propio y el predicado escrito con
  literales, coincide con lo que entrega la ruta: los atributos y
  defectos que se muestran (n/m ≥ 0,5 y, por columna, al menos 3 si los hay;
  solo ítems con la cita encontrada y respuestas `ok`) y las respuestas de la
  marca.

Sin acceso a BigQuery se salta diciendo por qué; `PANEL_DIMENSION_VIVA=exigir`
lo convierte en fallo. Solo `SELECT`.
"""
from __future__ import annotations

import json
import os

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import BigQueryPanelStore
from tests.api.panel.test_cualitativa_ruta import _claves, _verificador_invitado
from tests.api.panel.datos_panel import _verificador_falso
from tests.api.panel.altas_falsas import resolutor_con_altas

pytestmark = pytest.mark.servicio_real  # lee servicios reales: fuera por defecto

EXIGIR = os.environ.get("PANEL_DIMENSION_VIVA") == "exigir"
MARCAS = ["banco-de-chile", "unab"]

SQL_RESPUESTAS = """
SELECT COUNT(*) AS n, COUNTIF(estado = 'ok') AS ok
FROM `mi-proyecto.segunlaia.extraccion_respuestas`
WHERE run_id = 'alpha-v1-20260919' AND extractor_version = 'xc1-2bc42aaf102f'
  AND brand_id = '{marca}'
"""

# Atributos y defectos que la ruta muestra, contados a mano. Por (tema,
# tema_libre, signo): respuestas distintas, solo con respuesta `ok` e ítem con
# la cita encontrada. Por signo (fortaleza / defecto): se muestran los que
# llegan a la mitad de las respuestas (n/m >= 0,5, con m = respuestas `ok` de
# los reactivos 2.2 y 4.3 de la marca) y, si son menos de 3, se completa hasta
# 3 (o hasta los que haya). La cuenta es independiente del orden del relleno.
SQL_VISIBLES = """
WITH universo AS (
  SELECT COUNT(*) AS m
  FROM `mi-proyecto.segunlaia.extraccion_respuestas`
  WHERE run_id = 'alpha-v1-20260919' AND extractor_version = 'xc1-2bc42aaf102f'
    AND brand_id = '{marca}' AND estado = 'ok' AND reactivo_id IN ('2.2', '4.3')),
temas AS (
  SELECT i.tema, IFNULL(i.tema_libre, '') AS libre, i.signo,
         COUNT(DISTINCT i.response_id) AS respuestas
  FROM `mi-proyecto.segunlaia.extraccion_items` i
  JOIN `mi-proyecto.segunlaia.extraccion_respuestas` r
    ON r.response_id = i.response_id AND r.run_id = i.run_id
   AND r.extractor_version = i.extractor_version
  WHERE i.run_id = 'alpha-v1-20260919' AND i.extractor_version = 'xc1-2bc42aaf102f'
    AND i.brand_id = '{marca}' AND i.seccion = 'atributo'
    AND i.verificacion != 'no_encontrada' AND r.estado = 'ok'
  GROUP BY 1, 2, 3)
SELECT IFNULL(SUM(GREATEST(sobre, LEAST(3, total))), 0) AS n FROM (
  SELECT signo, COUNT(*) AS total,
         COUNTIF(respuestas * 2 >= (SELECT m FROM universo)) AS sobre
  FROM temas GROUP BY signo)
"""

SQL_IDS = """
SELECT response_id FROM `mi-proyecto.segunlaia.extraccion_respuestas`
WHERE run_id = 'alpha-v1-20260919' AND extractor_version = 'xc1-2bc42aaf102f'
  AND brand_id = '{marca}'
"""


def _saltar(motivo: str):
    if EXIGIR:
        pytest.fail(motivo)
    pytest.skip(motivo)


@pytest.fixture(scope="module")
def vivo():
    try:
        from google.cloud import bigquery

        cli = bigquery.Client(project="mi-proyecto")
        list(cli.query("SELECT 1").result())
    except Exception as e:
        _saltar(f"no se pudo abrir BigQuery para el oráculo cualitativo: {e!r}")
    return cli


def _cliente(cli, verificador, invitados=()):
    app = create_panel_app(
        BigQueryPanelStore(cli), logos=CatalogoLogos(),
        token_verifier=verificador, resolutor=resolutor_con_altas(invitados))
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    return c


def _citas(o):
    if isinstance(o, dict):
        if {"texto", "response_id", "superficie"} <= set(o):
            yield o
        for v in o.values():
            yield from _citas(v)
    elif isinstance(o, list):
        for v in o:
            yield from _citas(v)


@pytest.mark.parametrize("marca", MARCAS)
def test_artool_recibe_publica_y_privada_con_citas_que_existen(vivo, marca):
    j = _cliente(vivo, _verificador_falso).get(f"/api/marca/{marca}/cualitativa").json()
    assert j is not None, "la marca del piloto no trae zona cualitativa"
    assert j["publica"]["atributos_y_defectos"]
    base = j["publica"]["como_te_describen"]["base"]
    assert base["superficies"] and base["que_es"]
    assert set(j["privada"]) == {"episodios", "quejas"}
    assert j["publica"]["ficha_segun_ias"]["matriz"]
    ids = {r["response_id"] for r in vivo.query(SQL_IDS.format(marca=marca)).result()}
    citas = list(_citas(j))
    assert len(citas) > 10
    for c in citas:
        assert c["response_id"] in ids, c
        assert c["texto"] and c["superficie"]


@pytest.mark.parametrize("marca", MARCAS)
def test_un_invitado_no_recibe_nada_privado(vivo, marca):
    c = _cliente(vivo, _verificador_invitado, ["cliente@ejemplo.com"])
    j = c.get(f"/api/marca/{marca}/cualitativa").json()
    assert j is not None and "privada" not in j
    claves = set(_claves(j))
    for prohibida in ("episodios", "quejas", "atribucion", "sin_buscar"):
        assert prohibida not in claves, prohibida
    assert j["publica"]["atributos_y_defectos"]
    assert j["publica"]["ficha_segun_ias"]["matriz"]       # la ficha es pública
    # Lo que es privado para Artool no se cuela por el texto.
    privada = _cliente(vivo, _verificador_falso).get(
        f"/api/marca/{marca}/cualitativa").json()["privada"]
    for ep in privada["episodios"][:5]:
        assert ep["episodio"] not in json.dumps(j, ensure_ascii=False) or not ep["episodio"]


@pytest.mark.parametrize("marca", MARCAS)
def test_el_conteo_a_mano_coincide_con_la_ruta(vivo, marca):
    fila = dict(list(vivo.query(SQL_RESPUESTAS.format(marca=marca)).result())[0])
    visibles = dict(list(vivo.query(SQL_VISIBLES.format(marca=marca)).result())[0])["n"]
    j = _cliente(vivo, _verificador_falso).get(f"/api/marca/{marca}/cualitativa").json()
    assert j["predicado"]["respuestas"] == fila["n"] > 0
    assert j["predicado"]["por_estado"].get("ok", 0) == fila["ok"]
    assert len(j["publica"]["atributos_y_defectos"]) == visibles > 0


def test_la_ruta_factura_pocos_bytes_por_marca(vivo):
    """Las dos consultas de la ruta, en seco (sin ejecutar): lo que procesan."""
    from google.cloud import bigquery

    totales = []

    class Seco:
        def query(self, sql, job_config=None):
            cfg = bigquery.QueryJobConfig(
                query_parameters=job_config.query_parameters, dry_run=True)
            totales.append(vivo.query(sql, job_config=cfg).total_bytes_processed)
            return []

    BigQueryPanelStore(Seco()).extraccion_de_marca("banco-de-chile")
    assert len(totales) == 2
    print(f"\nbytes procesados por marca: {totales} (suma {sum(totales)})")
    assert sum(totales) < 50 * 1024 * 1024
