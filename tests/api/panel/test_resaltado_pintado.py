"""El color de la mención, MIRADO en Chrome (`resaltado_arnes_panel.mjs`).

El panel corre con su servidor real y el store de ejemplo de
`datos_clase_de_mencion` (la marca `mutual`). Lo que se asevera es lo que la
pantalla muestra, en tema claro y oscuro:

1. En 1.3 y 1.2 la mención toma el color de su clase, con `title`; la leyenda
   va justo debajo de la pregunta, con un color distinto por clase, y el de
   «mixta» es el amarillo de siempre.
2. En las demás preguntas no hay leyenda y el resaltado es el amarillo flúor,
   distinto del de «mixta».
3. El texto resaltado cumple AA (≥ 4,5:1) en los dos temas.
4. A 360 px la leyenda no desborda la página.

**«No pude mirar» no es «está bien»:** sin `node` o sin Chrome el salto dice
por qué, y `PANEL_PINTURA=exigir` lo convierte en fallo.
"""
from __future__ import annotations

import json
import os
import shutil
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import pytest
import uvicorn

from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.navegador import chrome as _chrome
from tests.api.navegador import correr
from tests.api.panel.altas_falsas import resolutor_del_equipo_y_altas
from tests.api.panel.datos_clase_de_mencion import datos
from tests.api.panel.datos_respuestas import BID

RAIZ = Path(__file__).resolve().parents[3]
ARNES = Path(__file__).parent / "resaltado_arnes_panel.mjs"
EXIGIR = os.environ.get("PANEL_PINTURA") == "exigir"
CAPTURAS = os.environ.get("PANEL_RESALTADO_CAPTURAS")
#: El amarillo de siempre (`--marca-mencion`), que pasa a ser el de «mixta».
MIXTA = {"claro": "#fff3b8", "oscuro": "#5a4a12"}
FLUOR = "#f2ff1f"
CLASES = ("positiva", "negativa", "mixta", "neutra")

CASOS = [
    {"nombre": f"{p}-{tema}{'-360' if ancho == 360 else ''}", "marca": BID,
     "plataforma": plat, "pregunta": p, "tema": tema, "ancho": ancho}
    for p, plat in (("1.3", "chatgpt"), ("1.2", "chatgpt"), ("1.1", "gemini"))
    for tema in ("claro", "oscuro")
    for ancho in (1280, 360)
] + [
    # Letra grande del sistema (130 %), a 360 px.
    {"nombre": f"1.3-{tema}-360-letra", "marca": BID, "plataforma": "chatgpt",
     "pregunta": "1.3", "tema": tema, "ancho": 360, "letra": 1.3}
    for tema in ("claro", "oscuro")
] + [
    # La interacción con la leyenda: toque, teclado, Escape, uno a la vez y
    # el globo de la etiqueta del extremo derecho dentro de la ventana.
    {"nombre": f"1.3-claro-interaccion{'-360' if ancho == 360 else ''}", "marca": BID,
     "plataforma": "chatgpt", "pregunta": "1.3", "tema": "claro", "ancho": ancho,
     "interaccion": True}
    for ancho in (1280, 360)
]


def _falta(que: str):
    msg = (f"No se pudo MIRAR el color de la mención: falta {que}. «No pude "
           "mirar» no es «está bien»; PANEL_PINTURA=exigir lo convierte en fallo.")
    if EXIGIR:
        pytest.fail(msg)
    pytest.skip(msg)


@contextmanager
def _servidor():
    app = create_panel_app(
        PanelStoreEstatico(datos()), logos=CatalogoLogos(),
        token_verifier=lambda _t: {"email": "local@ejemplo.org", "email_verified": True},
        resolutor=resolutor_del_equipo_y_altas(()), servir_front=True)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0,
                                           log_level="error"))
    hilo = threading.Thread(target=server.run, daemon=True)
    hilo.start()
    try:
        limite = time.monotonic() + 30
        while not (server.started and server.servers):
            if time.monotonic() > limite:  # pragma: no cover
                raise RuntimeError("uvicorn no arrancó")
            time.sleep(0.05)
        puerto = server.servers[0].sockets[0].getsockname()[1]
        yield f"http://127.0.0.1:{puerto}/panel"
    finally:
        server.should_exit = True
        hilo.join(timeout=20)


@pytest.fixture(scope="module")
def visto(tmp_path_factory) -> dict:
    if not shutil.which("node"):
        _falta("`node` en el PATH")
    if not _chrome():
        _falta("un Chrome/Chromium instalado")
    casos = tmp_path_factory.mktemp("resaltado") / "casos.json"
    casos.write_text(json.dumps(CASOS))
    with _servidor() as url:
        args = ["node", str(ARNES), url, _chrome(), str(casos)]
        if CAPTURAS:
            args += ["--capturas", CAPTURAS]
        proc = correr(args, cwd=RAIZ, capture_output=True, text=True, timeout=300)
    if proc.returncode != 0:
        raise AssertionError(f"el arnés no pudo mirar la página:\n{proc.stderr[-3000:]}")
    v = json.loads(proc.stdout)
    assert not v["errores"], v["errores"]
    return v["casos"]


