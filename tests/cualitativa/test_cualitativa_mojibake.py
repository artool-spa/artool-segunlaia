"""Mojibake en la salida del extractor (C19): se repara o se descarta, nunca se escribe roto.

Casos tomados de producción (2026-12-03, beta-v1-20261119): UTF-8 leído como
cp1250, latin-2 y cp1256. El `answer_text` de origen nunca venía roto.
"""
import pytest

from apoyo_cualitativa import item_modelo, salida, una, respuestas_de_ejemplo  # noqa: F401
from segunlaia.cualitativa import filas as F, mojibake as M

V = "xc1-abcdefabcdef"
AHORA = "2026-12-03T00:00:00+00:00"


def _ok(texto):
    return F.Resultado(tipo="succeeded", stop_reason="end_turn", texto=texto,
                       modelo="claude-sonnet-5-5", lote_id="lote1")


def _roto(texto, enc="cp1250"):
    """El texto tal como lo escribió el modelo: sus bytes UTF-8 leídos con `enc`."""
    return texto.encode("utf-8").decode(enc)


@pytest.mark.parametrize("roto,sano", [
    ("sĂ­ vale la pena", "sí vale la pena"),                 # í conserva el U+00AD
    ("operaciĂłn, reseĂ±as, quĂ© bonos", "operación, reseñas, qué bonos"),
    ("Ășnica", "única"),                                       # Ăș (ș con coma)
    ("estĂĄ ", "está "),                                       # Ą es A1 en latin-2 (A5 en cp1250 daría «å»)
    ("Ăąo", "ño"),                                            # ą es B1 en latin-2
    ("cayأ³ y se ampliأ³ el dأ©ficit", "cayó y se amplió el déficit"),   # cp1256
    ("“horas”".encode("utf-8").decode("cp1256"), "“horas”"),   # caso real de bcg: â€œ … â€‌
    ("ya está bien: ñ ó í", "ya está bien: ñ ó í"),           # sano: no se toca
])
def test_reparar_recupera_exacto(roto, sano):
    assert M.reparar(roto) == (sano, True)


@pytest.mark.parametrize("roto", [
    "logĂstica",        # a la «í» le falta su U+00AD: no se adivina
    "Ă rea",            # a la «Á» le falta el 0x81
    "roto Ăx",
    "â€œholaâ€",   # comilla a medias: hay residuo
])
def test_lo_que_pierde_un_byte_no_se_adivina(roto):
    assert M.reparar(roto)[1] is False


def test_reparar_item_reporta_el_campo_irrecuperable():
    it = item_modelo(valor="operaciĂłn", clave="logĂstica")
    out, motivo = M.reparar_item(it)
    assert out is it and motivo == "mojibake irrecuperable en clave"
    out, motivo = M.reparar_item(item_modelo(valor="operaciĂłn", clave="ok"))
    assert motivo is None and out["valor"] == "operación" and out["clave"] == "ok"


def _frag_con_acento(r):
    t = r.answer_text
    i = next(k for k, ch in enumerate(t) if ch in "óéíáñ" and k > 60)
    return t[i - 40:i + 40].strip()


def test_valor_y_cita_rotos_se_escriben_sanos_y_la_cita_verifica_exacta(una):
    r = una("3.2")
    frag = _frag_con_acento(r)
    fr, fi = F.filas(r, _ok(salida(item_modelo(
        seccion="episodio", tema="regulatorio", valor=_roto("multa por operación", "cp1250"),
        cita=_roto(frag), anio=2024))), V, AHORA)
    assert fr["n_items"] == 1 and fr["n_items_descartados"] == 0
    f = fi[0]
    assert f["valor"] == "multa por operación"
    assert f["cita"] == frag and f["verificacion"] == "exacta"
    assert f["cita_modelo"] is None            # tras reparar coincide con la verificada
    assert fr["n_citas_no_encontradas"] == 0


def test_item_irrecuperable_se_descarta_con_su_motivo_y_los_demas_conservan_su_orden(una):
    r = una("3.2")
    frag = r.answer_text[100:200].strip()
    fr, fi = F.filas(r, _ok(salida(
        item_modelo(seccion="episodio", tema="regulatorio", valor="logĂstica rota", cita=frag, anio=2024),
        item_modelo(seccion="episodio", tema="regulatorio", valor="sano", cita=frag, anio=2024))),
        V, AHORA)
    assert fr["n_items"] == 1 and fr["n_items_descartados"] == 1
    assert "0: mojibake irrecuperable en valor" in fr["detalle_error"]
    assert fi[0]["orden"] == 1 and fi[0]["item_id"] == F.item_id(r.response_id, V, 1)
    assert not any("Ă" in str(v) for f in fi for v in f.values())


def test_el_texto_sano_pasa_intacto(una):
    r = una("3.2")
    frag = _frag_con_acento(r)
    fr, fi = F.filas(r, _ok(salida(item_modelo(
        seccion="episodio", tema="regulatorio", valor="multa por operación y reseñas",
        cita=frag, anio=2024))), V, AHORA)
    assert fi[0]["valor"] == "multa por operación y reseñas" and fi[0]["cita"] == frag
