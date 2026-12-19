"""Re-verificación de citas desde la salida guardada (sin llamar al modelo).
Respuestas de ejemplo escritas a mano; salidas del modelo armadas en cada test."""
import importlib.util
from pathlib import Path

from apoyo_cualitativa import item_modelo, salida, respuestas_de_ejemplo, una  # noqa: F401
from segunlaia.cualitativa import citas, filas as F

RAIZ = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("reverificar_citas_cualitativas",
                                               RAIZ / "scripts" / "reverificar_citas_cualitativas.py")
RV = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(RV)
V = "xc1-abcdefabcdef"


def _guardado(r, texto, viejas_verif=None):
    """Las filas como quedaron escritas con el verificador anterior."""
    fr, fi = F.filas(r, F.Resultado(tipo="succeeded", stop_reason="end_turn", texto=texto), V, "t")
    for it, vv in zip(fi, viejas_verif or []):
        if vv:
            it.update(verificacion=vv, pos_char=None, largo=None, cita_modelo=None)
        it["verificador_version"] = None
    fr["salida_cruda"] = texto
    fr["n_citas_no_encontradas"] = sum(1 for it in fi if it["verificacion"] == citas.NO_ENCONTRADA)
    return fr, fi


def test_recupera_una_cita_con_escape_y_marca_la_version(una):
    r = una("3.3")
    frag = r.answer_text[200:260].strip()
    texto = salida(item_modelo(seccion="queja", tema="precio", valor="x", cita=frag + "</cita>"),
                   item_modelo(seccion="queja", tema="digital", valor="y", cita="no está en el texto"))
    fr, fi = _guardado(r, texto, viejas_verif=["no_encontrada", None])
    ci, cr, trans, prob = RV.reverificar([fr], fi, {r.response_id: r.answer_text}, V)
    assert prob == []
    assert trans[("queja", "no_encontrada", "exacta")] == 1
    assert trans[("queja", "no_encontrada", "no_encontrada")] == 1
    assert {c["verificador_version"] for c in ci} == {"cv2"} and len(ci) == 2
    assert cr == [{"response_id": r.response_id, "extractor_version": V, "n_citas_no_encontradas": 1}]


def test_salida_que_no_reconstruye_los_mismos_items_aborta(una):
    r = una("3.3")
    texto = salida(item_modelo(seccion="queja", tema="precio", valor="x", cita="a"))
    fr, fi = _guardado(r, texto)
    fi.append(dict(fi[0], item_id="otro"))
    _, _, _, prob = RV.reverificar([fr], fi, {r.response_id: r.answer_text}, V)
    assert prob == [r.response_id]


def test_respuestas_no_ok_no_se_tocan(una):
    r = una("3.3")
    fr, fi = _guardado(r, salida())
    fr["estado"] = "truncada"
    ci, cr, trans, prob = RV.reverificar([fr], [], {}, V)
    assert (ci, cr, prob, sum(trans.values())) == ([], [], [], 0)


def test_resumen_dice_si_alguna_deja_de_encontrarse():
    from collections import Counter
    t = Counter({("queja", "exacta", "no_encontrada"): 1})
    assert "ítems que dejarían de encontrarse: 1" in RV.resumen(t, [], [], [])


def test_ejecutar_exige_la_cifra_del_seco():
    import pytest
    with pytest.raises(SystemExit):
        RV.main(["--run-id", "x", "--ejecutar"])