def _caso(visto, pregunta, tema, ancho=1280) -> dict:
    c = visto[f"{pregunta}-{tema}{'-360' if ancho == 360 else ''}"]
    assert c["hay"], c.get("texto", "")[:300]
    assert c["tema"] == tema
    return c


@pytest.mark.parametrize("tema", ["claro", "oscuro"])
def test_en_1_3_la_mencion_lleva_el_color_y_el_nombre_de_su_clase(visto, tema):
    c = _caso(visto, "1.3", tema)
    assert c["marks"], c
    ley = {i["clases"][1].removeprefix("mencion-"): i for i in c["leyenda"]["items"]}
    for m in c["marks"]:
        assert m["clases"] == ["mencion", "mencion-positiva"], m
        assert m["title"] == "Mención positiva"
        assert m["fondo"] == ley["positiva"]["fondo"], (m, ley["positiva"])


@pytest.mark.parametrize("tema", ["claro", "oscuro"])
def test_en_1_2_la_mencion_negativa_se_pinta_negativa(visto, tema):
    c = _caso(visto, "1.2", tema)
    ley = {i["clases"][1].removeprefix("mencion-"): i for i in c["leyenda"]["items"]}
    assert [m["clases"] for m in c["marks"]] == [["mencion", "mencion-negativa"]]
    assert c["marks"][0]["title"] == "Mención negativa"
    assert c["marks"][0]["fondo"] == ley["negativa"]["fondo"]


@pytest.mark.parametrize("tema", ["claro", "oscuro"])
def test_la_leyenda_es_de_la_pagina_arriba_de_las_respuestas(visto, tema):
    """Una sola por página, fuera de las tarjetas: la primera cosa de la zona
    de respuestas, antes de «Respuesta i de n»."""
    for preg in ("1.3", "1.2"):
        for ancho in (1280, 360):
            c = _caso(visto, preg, tema, ancho)
            ley = c["leyenda"]
            assert ley, (preg, ancho)
            assert c["leyendasEnLaPagina"] == 1, (preg, ancho)
            assert not ley["dentroDeTarjeta"], (preg, ancho)
            assert ley["primeraDeLaZona"] and ley["antesDe"] == "rsp-nav", (preg, ancho, ley)


@pytest.mark.parametrize("tema", ["claro", "oscuro"])
def test_la_leyenda_son_solo_etiquetas_botones_sin_title(visto, tema):
    for preg in ("1.3", "1.2"):
        ley = _caso(visto, preg, tema)["leyenda"]
        assert ley["titulo"] == "Cómo clasificamos esta mención:"
        nombres = [i["nombre"] for i in ley["items"]]
        assert ley["texto"] == ley["titulo"] + "".join(nombres), ley["texto"]
        assert "La IA" not in ley["texto"]
        for i in ley["items"]:
            # La definición ya no va en `title` (habría dos globos): va en el
            # globo propio, que se abre con toque, clic o teclado.
            assert i["title"] is None, i
            assert i["etiqueta"] == "button" and i["tipo"] == "button", i
            assert i["expandida"] == "false" and i["controla"], i


@pytest.mark.parametrize("tema", ["claro", "oscuro"])
def test_la_leyenda_tiene_un_color_por_clase(visto, tema):
    for preg in ("1.3", "1.2"):
        ley = _caso(visto, preg, tema)["leyenda"]
        ids = [i["clases"][1].removeprefix("mencion-") for i in ley["items"]]
        assert ids[:4] == list(CLASES), ids
        assert [i["nombre"] for i in ley["items"][:4]] == [
            "Positiva", "Negativa", "Mixta", "Neutra"]
        fondos = {i["clases"][1]: i["fondo"] for i in ley["items"][:4]}
        assert len(set(fondos.values())) == 4, fondos
        assert fondos["mencion-mixta"] == MIXTA[tema], fondos
    # En 1.3 hay respuestas con menciones sin juicio: no agregan etiqueta.
    for preg in ("1.3", "1.2"):
        assert len(_caso(visto, preg, tema)["leyenda"]["items"]) == 4, preg


@pytest.mark.parametrize("tema", ["claro", "oscuro"])
def test_las_demas_preguntas_sin_leyenda_y_en_amarillo_fluor(visto, tema):
    c = _caso(visto, "1.1", tema)
    assert c["leyenda"] is None and c["leyendasEnLaPagina"] == 0
    assert c["marks"]
    for m in c["marks"]:
        assert m["clases"] == ["mencion", "mencion-general"], m
        assert m["title"] == "Mención de la marca"
        assert m["fondo"] == FLUOR
        assert m["fondo"] != MIXTA[tema]


