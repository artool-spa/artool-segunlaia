"""De la salida del modelo a las filas de C19."""
import pytest

from apoyo_cualitativa import item_modelo, salida, respuestas_de_ejemplo, una  # noqa: F401
from segunlaia.cualitativa import bq as XB, filas as F

V = "xc1-abcdefabcdef"
AHORA = "2026-10-18T00:00:00+00:00"


def _ok(texto):
    return F.Resultado(tipo="succeeded", stop_reason="end_turn", texto=texto,
                       modelo="claude-sonnet-5-5", lote_id="lote1",
                       tokens_entrada=10, tokens_salida=5, costo_usd=0.001)


def test_respuesta_con_cita_exacta_y_una_inventada(una):
    r = una("3.2")
    frag = r.answer_text[100:200].strip()
    fr, fi = F.filas(r, _ok(salida(
        item_modelo(seccion="episodio", tema="regulatorio", valor="multa", cita=frag, anio=2024),
        item_modelo(seccion="episodio", tema="regulatorio", valor="otra", cita="Multa inventada de UF 999."))),
        V, AHORA)
    assert fr["estado"] == "ok" and fr["n_items"] == 2 and fr["n_citas_no_encontradas"] == 1
    a, b = fi
    assert a["verificacion"] == "exacta"
    assert r.answer_text[a["pos_char"] - 1: a["pos_char"] - 1 + a["largo"]] == a["cita"]
    assert b["verificacion"] == "no_encontrada" and b["pos_char"] is None
    assert a["item_id"] == F.item_id(r.response_id, V, 0) != b["item_id"]
    assert a["con_fuente"] == r.con_fuente and a["run_id"] == r.run_id


def test_item_id_es_determinista_y_depende_de_la_version():
    assert F.item_id("r", V, 0) == F.item_id("r", V, 0)
    assert F.item_id("r", V, 0) != F.item_id("r", "xc1-000000000000", 0)
    assert F.item_id("r", V, 0) != F.item_id("r", V, 1)


@pytest.mark.parametrize("res,estado", [
    (F.Resultado(tipo="errored", detalle="errored: overloaded"), "error"),
    (F.Resultado(tipo="expired"), "error"),
    (F.Resultado(tipo="canceled"), "error"),
    (F.Resultado(tipo="succeeded", stop_reason="refusal", texto=None), "rechazada"),
    (F.Resultado(tipo="succeeded", stop_reason="max_tokens", texto='{"items": ['), "truncada"),
    (F.Resultado(tipo="succeeded", stop_reason="end_turn", texto="no json"), "invalida"),
])
def test_estado_segun_el_resultado(una, res, estado):
    fr, fi = F.filas(una("2.2"), res, V, AHORA)
    assert fr["estado"] == estado and fi == [] and fr["n_items"] == 0


def test_descartados_se_cuentan_y_se_explican(una):
    r = una("2.2")
    frag = r.answer_text[50:120].strip()
    fr, fi = F.filas(r, _ok(salida(
        item_modelo(seccion="queja", tema="precio", valor="x", cita=frag),
        item_modelo(seccion="atributo", tema="precio", signo="-", valor="y", cita=frag))), V, AHORA)
    assert fr["n_items_descartados"] == 1 and fr["n_items"] == 1
    assert "0: seccion queja" in fr["detalle_error"]
    assert fi[0]["orden"] == 1


def test_solo_error_no_esta_pagado():
    assert F.PAGADOS == {"ok", "invalida", "rechazada", "truncada"}


def test_las_filas_tienen_exactamente_las_columnas_de_la_tabla(una):
    r = una("2.2")
    fr, fi = F.filas(r, _ok(salida(item_modelo(
        seccion="atributo", tema="precio", signo="-", valor="y", cita="zzz"))), V, AHORA)
    assert set(fr) == {n for n, *_ in XB.ESQUEMA_RESPUESTAS}
    assert set(fi[0]) == {n for n, *_ in XB.ESQUEMA_ITEMS}


def test_cita_modelo_solo_si_difiere():
    from segunlaia.cualitativa.filas import Respuesta
    r = Respuesta("r" * 64, "run", "b", "gemini", "2.2", "base", True, "p",
                  "El **banco** es sólido.", False)
    fr, fi = F.filas(r, _ok(salida(
        item_modelo(seccion="atributo", tema="solidez", signo="+", valor="s", cita="El banco es sólido."),
        item_modelo(seccion="atributo", tema="solidez", signo="+", valor="s", cita="es sólido."))), V, AHORA)
    assert fi[0]["verificacion"] == "normalizada" and fi[0]["cita"] == "El **banco** es sólido."
    assert fi[0]["cita_modelo"] == "El banco es sólido."
    assert fi[1]["cita_modelo"] is None


def test_n_citas_no_encontradas_cuenta_solo_las_inventadas(una):
    r = una("2.2")
    a, b = r.answer_text[10:60].strip(), r.answer_text[100:160].strip()
    fr, _ = F.filas(r, _ok(salida(
        item_modelo(seccion="atributo", tema="precio", signo="-", valor="x", cita=a),
        item_modelo(seccion="atributo", tema="precio", signo="-", valor="y", cita=b),
        item_modelo(seccion="atributo", tema="precio", signo="-", valor="z", cita="no está"))), V, AHORA)
    assert (fr["n_items"], fr["n_citas_no_encontradas"]) == (3, 1)


def test_cada_item_lleva_la_version_del_verificador(una):
    r = una("2.2")
    _, fi = F.filas(r, _ok(salida(item_modelo(seccion="atributo", tema="precio", signo="-",
                                              valor="y", cita="zzz"))), V, AHORA)
    assert fi[0]["verificador_version"] == "cv2"
