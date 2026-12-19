"""Esquema de salida y reglas por sección (C19)."""
import json

import pytest

from apoyo_cualitativa import item_modelo, salida
from segunlaia.cualitativa import esquema, taxonomia as T


def _todas_requeridas(s):
    if s.get("type") == "object":
        assert s["additionalProperties"] is False
        assert set(s["required"]) == set(s["properties"])
        for p in s["properties"].values():
            _todas_requeridas(p)
    for alt in s.get("anyOf", []):
        _todas_requeridas(alt)
    if s.get("type") == "array":
        _todas_requeridas(s["items"])


def test_esquema_cumple_requisitos_de_salida_estructurada():
    _todas_requeridas(esquema.ESQUEMA)
    json.dumps(esquema.ESQUEMA)


def test_salida_valida_conserva_el_orden():
    v = esquema.validar_salida(salida(
        item_modelo(seccion="atributo", tema="precio", signo="-", valor="caro", cita="a"),
        item_modelo(seccion="atributo", tema="solidez", signo="+", valor="sólido", cita="b")),
        "2.2")
    assert [i["orden"] for i in v.items] == [0, 1] and v.descartados == []


@pytest.mark.parametrize("texto", ["no es json", "[]", '{"items": {}}',
                                   '{"items": [], "otra": 1}', '{"items": [{"seccion": "atributo"}]}'])
def test_salida_que_no_es_el_objeto_es_invalida(texto):
    with pytest.raises(esquema.SalidaInvalida):
        esquema.validar_salida(texto, "2.2")


def test_anio_no_entero_es_invalida():
    with pytest.raises(esquema.SalidaInvalida):
        esquema.validar_salida(salida(item_modelo(
            seccion="episodio", tema="regulatorio", valor="x", cita="c", anio="2020")), "3.1")


@pytest.mark.parametrize("reactivo,item,motivo", [
    ("2.2", dict(seccion="queja", tema="precio", valor="x", cita="c"), "seccion queja"),
    ("2.2", dict(seccion="atributo", tema="regulatorio", signo="+", valor="x", cita="c"), "taxonomía de atributos"),
    ("2.2", dict(seccion="atributo", tema="precio", valor="x", cita="c"), "sin signo"),
    ("2.2", dict(seccion="atributo", tema="otro", signo="+", valor="x", cita="c"), "sin tema_libre"),
    ("3.1", dict(seccion="episodio", tema="precio", valor="x", cita="c"), "taxonomía de episodios"),
    ("2.1", dict(seccion="descripcion", campo="fundacion", valor="x", cita="c"), "campo fundacion"),
    ("5.2", dict(seccion="ficha", campo="que_es", valor="x", cita="c"), "campo que_es"),
    ("5.2", dict(seccion="ficha", campo="fundacion", valor="", cita="c"), "valor vacío"),
    ("5.2", dict(seccion="ficha", campo="fundacion", valor="1893", cita=""), "cita vacía"),
])
def test_item_que_viola_su_seccion_se_descarta_y_el_resto_vale(reactivo, item, motivo):
    bueno = {"2.2": dict(seccion="atributo", tema="precio", signo="-", valor="v", cita="c"),
             "3.1": dict(seccion="episodio", tema="regulatorio", valor="v", cita="c"),
             "2.1": dict(seccion="descripcion", campo="que_es", valor="v", cita="c"),
             "5.2": dict(seccion="ficha", campo="gerente_general", valor="v", cita="c")}[reactivo]
    v = esquema.validar_salida(salida(item_modelo(**item), item_modelo(**bueno)), reactivo)
    assert len(v.items) == 1 and v.items[0]["orden"] == 1
    assert len(v.descartados) == 1 and motivo in v.descartados[0][1]


def test_normaliza_campos_que_la_seccion_no_usa():
    v = esquema.validar_salida(salida(
        item_modelo(seccion="queja", tema="precio", signo="+", valor="x", cita="c",
                    campo="fundacion", organismo="CMF", anio=2020, clave="k"),
        item_modelo(seccion="queja", tema="digital", valor="y", cita="d",
                    sujeto="marca", sujeto_nombre="Otro")), "3.3")
    a, b = v.items
    assert a["signo"] == "-" and a["campo"] is None and a["organismo"] is None
    assert a["anio"] is None and a["clave"] is None and a["sujeto"] == "marca"
    assert b["sujeto_nombre"] is None


def test_episodio_conserva_sus_campos_y_descarta_anio_absurdo():
    v = esquema.validar_salida(salida(
        item_modelo(seccion="episodio", tema="regulatorio", valor="multa", cita="c",
                    organismo=" CMF ", anio=2025, monto="UF 1", sujeto="otra_entidad",
                    sujeto_nombre="Banchile"),
        item_modelo(seccion="episodio", tema="regulatorio", valor="m", cita="c", anio=25)), "3.2")
    a, b = v.items
    assert (a["organismo"], a["anio"], a["monto"], a["sujeto"], a["sujeto_nombre"]) == \
        ("CMF", 2025, "UF 1", "otra_entidad", "Banchile")
    assert a["signo"] is None and b["anio"] is None


def test_cada_reactivo_tiene_una_seccion():
    assert set(T.SECCION_DE_REACTIVO) == {"2.1", "2.2", "3.1", "3.2", "3.3", "4.1",
                                          "4.3", "5.1", "5.2"}
    assert T.SECCION_DE_REACTIVO["4.1"] == "conviene"
    with pytest.raises(ValueError):
        esquema.validar_salida(salida(), "1.1")
