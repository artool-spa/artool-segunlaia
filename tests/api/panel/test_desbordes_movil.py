"""Textos que no caben en el teléfono, MIRADOS en Chrome a 320, 390 y 430 px.

La marca de la ficha de prueba (Banco de Chile) queda sin menciones en
Confiabilidad y en Recomendación: es el caso que se veía mal en un iPhone.

* Resumen flotante del rubro: cada texto se queda dentro de su columna
  (nombre de la columna, puesto, «de las N mencionadas» y «Sin menciones»),
  y «Sin menciones» no usa la letra del número de puesto.
* Cabecera oscura de cada tarjeta de la ficha sin puesto: la frase no se sale
  de la tarjeta ni de la pantalla, y el nombre de la dimensión no queda
  apilado letra por letra.

Sin `node` o sin Chrome no se puede mirar: el salto dice por qué y
`PANEL_RUBROS=exigir` lo vuelve fallo (como en `test_rubros_pintados.py`).
`PANEL_DESBORDES_CAPTURAS=<dir>` guarda una captura por pantalla y ancho.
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
from tests.api.panel import datos_ficha as F

RAIZ = Path(__file__).resolve().parents[3]
ARNES = Path(__file__).parent / "desbordes_movil_arnes.mjs"
EXIGIR = os.environ.get("PANEL_RUBROS") == "exigir"
CAPTURAS = os.environ.get("PANEL_DESBORDES_CAPTURAS")
ANCHOS = ("320", "390", "430")
#: Holgura de medio píxel por redondeo de subpíxeles.
TOL = 0.5


def _falta(que: str):
    msg = f"No se pudo MIRAR el panel en el teléfono: falta {que}. PANEL_RUBROS=exigir lo convierte en fallo."
    if EXIGIR:
        pytest.fail(msg)
    pytest.skip(msg)


def _app():
    sin = {"sin_menciones": [[F.CID, F.BID]]}
    return create_panel_app(
        PanelStoreEstatico(F.datos()), logos=CatalogoLogos(),
        token_verifier=lambda _t: {"email": "local@ejemplo.org", "email_verified": True},
        resolutor=F.resolutor_del_equipo_y_altas(()),
        servir_front=True, jerarquia=F.jerarquia(), oficiales=F.Oficiales(),
        store_confiabilidad=PanelStoreEstatico({**F.datos_de_confiabilidad(), **sin}),
        store_recomendacion=PanelStoreEstatico({**F.datos_de_recomendacion(), **sin}),
    )


@contextmanager
def _servidor():
    server = uvicorn.Server(uvicorn.Config(_app(), host="127.0.0.1", port=0, log_level="error"))
    hilo = threading.Thread(target=server.run, daemon=True)
    hilo.start()
    try:
        limite = time.monotonic() + 30
        while time.monotonic() < limite:
            if server.started and server.servers:
                break
            time.sleep(0.05)
        else:  # pragma: no cover
            raise RuntimeError("uvicorn no arrancó")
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
        proc = correr(args, cwd=RAIZ, capture_output=True, text=True, timeout=300)
    if proc.returncode != 0:
        raise AssertionError(f"el arnés no pudo mirar el panel:\n{proc.stderr[-3000:]}")
    return json.loads(proc.stdout)


def _fuera(caja: dict, marco: dict) -> bool:
    return (caja["l"] < marco["l"] - TOL or caja["r"] > marco["r"] + TOL)


def test_el_arnes_no_vio_errores_de_javascript(visto) -> None:
    assert visto["errores"] == []


@pytest.mark.parametrize("ancho", ANCHOS)
def test_el_resumen_flotante_trae_las_dos_columnas_sin_menciones(visto, ancho) -> None:
    """Sin este caso los demás tests del resumen no prueban nada."""
    cols = visto["anchos"][ancho]["flota"]["columnas"]
    assert len(cols) == 3
    sin = [c for c in cols if any(p["texto"] == "Sin menciones" for p in c["puestoPx"])]
    assert len(sin) == 2, [c["puestoPx"] for c in cols]
    assert any(t["texto"].startswith("de las") for c in cols for t in c["textos"]), "falta «de las N mencionadas»"


@pytest.mark.parametrize("ancho", ANCHOS)
def test_cada_texto_del_resumen_flotante_queda_dentro_de_su_columna(visto, ancho) -> None:
    """Un texto que sale de su tercio se monta sobre la columna vecina o se corta en el borde."""
    v = visto["anchos"][ancho]["flota"]
    fuera = [(t["texto"], round(cj["l"]), round(cj["r"]), round(c["caja"]["l"]), round(c["caja"]["r"]))
             for c in v["columnas"] for t in c["textos"] for cj in t["cajas"]
             if _fuera(cj, c["caja"]) or _fuera(cj, v["flota"])]
    assert fuera == [], f"textos fuera de su columna a {ancho} px (texto, izq, der, columna izq, der): {fuera}"


@pytest.mark.parametrize("ancho", ANCHOS)
def test_los_nombres_de_las_tres_columnas_terminan_a_la_misma_altura(visto, ancho) -> None:
    """Un nombre partido en dos líneas no baja el puesto de su columna respecto de las otras."""
    bordes = [round(c["rotulo"]["b"]) for c in visto["anchos"][ancho]["flota"]["columnas"]]
    assert max(bordes) - min(bordes) <= 1, bordes


@pytest.mark.parametrize("ancho", ANCHOS)
def test_sin_menciones_no_usa_la_letra_del_puesto(visto, ancho) -> None:
    """«Sin menciones» es una frase, no un número: con la letra de «12º» no cabe en un tercio del teléfono."""
    px = [p["px"] for c in visto["anchos"][ancho]["flota"]["columnas"] for p in c["puestoPx"]]
    sin = [p["px"] for c in visto["anchos"][ancho]["flota"]["columnas"] for p in c["puestoPx"] if p["texto"] == "Sin menciones"]
    numero = [x for x in px if x not in sin]
    assert sin and max(sin) <= 15, sin
    assert numero and min(numero) > max(sin), (numero, sin)


@pytest.mark.parametrize("ancho", ANCHOS)
def test_la_ficha_trae_las_dos_tarjetas_sin_puesto(visto, ancho) -> None:
    assert [c["titulo"] for c in visto["anchos"][ancho]["ficha"]] == ["Confiabilidad", "Recomendación espontánea"]


@pytest.mark.parametrize("ancho", ANCHOS)
def test_la_frase_sin_puesto_queda_dentro_de_la_cabecera_y_de_la_pantalla(visto, ancho) -> None:
    v = visto["anchos"][ancho]
    pantalla = {"l": 0, "r": v["viewport"]}
    fuera = [(c["titulo"], t["texto"][:30], round(cj["l"]), round(cj["r"]))
             for c in v["ficha"] for t in c["textos"] for cj in t["cajas"]
             if _fuera(cj, c["caja"]) or _fuera(cj, pantalla)]
    assert fuera == [], f"textos fuera de la cabecera a {ancho} px: {fuera}"
    assert v["anchoDeLaFicha"] <= v["viewport"], "la ficha se desliza de lado"


@pytest.mark.parametrize("ancho", ANCHOS)
def test_el_nombre_de_la_dimension_no_queda_apilado_letra_por_letra(visto, ancho) -> None:
    """La frase larga dejaba al título una columna de una letra: «CONFIABILIDAD» en 13 líneas."""
    lineas = {c["titulo"]: c["lineasDelTitulo"] for c in visto["anchos"][ancho]["ficha"]}
    assert all(n <= 2 for n in lineas.values()), lineas


@pytest.mark.parametrize("ancho", ANCHOS)
def test_sitios_y_cuentas_oficiales_quedan_dentro_de_su_seccion(visto, ancho) -> None:
    """Las listas con `min(300px, 100%)` medían 300 px de mínimo: a 320 px los totales y «Marcas del grupo» se salían."""
    o = visto["anchos"][ancho]["oficiales"]
    assert o is not None and o["marcas"] > 0, "la ficha de prueba no dibujó la sección de sitios y cuentas oficiales"
    assert o["fuera"] == [], o["fuera"]


# ── Pantalla baja (teléfono en horizontal) ────────────────────────────────
# Con unos 370 px de alto, lo pegado de la vista de computador (cabecera,
# «Volver», resumen flotante, barra de la ficha) se comía entre el 40 % y el
# 70 % de la pantalla. Con poca altura sube con la página; con altura normal y
# en el teléfono en vertical sigue pegado como siempre.

PIEZAS = ("cabecera", "volver", "resumen", "cabeceraFicha", "barraFicha")


@pytest.mark.parametrize("pantalla", ["750x370", "844x390", "1280x480"])
def test_con_poca_altura_nada_queda_pegado_al_bajar(visto, pantalla) -> None:
    v = visto["bajo"][pantalla]
    assert all(v[k] is not None for k in PIEZAS), v
    pegado = [k for k in PIEZAS if v[k]["pegado"]]
    assert pegado == [], f"a {pantalla} siguen pegados al bajar: {pegado} ({v})"


@pytest.mark.parametrize("pantalla", ["1280x800", "390x844"])
def test_con_altura_normal_lo_pegado_sigue_pegado(visto, pantalla) -> None:
    """La regla de altura no toca el computador ni el teléfono en vertical."""
    v = visto["bajo"][pantalla]
    suelto = [k for k in PIEZAS if v[k] is not None and not v[k]["pegado"]]
    assert suelto == [], f"a {pantalla} dejaron de estar pegados: {suelto} ({v})"
    assert v["cabecera"]["pegado"] and v["resumen"]["pegado"], v


# ── El medidor sin menciones ──────────────────────────────────────────────
# Sin menciones no hay medición: el medidor mostraba «0,0 pts», «Ni a favor ni
# en contra», 0,0 en cada plataforma y, comparando, «X supera a Y por N pts»
# contra un cero que nadie midió.


def test_sin_menciones_el_medidor_no_muestra_cifra_ni_la_frase_del_cero(visto) -> None:
    m = visto["medidor"]["sola"]
    assert "Sin menciones" in m["centro"] and m["texto"], m
    assert "0,0" not in m["centro"] and not m["unidad"], f"«pts» bajo un texto que no es cifra: {m}"
    assert m["letraCentro"] <= 22, f"«Sin menciones» con la letra del número ({m['letraCentro']} px) no cabe en el arco"
    assert m["frase"] == [], f"frase de un cero que no se midió: {m['frase']}"
    assert m["dif"] == [], f"diferencia con el promedio sin cifra propia: {m['dif']}"


def test_sin_menciones_por_plataforma_dice_raya_y_no_cero(visto) -> None:
    propias = visto["medidor"]["sola"]["propias"]
    assert propias and all(v == "—" for v in propias), propias


def test_comparando_la_marca_sin_menciones_no_se_compara_contra_un_cero(visto) -> None:
    m = visto["medidor"]["propiaSin"]
    assert "Sin menciones" in m["centro"], m["centro"]
    assert "supera" not in m["comparacion"] and "Ninguna respuesta de la IA nombró" in m["comparacion"], m["comparacion"]
    assert m["propias"] and all(v == "—" for v in m["propias"]), m["propias"]


def test_comparando_con_una_marca_sin_menciones_esa_marca_va_sin_cifra(visto) -> None:
    m = visto["medidor"]["comparadaSin"]
    assert "sin menciones" in m["centro"], m["centro"]
    assert "supera" not in m["comparacion"] and "Ninguna respuesta de la IA nombró" in m["comparacion"], m["comparacion"]
    assert m["comparadas"] and all(v == "—" for v in m["comparadas"]), m["comparadas"]
