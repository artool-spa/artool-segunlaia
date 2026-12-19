"""`--recoger --seco`: baja y parsea lo terminado, cuenta y NO escribe.

Nada acá llama a un proveedor ni a BigQuery: el estado y la recolección de los
proveedores son dobles, y `PBQ.escribir` es un doble que registra (o falla, en
modo seco, si se lo llama).

Lo que se fija:
* con `--seco` no se escribe ni una fila, y se informan las filas NUEVAS (las
  que el anti-join `ya_pagado` no tenía), no las releídas;
* sin `--seco` se escribe lo mismo que el modo seco había contado;
* `main(["--recoger", "--seco", ...])` llega a `recoger`, no al plan del
  despacho (antes de este cambio `--seco` ganaba y `--recoger` se ignoraba).
"""
from __future__ import annotations

import json

import pytest

from segunlaia.scoring import polaridad as P
from segunlaia.scoring import polaridad_batch as PB
from segunlaia.scoring import polaridad_bq as PBQ
from scripts import polaridad_piloto as PP

M6 = "alias-v6+u-aaaaaaaaaaaa"
ETIQ = "lote-de-prueba"


def _caso(rid):
    texto = "Hola acme y beta " + "x" * 30
    ms = tuple(P.MencionCaso(brand_id=b, marca_nombre=b, mencion=b,
                             pos_char=p, mencion_id=f"{rid}-{b}")
               for b, p in (("acme", 6), ("beta", 13)))
    return P.RespuestaCaso(response_id=rid, run_id=PP.RUN_ID,
                           reactivo_id="1.3", platform="chatgpt",
                           categoria="cat-a", answer_text=texto,
                           menciones=ms, matcher_version=M6)


@pytest.fixture
def mundo(monkeypatch, tmp_path):
    juez = P.JUECES_PILOTO[0]
    casos = [_caso("r1"), _caso("r2")]
    visto = {"escrito": []}
    salida = json.dumps({"menciones": [
        {"i": 1, "polaridad": "positivo", "no_es_la_marca": False},
        {"i": 2, "polaridad": "neutral", "no_es_la_marca": False}]})

    # El archivo de ids vive en un directorio temporal, no en `entregables/`.
    (tmp_path / "entregables").mkdir()
    (tmp_path / PP.ARCHIVO_BATCHES).write_text(json.dumps({
        f"{juez.identidad}|{ETIQ}": {"id": "b1", "estado": "x",
                                     "respuestas": 2,
                                     "proveedor": juez.proveedor,
                                     "modelo": juez.modelo,
                                     "etiqueta": ETIQ}}))
    monkeypatch.setattr(PP, "RAIZ", tmp_path)
    monkeypatch.setattr(PP, "traer", lambda reactivos, matcher: casos)
    # r1/acme ya estaba pagado para este juez: no es una fila nueva.
    ya = (P.ancla_id(PP.RUN_ID, "r1", "acme", 6), P.juez_version(juez))
    monkeypatch.setattr(PP, "ya_pagado", lambda c: {ya})
    monkeypatch.setattr(PP, "secreto", lambda nombre: "clave-falsa")
    monkeypatch.setattr(PB, "ESTADO", {juez.proveedor:
                        lambda clave, bid: ("ok", True, object())})
    monkeypatch.setattr(PB, "RECOLECCION", {juez.proveedor:
                        lambda clave, crudo: {
                            r: (salida, {}, "modelo-efectivo")
                            for r in ("r1", "r2")}})
    monkeypatch.setattr(PBQ, "escribir",
                        lambda c, p, d, filas: visto["escrito"].extend(filas)
                        or len(filas))
    import google.cloud.bigquery as bq
    monkeypatch.setattr(bq, "Client", lambda project=None: object())
    visto["juez"] = juez
    return visto


def _args(**kw):
    base = dict(matcher_version=M6, solo_faltantes_indice=False, seco=False,
                reactivos=["1.3"], etiqueta=ETIQ)
    base.update(kw)
    return type("A", (), base)()


def test_seco_no_escribe_y_cuenta_solo_las_nuevas(mundo, capsys):
    rc = PP.recoger(_args(seco=True))
    out = capsys.readouterr().out
    assert rc == 0
    assert mundo["escrito"] == []
    # 2 respuestas x 2 menciones = 4 leídas; 1 ya pagada -> 3 nuevas
    assert "4 filas leídas, 3 nuevas" in out
    assert "3 se escribirían" in out and "ninguna escrita" in out


def test_sin_seco_escribe_las_filas_leidas(mundo, capsys):
    rc = PP.recoger(_args(seco=False))
    assert rc == 0
    assert len(mundo["escrito"]) == 4
    assert "filas escritas" in capsys.readouterr().out


def test_main_recoger_seco_va_a_recoger_y_no_al_plan(mundo, capsys):
    rc = PP.main(["--recoger", "--seco", "--reactivos", "1.3",
                  "--etiqueta", ETIQ, "--matcher-version", M6])
    out = capsys.readouterr().out
    assert rc == 0
    assert "PLAN" not in out and "filas leídas" in out
    assert mundo["escrito"] == []


def test_main_seco_solo_sigue_siendo_el_plan_del_despacho(monkeypatch, capsys):
    llamado = []
    monkeypatch.setattr(PP, "despachar", lambda a: llamado.append(a) or 0)
    monkeypatch.setattr(PP, "recoger", lambda a: pytest.fail("no debía"))
    assert PP.main(["--seco", "--matcher-version", M6]) == 0
    assert len(llamado) == 1
