"""`scripts/lugares_ai_mode.py`: el CID que se consulta, la entrada del YAML
y las tarjetas de una respuesta (contracts.md § C30).

`place_results` es un recorte de una respuesta real de SerpApi Google Maps
(`engine=google_maps&data_cid=13066580306003347084`, 2026-11-17)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import lugares_ai_mode as S  # noqa: E402

DATA_ID = "0x9662ced513235f8f:0xb555d18f0071c68c"
RESPUESTA = {"search_metadata": {"status": "Success", "created_at": "2026-11-17 19:51:32 UTC"},
             "place_results": {
                 "title": "Clínica Alemana Vitacura",
                 "place_id": "ChIJj18jE9XOYpYRjMZxAI_RVbU",
                 "data_id": DATA_ID,
                 "data_cid": "13066580306003347084",
                 "address": "Av. Manquehue Nte. 1410, Vitacura, Región Metropolitana",
                 "country": "Chile",
                 "website": "https://www.clinicaalemana.cl/"}}


def test_el_cid_es_la_segunda_mitad_del_data_id_en_decimal():
    assert S.cid_de(DATA_ID) == RESPUESTA["place_results"]["data_cid"]


def test_entrada_de_un_lugar_encontrado():
    assert S.entrada_de(DATA_ID, RESPUESTA, "2026-11-17") == {
        "nombre": "Clínica Alemana Vitacura",
        "place_id": "ChIJj18jE9XOYpYRjMZxAI_RVbU",
        "direccion": "Av. Manquehue Nte. 1410, Vitacura, Región Metropolitana",
        "website": "https://www.clinicaalemana.cl/",
        "pais": "Chile",
        "consultado": "2026-11-17"}


def test_sin_country_la_entrada_no_trae_pais():
    """El país es el que dice Maps; si no lo dice, no se deduce de la
    dirección (las chilenas no terminan en «Chile»)."""
    r = json.loads(json.dumps(RESPUESTA))
    del r["place_results"]["country"]
    assert "pais" not in S.entrada_de(DATA_ID, r, "2026-11-17")


def test_sin_website_la_entrada_no_lo_trae():
    r = json.loads(json.dumps(RESPUESTA))
    del r["place_results"]["website"]
    assert "website" not in S.entrada_de(DATA_ID, r, "2026-11-17")


def test_si_maps_devuelve_otro_lugar_no_se_toma_su_nombre():
    otro = "0x9662ced513235f8f:0x1"
    e = S.entrada_de(otro, RESPUESTA, "2026-11-17")
    assert e["nombre"] is None and DATA_ID in e["motivo"], e


def test_sin_lugar_queda_sin_nombre_con_el_error_de_serpapi():
    e = S.entrada_de(DATA_ID, {"error": "Google hasn't returned any results"}, "2026-11-17")
    assert e == {"nombre": None, "motivo": "Google hasn't returned any results",
                 "consultado": "2026-11-17"}


def test_tarjetas_del_texto_y_las_que_solo_estan_en_el_crudo():
    enlace = ("https://www.google.com/maps/dir//X/data=!4m6!4m5!1m1!4e2!1m2!1m1!1s"
              + DATA_ID + "?entry=s")
    solo_crudo = "0x9689dde4b53e197d:0xe0f829de8c974a2d"
    texto = (f"Intro.\n\nLlamar[Cómo llegar]({enlace})[Sitio web](https://x)\n"
             f"\n### References\n\n[0] [Cómo llegar]({enlace})")
    raw = {"text_blocks": [
        {"snippet": "LlamarCómo llegar", "snippet_links": [{"text": "Cómo llegar", "link": enlace}]},
        {"list": [{"text_blocks": [{"snippet_links": [{"text": "Cómo llegar",
            "link": enlace.replace(DATA_ID, solo_crudo)}]}]}]}]}
    filas = S.tarjetas_de_respuesta("r1", texto, json.dumps(raw))
    assert filas == [
        {"response_id": "r1", "origen": "texto", "posicion": 1, "offset": 8, "data_id": DATA_ID},
        {"response_id": "r1", "origen": "crudo", "posicion": 1, "offset": None, "data_id": solo_crudo}]
