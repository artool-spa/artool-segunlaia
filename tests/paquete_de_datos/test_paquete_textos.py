"""Los textos que acompañan al paquete, el percentil publicado y la reescritura
de un paquete existente con el formato vigente."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from segunlaia.paquete_de_datos import esquema as E
from segunlaia.paquete_de_datos.reescribir import reescribir_paquete

MUESTRA = Path(__file__).resolve().parents[1] / "fixtures" / "paquete_muestra"


def test_la_muestra_trae_leame_y_licencia_declarados_en_el_manifiesto():
    man = E.validar_paquete(MUESTRA)
    for ruta in (E.LEAME, E.LICENCIA):
        assert ruta in man["archivos"], ruta
        assert (MUESTRA / ruta).read_text(encoding="utf-8") == E.TEXTOS_DEL_PAQUETE[ruta]
    leame = E.TEXTOS_DEL_PAQUETE[E.LEAME]
    assert "CC BY-NC 4.0" in leame and E.ATRIBUCION in leame and E.URL_DEL_FORMATO in leame
    licencia = E.TEXTOS_DEL_PAQUETE[E.LICENCIA]
    assert E.URL_LICENCIA in licencia and E.ATRIBUCION in licencia
    assert "siguen sujetos a sus propias condiciones" in licencia


def test_un_texto_no_declarado_no_pasa(tmp_path):
    destino = tmp_path / "p"
    shutil.copytree(MUESTRA, destino)
    (destino / "NOTAS.md").write_text("x\n", encoding="utf-8")
    with pytest.raises(E.PaqueteInvalido, match="NOTAS.md"):
        E.validar_paquete(destino)


def test_un_leame_cambiado_no_calza_con_el_manifiesto(tmp_path):
    destino = tmp_path / "p"
    shutil.copytree(MUESTRA, destino)
    (destino / E.LEAME).write_text("otro\n", encoding="utf-8")
    with pytest.raises(E.PaqueteInvalido, match="LEAME.md: sha256 no calza"):
        E.validar_paquete(destino)


def test_el_percentil_publicado_lleva_dos_decimales():
    assert E.percentil_publicado(None) is None
    assert E.percentil_publicado(83.33333333333334) == 83.33
    assert E.DECIMALES_DEL_PERCENTIL == 2


def test_el_validador_acepta_el_percentil_redondeado_y_el_completo():
    def obj(pct):
        return {"puntajes": [
            {"category_id": "c", "brand_id": b, "puntaje": p, "posicion_categoria": pos,
             "empatada_con": [], "percentil_en_categoria": pc}
            for b, p, pos, pc in (("a", 30.0, 1, pct), ("b", 20.0, 2, 50.0), ("x", 10.0, 3, 16.67))]}
    completo = E.puestos_publicados({"a": 30.0, "b": 20.0, "x": 10.0})["a"][2]
    for pct in (completo, E.percentil_publicado(completo)):
        errores: list[str] = []
        E._puestos("v.json", obj(pct), errores)
        assert not [e for e in errores if "puntajes[0]" in e], (pct, errores)
    errores = []
    E._puestos("v.json", obj(completo - 0.01), errores)
    assert any("puntajes[0]: percentil" in e for e in errores)


def test_reescribir_conserva_los_datos_y_agrega_los_textos(tmp_path):
    origen = tmp_path / "origen"
    shutil.copytree(MUESTRA, origen)
    for ruta in (E.LEAME, E.LICENCIA):
        (origen / ruta).unlink()
    man = json.loads((origen / "manifiesto.json").read_text(encoding="utf-8"))
    for ruta in (E.LEAME, E.LICENCIA):
        del man["archivos"][ruta]
    (origen / "manifiesto.json").write_bytes(E.json_canonico(man))
    E.validar_paquete(origen)  # un paquete sin los textos sigue valiendo

    nuevo = reescribir_paquete(origen, tmp_path / "nuevo")
    destino = tmp_path / "nuevo"
    for ruta in (E.LEAME, E.LICENCIA):
        assert ruta in nuevo["archivos"]
    vis = json.loads((destino / "visibilidad.json").read_text(encoding="utf-8"))
    assert all(f["percentil_en_categoria"] is None
               or f["percentil_en_categoria"] == round(f["percentil_en_categoria"], 2)
               for f in vis["puntajes"])
    viejo = json.loads((origen / "manifiesto.json").read_text(encoding="utf-8"))
    for clave in ("generado_at", "pin", "rubros", "guardia_cobertura", "universo"):
        assert nuevo[clave] == viejo[clave], clave
    distintos = {r for r in viejo["archivos"]
                 if (origen / r).read_bytes() != (destino / r).read_bytes()}
    assert not distintos, distintos