@pytest.mark.parametrize("tema", ["claro", "oscuro"])
def test_el_texto_resaltado_cumple_aa(visto, tema):
    for preg in ("1.3", "1.2", "1.1"):
        c = _caso(visto, preg, tema)
        for m in c["marks"]:
            assert m["contraste"] >= 4.5, (preg, tema, m)
        # Las muestras de la leyenda son las cuatro clases con su color.
        for i in (c["leyenda"] or {}).get("items", []):
            assert i["contraste"] >= 4.5, (preg, tema, i)


@pytest.mark.parametrize("tema", ["claro", "oscuro"])
def test_las_etiquetas_van_en_una_fila_sin_desbordar(visto, tema):
    """Las cuatro, con su ícono, en UNA fila también a 360 px con letra
    normal, sin desbordar. En escritorio el rótulo va en la misma fila."""
    for preg in ("1.3", "1.2"):
        for ancho in (1280, 360):
            c = _caso(visto, preg, tema, ancho)
            ley = c["leyenda"]
            assert len(ley["items"]) == 4
            assert ley["unaFila"], (preg, ancho, ley["items"])
            assert not ley["desborda"], (preg, tema, ancho)
            assert c["ancho"]["pagina"] <= c["ancho"]["ventana"], (preg, c["ancho"])
        assert _caso(visto, preg, tema)["leyenda"]["tituloEnLaFila"], preg


@pytest.mark.parametrize("tema", ["claro", "oscuro"])
def test_con_letra_al_130_nada_desborda(visto, tema):
    """Con texto grande las etiquetas no caben en una fila a 360 px: pasan a
    la siguiente y nada se sale de la leyenda ni de la página."""
    base = _caso(visto, "1.3", tema, 360)["leyenda"]
    c = visto[f"1.3-{tema}-360-letra"]
    ley = c["leyenda"]
    assert abs(ley["letra"] - base["letra"] * 1.3) < 0.1, (ley["letra"], base["letra"])
    assert len(ley["items"]) == 4
    assert not ley["desborda"], ley
    assert c["ancho"]["pagina"] <= c["ancho"]["ventana"], c["ancho"]
    # Con texto grande las etiquetas pueden pasar a otra fila: lo que no
    # puede pasar es que algo se salga.


@pytest.mark.parametrize("tema", ["claro", "oscuro"])
def test_cada_etiqueta_lleva_el_icono_de_informacion_a_la_derecha(visto, tema):
    for preg in ("1.3", "1.2"):
        for ancho in (1280, 360):
            for i in _caso(visto, preg, tema, ancho)["leyenda"]["items"]:
                ico = i["icono"]
                assert ico, i
                assert ico["dentro"] and ico["alaDerecha"] and ico["alBorde"], i
                assert ico["color"], f"el ícono va con currentColor: {i}"
                assert 8 <= ico["ancho"] <= 20, i


@pytest.mark.parametrize("ancho", [1280, 360])
def test_el_globo_se_abre_con_toque_y_teclado_y_hay_uno_a_la_vez(visto, ancho):
    from segunlaia.api.panel import clase_de_mencion as CM

    r = visto[f"1.3-claro-interaccion{'-360' if ancho == 360 else ''}"]["interaccion"]
    assert r["inicio"]["visibles"] == 0 and set(r["inicio"]["expandidas"]) == {"false"}
    # Cada botón apunta al globo de la leyenda.
    assert len(set(r["inicio"]["controlan"])) == 1 and r["inicio"]["controlan"][0]

    t = r["toque"]
    assert t["visibles"] == 1, t
    assert t["texto"] == CM.DESCRIPCION["positiva"], t
    assert t["expandidas"][0] == "true" and t["describe"][0] == t["idGlobo"], t
    assert t["idGlobo"] == r["inicio"]["controlan"][0]

    o = r["otroToque"]
    assert o["visibles"] == 1, o
    assert o["texto"] == CM.DESCRIPCION["negativa"]
    assert o["expandidas"][:2] == ["false", "true"], o
    assert o["describe"][0] is None, o

    assert r["toqueFuera"]["visibles"] == 0, r["toqueFuera"]
    assert set(r["toqueFuera"]["expandidas"]) == {"false"}

    e = r["extremoDerecho"]
    assert e["visibles"] == 1 and e["texto"] == CM.DESCRIPCION["neutra"], e
    assert e["dentroDeLaVentana"], e["bordes"]
    # Y no por haberse angostado contra el borde: el globo se corre a la
    # izquierda y conserva su ancho.
    assert e["ancho"] >= 160, e["bordes"]
    assert r["segundoToqueCierra"]["visibles"] == 0

    k = r["teclado"]
    assert k["visibles"] == 1 and k["texto"] == CM.DESCRIPCION["mixta"], k
    assert k["expandidas"][2] == "true"
    o2 = r["otraConTeclado"]
    assert o2["visibles"] == 1 and o2["texto"] == CM.DESCRIPCION["neutra"], o2
    assert o2["expandidas"] == ["false", "false", "false", "true"], o2
    x = r["escape"]
    assert x["visibles"] == 0 and x["expandidas"][2] == "false", x
    assert x["foco"] == 2, "Escape cierra sin sacar el foco de la etiqueta"
