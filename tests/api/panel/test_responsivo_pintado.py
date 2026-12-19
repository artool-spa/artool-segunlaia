"""El panel MIRADO a seis anchos: teléfono (360, 390), tableta (700, 768, 1024) y
escritorio (1366).

Por cada ancho, la portada, el rubro, la ficha con su zona cualitativa, las
respuestas de la IA y el login (`responsivo_arnes_panel.mjs`). Lo que se
asevera es el contrato del diseño responsivo de la réplica: nada se sale por
los lados, la cabecera cabe (menú hasta 760 px, sin «historia» hasta 860), los
rankings del rubro se deslizan hasta 900, la franja parte acercada solo en el
teléfono, la letra de los gráficos no baja de 11 px desde la tableta y la
ficha va plegada solo en el teléfono.

Sin `node` o sin Chrome se salta diciendo por qué; `PANEL_RESPONSIVO=exigir`
lo vuelve fallo. `PANEL_RESPONSIVO_CAPTURAS=<dir>` guarda las capturas.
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

from tests.api.navegador import chrome as _chrome
from tests.api.navegador import correr
from tests.api.panel import datos_ficha as F

RAIZ = Path(__file__).resolve().parents[3]
ARNES = Path(__file__).parent / "responsivo_arnes_panel.mjs"
EXIGIR = os.environ.get("PANEL_RESPONSIVO") == "exigir"
CAPTURAS = os.environ.get("PANEL_RESPONSIVO_CAPTURAS")

TELEFONOS = (360, 390)
TABLETAS = (700, 768, 1024)
ANCHOS = (*TELEFONOS, *TABLETAS, 1366)
PAGINAS = ("portada", "rubro", "ficha", "respuestas", "login")
# Los cortes del diseño (los mismos de `rubros.css` y `rubros.js`).
TELEFONO, MENU, SIN_HISTORIA, RANKINGS_DESLIZABLES = 620, 760, 860, 900


def _falta(que: str):
    msg = f"No se pudo MIRAR el panel a varios anchos: falta {que}. PANEL_RESPONSIVO=exigir lo convierte en fallo."
    if EXIGIR:
        pytest.fail(msg)
    pytest.skip(msg)


@contextmanager
def _servidor():
    server = uvicorn.Server(uvicorn.Config(F.servidor_de_ficha(True), host="127.0.0.1", port=0, log_level="error"))
    hilo = threading.Thread(target=server.run, daemon=True)
    hilo.start()
    try:
        limite = time.monotonic() + 30
        while time.monotonic() < limite and not (server.started and server.servers):
            time.sleep(0.05)
        yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}/panel"
    finally:
        server.should_exit = True
        hilo.join(timeout=20)


@pytest.fixture(scope="module")
def visto() -> dict:
    if not shutil.which("node"):
        _falta("`node` en el PATH")
    if not _chrome():
        _falta("un Chrome/Chromium instalado")
    with _servidor() as url:
        args = ["node", str(ARNES), url, _chrome(), F.BID, F.CID]
        if CAPTURAS:
            Path(CAPTURAS).mkdir(parents=True, exist_ok=True)
            args += ["--capturas", CAPTURAS]
        proc = correr(args, cwd=RAIZ, capture_output=True, text=True, timeout=600)
    if proc.returncode != 0:
        raise AssertionError(f"el arnés no pudo mirar el panel:\n{proc.stderr[-3000:]}")
    return json.loads(proc.stdout)


def _w(visto, w: int) -> dict:
    return visto["anchos"][str(w)]


def test_la_pagina_no_lanza_errores(visto) -> None:
    assert visto["errores"] == []


@pytest.mark.parametrize("pagina", PAGINAS)
@pytest.mark.parametrize("w", ANCHOS)
def test_nada_se_sale_por_los_lados(visto, w, pagina) -> None:
    d = _w(visto, w)[pagina]["desborde"]
    assert d["sobra"] <= 0 and d["fuera"] == [], (w, pagina, d)


@pytest.mark.parametrize("pagina", ("portada", "rubro", "ficha", "respuestas"))
@pytest.mark.parametrize("w", ANCHOS)
def test_la_cabecera_cabe_y_el_logo_no_se_sale(visto, w, pagina) -> None:
    c = _w(visto, w)[pagina]["cabecera"]
    assert c["logo"]["l"] >= 0 and c["logo"]["r"] <= w, (w, pagina, c)
    assert c["piezasDentro"], (w, pagina, c)




@pytest.mark.parametrize("w", ANCHOS)
def test_los_rankings_del_rubro_se_deslizan_hasta_900(visto, w) -> None:
    r = _w(visto, w)["rubro"]
    assert r["flujo"].startswith("column") is (w <= RANKINGS_DESLIZABLES), r
    assert (r["desliza"] > 0) is (w <= RANKINGS_DESLIZABLES), r


@pytest.mark.parametrize("w", ANCHOS)
def test_el_buscador_del_rubro_en_el_telefono_dice_que_se_desliza_y_no_hace_zoom(visto, w) -> None:
    r = _w(visto, w)["rubro"]
    if w <= TELEFONO:
        assert r["buscador"].endswith("marcas: busca aquí o desliza abajo."), r
        assert r["letraBuscador"] >= 16, r     # con menos, el iPhone acerca la página al tocarlo
    else:
        assert r["buscador"] == "Buscar marca", r


@pytest.mark.parametrize("w", ANCHOS)
def test_la_franja_parte_acercada_solo_en_el_telefono(visto, w) -> None:
    assert _w(visto, w)["ficha"]["zoom"] == ("×2,4" if w <= TELEFONO else "×1")


@pytest.mark.parametrize("w", (*TABLETAS, 1366))
def test_desde_la_tableta_ningun_texto_de_los_graficos_baja_de_11_px(visto, w) -> None:
    assert _w(visto, w)["ficha"]["letraMinima"] >= 10.9, _w(visto, w)["ficha"]


@pytest.mark.parametrize("w", ANCHOS)
def test_ningun_titulo_de_la_cabecera_del_indice_se_parte_a_mitad_de_palabra(visto, w) -> None:
    """«CONFIABILIDAD» y «RECOMENDACIÓN» enteras junto al puesto «de las N
    mencionadas», también a 360 y 390 px: la letra del título baja en ≤ 400 px."""
    assert _w(visto, w)["ficha"]["titulosPartidos"] == [], _w(visto, w)["ficha"]


@pytest.mark.parametrize("w", ANCHOS)
def test_la_ficha_segun_las_ia_va_plegada_solo_en_el_telefono(visto, w) -> None:
    f = _w(visto, w)["ficha"]
    assert f["datos"] > 0
    if w <= TELEFONO:
        assert f["verRespuestas"] == f["datos"] and f["respuestasAbiertas"] == 0, f
    else:
        assert f["verRespuestas"] == 0 and f["respuestasAbiertas"] == f["datos"], f


@pytest.mark.parametrize("w", ANCHOS)
def test_las_filas_de_la_zona_cualitativa_se_deslizan_con_pista_o_flechas(visto, w) -> None:
    f = _w(visto, w)["ficha"]
    if w <= TELEFONO:
        assert f["pistasCualitativa"] > 0 and not f["flechasCitas"], f
    else:
        assert f["pistasCualitativa"] == 0 and f["flechasCitas"], f
    assert f["lentes"] == ["true", "false", "false"], f


@pytest.mark.parametrize("w", ANCHOS)
def test_los_puntos_de_atributos_se_ven_sin_desborde_y_con_una_parada_de_tab_por_fila(visto, w) -> None:
    f = _w(visto, w)["ficha"]
    assert f["filasDePuntos"] > 0 and f["puntosTotales"] > 0, f
    assert f["puntosVisibles"] == f["puntosTotales"], f          # ninguno oculto ni sin caja
    assert not f["desbordePuntos"], f                            # ni fuera de la pantalla ni con scroll horizontal
    assert f["paradasPorFila"] == [1] * f["filasDePuntos"], f    # una parada de Tab por fila


@pytest.mark.parametrize("w", ANCHOS)
def test_la_cita_de_un_punto_flota_con_x_en_el_telefono_y_queda_debajo_en_los_demas_anchos(visto, w) -> None:
    c = _w(visto, w)["citaDePunto"]
    assert c["visible"], c
    assert c["indicacionAntes"] is True and c["indicacionDespues"] is False, c   # «Elige un punto…» se ve y se va al elegir
    if w <= TELEFONO:
        assert c["posicion"] == "fixed" and c["dentroDeLaPantalla"] and c["sobreElGrafico"], c
        assert c["xVisible"] and c["xEnLaEsquina"] and c["xAncho"] >= 36 and c["etiquetaX"] == "Cerrar", c
        assert c["focoEnLaTarjeta"], c
    else:
        assert c["posicion"] != "fixed" and c["debajoDelGrafico"] and not c["xVisible"], c


@pytest.mark.parametrize("w", ANCHOS)
def test_en_el_telefono_la_x_y_escape_cierran_la_tarjeta_y_devuelven_el_foco_al_punto(visto, w) -> None:
    c = _w(visto, w)["cierreDePunto"]
    if w > TELEFONO:
        return      # en los demás anchos la cita no se cierra: no hay X ni Escape
    assert c["cerradaConX"] and c["marcadosTrasX"] == 0 and c["focoVuelveTrasX"], c
    assert c["cerradaConEscape"] and c["marcadosTrasEscape"] == 0 and c["focoVuelveTrasEscape"], c


@pytest.mark.parametrize("w", ANCHOS)
def test_la_respuesta_completa_se_abre_centrada_en_la_pantalla(visto, w) -> None:
    d = _w(visto, w)["dialogo"]
    assert d["l"] >= 0 and d["r"] <= d["W"] and d["t"] >= 0 and d["b"] <= d["H"], d
    assert abs((d["l"] + d["r"]) / 2 - d["W"] / 2) < 2 and abs((d["t"] + d["b"]) / 2 - d["H"] / 2) < 2, d


@pytest.mark.parametrize("w", ANCHOS)
def test_el_recuadro_del_login_cabe(visto, w) -> None:
    c = _w(visto, w)["login"]["caja"]
    assert c["l"] >= 0 and c["r"] <= c["W"], c


@pytest.mark.parametrize("w", (*TABLETAS, 1366))
def test_el_indice_va_en_una_columna_hasta_899_y_en_tres_desde_900(visto, w) -> None:
    """En tableta, sin una tarjeta sola abajo: una por fila hasta 899 px, las tres lado a lado desde 900."""
    assert _w(visto, w)["ficha"]["columnasIndice"] == (1 if w < 900 else 3), _w(visto, w)["ficha"]
