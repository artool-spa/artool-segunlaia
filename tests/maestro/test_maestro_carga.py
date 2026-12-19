"""Cargar una instantánea: o la pedida, verificada, o un error
(docs/diseno-maestro-marcas.md §3). Sin red: el cliente de Firestore es un
doble con la forma `collection(..).document(..).get()` → snapshot con
`exists` y `to_dict()`, la del SDK."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from google.api_core import exceptions as g

from segunlaia.config import load_alpha_brands, load_alpha_categories
from segunlaia.maestro import (
    FuenteFirestore,
    FuenteFixture,
    Instantanea,
    InstantaneaAlterada,
    InstantaneaNoDisponible,
    cargar_instantanea,
    escribir_fixture,
)
from segunlaia.maestro.carga import COLECCION, ESPERAS

DATA = Path(__file__).resolve().parents[2] / "data"


@pytest.fixture(scope="module")
def inst():
    cats = load_alpha_categories(DATA / "categories.alpha.yaml")
    return Instantanea.desde_universo(
        load_alpha_brands(DATA / "brands.alpha.yaml", cats), cats)


class _Snap:
    def __init__(self, doc):
        self._doc = doc
        self.exists = doc is not None

    def to_dict(self):
        return self._doc


class _Cliente:
    """Responde con `respuestas` en orden: una excepción se lanza, un dict o
    None es el documento (None = no existe)."""

    def __init__(self, *respuestas):
        self.respuestas = list(respuestas)
        self.pedidos: list[tuple[str, str]] = []

    def collection(self, nombre):
        cliente = self

        class _Col:
            def document(self, id_):
                class _Doc:
                    def get(self_inner):
                        cliente.pedidos.append((nombre, id_))
                        r = cliente.respuestas.pop(0)
                        if isinstance(r, BaseException):
                            raise r
                        return _Snap(r)
                return _Doc()
        return _Col()


def test_lee_de_la_coleccion_de_instantaneas_y_verifica(inst):
    cli = _Cliente(inst.a_documento())
    otra = cargar_instantanea(inst.id, FuenteFirestore(cli, dormir=lambda s: None))
    assert cli.pedidos == [("segunlaia_universos", inst.id)], (
        "la colección es la del diseño (§2), no la del POC (segunlaia_brands)")
    assert COLECCION == "segunlaia_universos"
    assert otra.id == inst.id and list(otra.marcas) == list(inst.marcas)


def test_reintenta_cinco_veces_con_las_esperas_declaradas(inst):
    esperas = []
    cli = _Cliente(*[g.ServiceUnavailable("caído")] * 5, inst.a_documento())
    otra = cargar_instantanea(inst.id, FuenteFirestore(cli, dormir=esperas.append))
    assert otra.id == inst.id
    assert esperas == [1.0, 2.0, 4.0, 8.0, 16.0], (
        "un intento y 5 reintentos, con espera exponencial (31 s en total)")
    assert len(cli.pedidos) == 6


def test_despues_de_los_reintentos_no_arranca(inst):
    esperas = []
    cli = _Cliente(*[g.DeadlineExceeded("lento")] * 6, inst.a_documento())
    with pytest.raises(InstantaneaNoDisponible, match="6 intentos"):
        cargar_instantanea(inst.id, FuenteFirestore(cli, dormir=esperas.append))
    assert len(cli.pedidos) == 6 and sum(esperas) == 31.0
    assert len(cli.respuestas) == 1, "no hubo un séptimo intento"


@pytest.mark.parametrize("error", [
    ConnectionError("red"), TimeoutError("t"), g.InternalServerError("x"),
    g.Aborted("x"), g.ResourceExhausted("x"),
])
def test_toda_falla_transitoria_se_reintenta(inst, error):
    cli = _Cliente(error, inst.a_documento())
    assert cargar_instantanea(
        inst.id, FuenteFirestore(cli, dormir=lambda s: None)).id == inst.id
    assert len(cli.pedidos) == 2


def test_si_no_existe_falla_sin_reintentar(inst):
    esperas = []
    cli = _Cliente(None, inst.a_documento())
    with pytest.raises(InstantaneaNoDisponible, match="no existe"):
        cargar_instantanea(inst.id, FuenteFirestore(cli, dormir=esperas.append))
    assert esperas == [] and len(cli.pedidos) == 1


def test_un_error_no_transitorio_no_se_reintenta(inst):
    esperas = []
    cli = _Cliente(g.PermissionDenied("sin permiso"), inst.a_documento())
    with pytest.raises(InstantaneaNoDisponible, match="no se reintenta"):
        cargar_instantanea(inst.id, FuenteFirestore(cli, dormir=esperas.append))
    assert esperas == [] and len(cli.pedidos) == 1


def test_documento_de_otra_version_no_se_sirve(inst):
    # Firestore devuelve un documento válido, pero de otra instantánea (por
    # ejemplo, porque alguien lo sobrescribió): no se acepta.
    doc = inst.a_documento()
    doc["marcas"][0]["aliases"] = doc["marcas"][0]["aliases"] + ["Nuevo"]
    otra = Instantanea.desde_filas(doc["marcas"], doc["categorias"])
    cli = _Cliente(otra.a_documento())
    with pytest.raises(InstantaneaAlterada, match="id pedido"):
        cargar_instantanea(inst.id, FuenteFirestore(cli, dormir=lambda s: None))


def test_id_mal_formado_se_rechaza_antes_de_leer(inst):
    cli = _Cliente(inst.a_documento())
    with pytest.raises(ValueError, match="no es un id"):
        cargar_instantanea("u-bb8ab51319ab", FuenteFirestore(cli))
    assert cli.pedidos == []


def test_fixture_ida_y_vuelta(inst, tmp_path):
    ruta = escribir_fixture(inst, tmp_path)
    assert ruta.name == f"{inst.id}.json"
    otra = cargar_instantanea(inst.id, FuenteFixture(tmp_path))
    assert list(otra.marcas) == list(inst.marcas)
    assert list(otra.categorias) == list(inst.categorias)


def test_fixture_editado_a_mano_falla(inst, tmp_path):
    ruta = escribir_fixture(inst, tmp_path)
    doc = json.loads(ruta.read_text(encoding="utf-8"))
    doc["marcas"][0]["name"] = "Editado"
    ruta.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(InstantaneaAlterada, match="no se verifica"):
        cargar_instantanea(inst.id, FuenteFixture(tmp_path))


def test_fixture_ausente(tmp_path, inst):
    with pytest.raises(InstantaneaNoDisponible, match="no hay fixture"):
        cargar_instantanea(inst.id, FuenteFixture(tmp_path))


def test_fixture_que_no_es_json(tmp_path, inst):
    (tmp_path / f"{inst.id}.json").write_text("{", encoding="utf-8")
    with pytest.raises(InstantaneaAlterada, match="JSON"):
        cargar_instantanea(inst.id, FuenteFixture(tmp_path))


def test_las_esperas_declaradas_son_las_del_diseno():
    assert ESPERAS == (1.0, 2.0, 4.0, 8.0, 16.0)
