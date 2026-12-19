"""El tutorial con cursor de la ficha (`static/tutorial.js`).

Un cursor recorre la araña, la franja, las barras por plataforma y el carrusel de tipos
de fuente: abre los globos de los gráficos, desliza la franja y muestra un tipo del
carrusel, con una frase corta junto al cursor. Dos mitades:

* **Archivos** (rápidos): el módulo se carga desde el HTML del panel con una sola
  línea, con su huella en `ARCHIVOS_VERSIONADOS`; y no toca los archivos de otros
  (`app.js`, `rubros.js`) ni usa CSS animado.
* **Navegador**: contra la app real del panel con el store de Banca, en Chrome. Cada
  toque es un `pointerenter` sobre un punto REAL del gráfico con su globo lleno; el
  gráfico queda idéntico tras soltarlo; se detiene cuando la persona usa el gráfico y
  entonces se apaga en todas las tarjetas de ese tipo; no corre con movimiento reducido
  ni en la comparación; al cambiar de ficha no queda nada vivo (los temporizadores y
  cuadros se cuentan por su pila de llamadas); y corre uno a la vez, con relevo.

**Distinguir «no pasó nada» de «no pude mirar»:** sin `node` o sin Chrome el test se
salta diciendo por qué; `PANEL_TUTORIAL=exigir` lo vuelve fallo.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import pytest
import uvicorn

from segunlaia.api.panel import app as panel_app
from tests.api.navegador import chrome as _chrome
from tests.api.navegador import correr
from tests.api.panel import datos_ficha as F

RAIZ = Path(__file__).resolve().parents[3]
ESTATICOS = RAIZ / "segunlaia" / "api" / "panel" / "static"
TUTORIAL = ESTATICOS / "tutorial.js"
ARNES = Path(__file__).parent / "tutorial_arnes_panel.mjs"
EXIGIR = os.environ.get("PANEL_TUTORIAL") == "exigir"
VS = "bci"
# El relevo es inmediato, no obra de la red de seguridad (VENCE_MS = 12 s en tutorial.js).
RELEVO_MAX_MS = 5000


def _js() -> str:
    return TUTORIAL.read_text(encoding="utf-8")


# ── Archivos ──────────────────────────────────────────────────────────────


def test_el_panel_carga_el_tutorial_con_una_sola_linea_y_con_su_huella():
    html = (ESTATICOS / "index.html").read_text(encoding="utf-8")
    assert html.count('<script src="/static/tutorial.js"></script>') == 1
    assert html.index("/static/app.js") < html.index("/static/tutorial.js"), "el tutorial se engancha a lo ya pintado"
    assert "tutorial.js" in panel_app.ARCHIVOS_VERSIONADOS
    pagina = panel_app.con_versiones_de_estaticos(html) if hasattr(panel_app, "con_versiones_de_estaticos") else None
    if pagina is not None:
        assert re.search(r'/static/tutorial\.js\?v=[0-9a-f]{12}"', pagina)


def test_los_archivos_de_otros_no_saben_del_tutorial():
    for otro in ("app.js", "rubros.js"):
        texto = (ESTATICOS / otro).read_text(encoding="utf-8")
        assert "tutorialCursor" not in texto and "tutorial.js" not in texto, (
            f"{otro} no debe saber del tutorial: el módulo se engancha desde fuera"
        )


def test_el_tutorial_no_usa_animaciones_ni_transiciones_de_css():
    # Cuadro a cuadro: una transición suelta cuenta como «algo moviéndose» para los gráficos.
    css = re.search(r"const CSS = `(.*?)`;", _js(), re.S).group(1)
    assert "transition" not in css and "animation" not in css and "@keyframes" not in css


def test_con_movimiento_reducido_no_corre_ni_su_capa_se_ve():
    js = _js()
    assert "prefers-reduced-motion: reduce" in js
    assert re.search(r"if \(sin\) return;", js), "con movimiento reducido no se crea ningún tutorial"
    assert re.search(r"@media \(prefers-reduced-motion: reduce\)\{\.tuto-capa\{display:none\}\}", js)


def test_no_corre_en_la_comparacion():
    js = _js()
    assert '"comparando"' in js and '"con-cartera"' in js


def test_no_crea_globos_propios():
    # Los globos son los del gráfico: el módulo solo dispara los eventos de cada punto.
    js = _js()
    creados = set(re.findall(r'createElement(?:NS)?\((?:NS_SVG, )?"([a-z]+)"\)', js))
    assert creados <= {"style", "div", "span", "svg", "path"}, creados
    assert "fg-fila" not in js and "fg-tit" not in js and "hidden = " not in js and ".hidden" not in js
    assert js.count('dispatchEvent(evento("pointerenter"))') == 1


# ── Navegador ─────────────────────────────────────────────────────────────


def _falta(que: str):
    msg = (f"No se pudo MIRAR el tutorial de la ficha: falta {que}. «No pude mirar» no es "
           "«está bien»; PANEL_TUTORIAL=exigir lo convierte en fallo.")
    if EXIGIR:
        pytest.fail(msg)
    pytest.skip(msg)


@contextmanager
def _servidor():
    cfg = uvicorn.Config(F.servidor_de_ficha(True, invitado=True), host="127.0.0.1", port=0, log_level="error")
    server = uvicorn.Server(cfg)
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
    capturas = os.environ.get("TUTORIAL_CAPTURAS")
    with _servidor() as url:
        args = ["node", str(ARNES), url, _chrome(), F.BID, VS, *(["--capturas", capturas] if capturas else [])]
        proc = correr(args, cwd=RAIZ, capture_output=True, text=True, timeout=1200)
    if proc.returncode != 0:
        raise AssertionError(f"el arnés no pudo mirar el tutorial:\n{proc.stderr[-3000:]}")
    return json.loads(proc.stdout)


def test_la_pagina_no_lanza_errores(visto):
    assert visto["errores"] == [], visto["errores"]


class TestRecorreLosTresGraficos:
    def test_hay_un_tutorial_por_grafico_y_un_cursor_por_tutorial(self, visto):
        i = visto["normal"]["inicio"]
        assert i["cajas"] == {"arana": True, "franja": True, "barras": True, "carrusel": True}
        # La ficha de Banca trae 1 araña, 3 franjas, 2 grupos de barras y 1 carrusel de fuentes.
        assert i["activos"] == 7 and i["cursores"] == 7, i

    @pytest.mark.parametrize("tipo", ["arana", "franja", "barras"])
    def test_toca_al_menos_dos_puntos_de_cada_grafico(self, visto, tipo):
        toques = [t for t in visto["normal"]["toques"] if t["tipo"] == tipo]
        assert len(toques) >= 2, f"{tipo}: {len(toques)} toques en {visto['normal']['esperaMs']} ms"

    def test_toca_puntos_distintos_y_no_el_mismo_dos_veces(self, visto):
        toques = visto["normal"]["toques"]
        def distintos(tipo, idx=None):
            # El punto se nombra con su caja: dos franjas pueden tener su vecino en el mismo índice.
            return {(t["idx"], t["obj"]) for t in toques if t["tipo"] == tipo and (idx is None or t["idx"] == idx)}
        assert len(distintos("arana")) >= 2, "la araña debe tocar su plataforma más fuerte y la más débil"
        assert all(len(distintos("barras", i)) >= 2 for i in {t["idx"] for t in toques if t["tipo"] == "barras"}), (
            "cada grupo de barras toca su plataforma más alta y la más baja")
        assert len(distintos("franja")) >= 2

    def test_el_cursor_esta_sobre_el_grafico_cuando_toca(self, visto):
        malos = [t for t in visto["normal"]["toques"] if not t["cursorDentro"]]
        assert not malos, f"toques con el cursor fuera de su gráfico: {malos[:3]}"

    def test_con_el_zoom_de_partida_la_franja_solo_toca_lo_que_se_ve(self, visto):
        # Con ×2,4 la pista muestra parte del rubro: un anillo fuera de ella no se toca.
        # En la ficha de Banca no queda ningún vecino a la vista: la lista puede ir vacía.
        dentro = visto["uso"]["toquesFranja"]
        assert all(dentro), dentro

    def test_dice_que_hacer_junto_al_cursor(self, visto):
        frases = visto["normal"]["frases"]
        # Escritorio (la ventana del arnés es de 1280): en el carrusel se dice «clic», no «toca».
        for f in ("Toca un punto para ver su marca", "Desliza de lado", "Haz clic en un color para filtrar", "Otro clic para ver todas"):
            assert f in frases, frases
        assert not [f for f in frases if f.startswith("Toca un color") or f.startswith("Tócalo")], frases

    def test_el_carrusel_va_de_todas_a_un_tipo_y_vuelve_a_todas(self, visto):
        # Parte en «Todas las fuentes», muestra un tipo (como al hacer clic) y vuelve a todas.
        c = visto["normal"]["carrusel"]
        assert len(c) >= 3, f"el carrusel no mostró ningún tipo: {c}"
        assert c[0] == c[2] == "Todas las fuentes" and c[1] != "Todas las fuentes", c

    def test_la_franja_se_desliza_de_lado(self, visto):
        p = visto["normal"]["pista0"]
        assert p["max"] - p["min"] > 15, p
        assert visto["uso"]["enVaiven"] is True

    def test_los_toques_son_eventos_propios_y_no_de_la_persona(self, visto):
        assert all(t["trusted"] is False for t in visto["normal"]["toques"])
        assert visto["normal"]["inicio"]["reales"] == 0


class TestLosGlobosSonLosDelGrafico:
    def test_cada_toque_abre_un_globo_con_contenido(self, visto):
        for t in visto["normal"]["toques"]:
            assert t["globo"] and t["globo"]["oculto"] is False and t["globo"]["filas"] >= 1, t

    def test_el_globo_es_el_mismo_que_abre_el_evento_hecho_a_mano(self, visto):
        n = visto["normal"]
        assert len(n["repeticiones"]) == len(n["toques"]) > 0
        for t, r in zip(n["toques"], n["repeticiones"]):
            assert r and r["texto"] == t["globo"]["texto"], (t["tipo"], t["globo"], r)

    def test_el_cursor_no_vive_dentro_del_grafico(self, visto):
        assert visto["normal"]["conCursor"] == 7 and visto["normal"]["capaFuera"] is True
        assert visto["normal"]["capaOculta"] == "true", "la capa del cursor no debe leerse en voz alta"


class TestNoDejaHuella:
    def test_tras_soltar_cada_punto_el_grafico_queda_identico(self, visto):
        medidos = [t for t in visto["normal"]["toques"] if t["igual"] is not None]
        assert len(medidos) >= 6, f"muy pocos puntos soltados para afirmar nada: {len(medidos)}"
        assert all(t["igual"] is True for t in medidos), [t for t in medidos if t["igual"] is not True][:3]


class TestLaPersona:
    # Banca: 7 tutoriales (1 araña, 3 franjas, 2 grupos de barras, 1 carrusel). Usar un gráfico
    # apaga todos los de su tipo.
    def test_un_grafico_que_pasa_bajo_el_mouse_quieto_no_lo_detiene(self, visto):
        p = visto["persona"]
        assert "franja" in p["realesDeLargo"], "la franja debe haber pasado bajo el mouse real"
        assert p["quietos"] >= 1, "la prueba necesita un pointermove sin desplazamiento"
        assert p["antes"]["activos"] == p["aparcado"]["activos"] == p["pasoDeLargo"]["activos"] == 7, p

    def test_quedarse_sobre_una_franja_apaga_las_tres_franjas_y_nada_mas(self, visto):
        p = visto["persona"]
        assert p["quedoQuieto"]["activos"] == 4 and p["quedoQuieto"]["cursores"] == 4, p["quedoQuieto"]
        assert p["franjasDespues"] == 0, "una franja siguió tocándose tras aprender el tipo"

    def test_mover_el_mouse_sobre_las_barras_las_corta_al_instante(self, visto):
        p = visto["persona"]
        assert p["trasMover"]["activos"] == 2 and p["trasMover"]["cursores"] == 2, p["trasMover"]

    def test_un_clic_lo_detiene_al_instante(self, visto):
        p = visto["persona"]
        assert p["trasClic"]["activos"] == 1 and p["trasClic"]["cursores"] == 1, p["trasClic"]

    def test_lo_aprendido_no_vuelve_al_repintar_la_ficha_en_la_misma_visita(self, visto):
        # Tras comparar y volver, solo el carrusel (no aprendido) tiene tutorial.
        r = visto["persona"]["repintada"]
        assert r["activos"] == 1 and r["cursores"] == 1, r

    def test_el_carrusel_solo_se_corta_con_su_flecha(self, visto):
        p = visto["persona"]
        assert p["carruselPasado"]["activos"] == 1, p["carruselPasado"]
        assert p["trasFlecha"]["activos"] == 0 and p["trasFlecha"]["cursores"] == 0, p["trasFlecha"]


class TestUsarLaFranja:
    def test_usar_el_zoom_o_la_pista_apaga_las_franjas(self, visto):
        # Barras y carrusel ya aprendidos al cargar: corren la araña y las tres franjas.
        u = visto["uso"]
        assert u["antes"]["activos"] == 4 and u["despues"]["activos"] == 1, u
        assert u["franjasDespues"] == 0, u

    def test_la_franja_tocada_queda_donde_la_persona_la_dejo(self, visto):
        # A mitad del vaivén: ni el tutorial la devuelve a su punto de partida.
        u = visto["uso"]
        assert abs(u["alUsar"] - u["partida"]) > 15, u
        assert abs(u["dejada"] - u["alUsar"]) <= 1, u


class TestLimites:
    def test_con_movimiento_reducido_no_corre(self, visto):
        r = visto["reducido"]
        assert r["cajas"] == {"arana": True, "franja": True, "barras": True, "carrusel": True}, "la prueba necesita los gráficos"
        assert (r["activos"], r["cursores"], r["toques"], r["vivos"]) == (0, 0, 0, 0), r

    def test_en_la_comparacion_no_corre(self, visto):
        c = visto["comparacion"]
        assert "comparando" in c["clase"], c["clase"]
        assert (c["activos"], c["cursores"], c["toques"], c["vivos"]) == (0, 0, 0, 0), c


class TestLoAprendidoSeRecuerda24Horas:
    # Cada situación parte con el almacenamiento vacío salvo lo que prepara; Banca: 7 tutoriales.
    def test_con_marcas_recientes_no_corre_ningun_tutorial(self, visto):
        r = visto["memoria"]["reciente"]
        assert r["cajas"] == {"arana": True, "franja": True, "barras": True, "carrusel": True}, "la prueba necesita los gráficos"
        assert (r["activos"], r["cursores"], r["toques"], r["vivos"]) == (0, 0, 0, 0), r

    def test_con_marcas_de_mas_de_24_horas_corren_los_siete(self, visto):
        assert visto["memoria"]["vencida"]["antes"]["activos"] == 7, visto["memoria"]["vencida"]["antes"]

    def test_al_usar_una_franja_vencida_se_renueva_su_marca_y_se_limpia_lo_vencido(self, visto):
        v = visto["memoria"]["vencida"]
        assert v["despues"]["activos"] == 4, v["despues"]
        assert list(v["guardado"]) == ["franja"], v["guardado"]
        assert v["instantes"]["antes"] <= v["guardado"]["franja"] <= v["instantes"]["despues"] + 50, v

    def test_al_aprender_un_tipo_queda_escrito_con_su_instante(self, visto):
        e = visto["memoria"]["escritura"]
        assert e["antes"] is None, e
        assert list(e["guardado"]) == ["franja"], e["guardado"]
        assert e["instantes"]["antes"] <= e["guardado"]["franja"] <= e["instantes"]["despues"] + 50, e

    def test_usar_de_nuevo_un_tipo_aun_vigente_renueva_su_marca(self, visto):
        r = visto["memoria"]["renovada"]
        assert r["antes"]["activos"] == 4, "franja vigente: no corre (queda araña, barras y carrusel)"
        assert r["instantes"]["antes"] <= r["guardado"]["franja"] <= r["instantes"]["despues"] + 50, r
        assert r["guardado"]["franja"] - r["previa"]["franja"] > 19 * 3600 * 1000, r

    def test_las_marcas_invalidas_o_vencidas_se_ignoran_y_se_limpian(self, visto):
        m = visto["memoria"]["mixta"]
        # Araña reciente: sin tutorial; franja inválida y barras vencidas: corren (3 + 2) y el carrusel.
        assert m["antes"]["activos"] == 6, m["antes"]
        assert sorted(m["guardado"]) == ["arana", "franja"], m["guardado"]
        assert all(isinstance(x, (int, float)) for x in m["guardado"].values()), m["guardado"]

    @pytest.mark.parametrize("caso", ["bloqueado", "metodos"])
    def test_con_un_almacenamiento_que_lanza_todo_sigue_por_visita(self, visto, caso):
        c = visto["memoria"][caso]
        assert c["intentos"] >= 2, "la prueba debe haber tocado el almacenamiento al leer y al escribir"
        assert c["antes"]["activos"] == 7, c["antes"]
        assert c["despues"]["activos"] == 4, "usar la franja la apaga en esta visita"
        assert c["repintada"]["activos"] == 4, "la franja aprendida no vuelve al repintar la ficha (quedan araña, barras y carrusel)"
        assert visto["errores"] == []


class TestUnoALaVez:
    # Banca trae 7 tutoriales; con la ventana de 1280 × 2600 todos sus gráficos están a la vista.
    def test_nunca_se_ven_dos_cursores_ni_dos_frases_a_la_vez(self, visto):
        j = visto["normal"]["juntos"]
        assert j["cursores"] == 1, f"un solo tutorial a la vez: se vieron {j['cursores']} cursores juntos"
        assert j["frases"] == 1, f"un solo tutorial a la vez: se vieron {j['frases']} frases juntas"

    def test_el_turno_va_por_orden_de_llegada(self, visto):
        # Los siete esperan desde el comienzo: ninguno repite antes de que todos hayan tenido su vuelta.
        orden = visto["normal"]["orden"]
        assert len(orden) >= 7, f"la prueba necesita siete vueltas: {orden}"
        assert len(set(orden[:7])) == 7, f"un tutorial repitió turno antes que otros tuvieran el suyo: {orden[:7]}"

    def test_al_salir_de_pantalla_suelta_el_turno_y_sigue_otro(self, visto):
        r = visto["relevo"]
        assert r["dueno"], f"la prueba necesita un tutorial con el cursor a la vista: {r}"
        assert r["duenoFuera"] is True, f"la prueba necesita el gráfico con el turno fuera de pantalla: {r}"
        assert r["objetivoFueraAntes"] is True, f"la prueba necesita que el gráfico traído a la vista entre en pantalla: {r}"
        assert r["otro"] is True and r["ms"] < RELEVO_MAX_MS, f"el que salió de pantalla se quedó con el turno: {r}"

    def test_sin_puntos_que_tocar_suelta_el_turno_y_sigue_otro(self, visto):
        v = visto["relevo"]["vacio"]
        assert v["antes"]["activos"] == 4, f"la prueba necesita 3 franjas y el carrusel: {v['antes']}"
        assert v["enTurno"] is True and v["filtra"] is True, f"la prueba necesita el carrusel en su vuelta y filtrando: {v}"
        assert v["otro"] is True and v["ms"] < RELEVO_MAX_MS, f"el carrusel sin tipos que mostrar se quedó con el turno: {v}"

    def test_al_apagarse_en_uso_suelta_el_turno_y_sigue_otro(self, visto):
        u = visto["uso"]
        assert u["enVaiven"] is True, "la prueba necesita la franja a mitad de su vuelta (con el turno)"
        assert u["otro"] is True and u["ms"] < RELEVO_MAX_MS, f"la franja apagada en uso se quedó con el turno: {u['ms']} ms"


class TestPulso:
    # La araña se traba a mitad de vuelta con el turno (su caja lanza al consultarla).
    def test_un_dueno_trabado_pierde_el_turno_y_otro_sigue_en_menos_de_20_s(self, visto):
        p = visto["pulso"]
        assert p["arana"] is True and p["inyectadas"] >= 1, f"la prueba necesita la araña con el turno y trabada: {p}"
        assert p["otro"] is True and p["ms"] < 20000, f"el tutorial quedó quieto con el dueño trabado: {p}"

    def test_el_cursor_del_dueno_trabado_se_oculta(self, visto):
        p = visto["pulso"]
        assert p["cursoresVisibles"] <= 1, f"el cursor trabado sigue a la vista junto al nuevo: {p}"


class TestConScroll:
    # La página se mueve ±4 px cada 30 ms durante 12 s; el cursor sigue a su punto con el scroll.
    def test_el_que_sale_de_pantalla_se_oculta_aunque_la_pagina_siga_moviendose(self, visto):
        r = visto["relevo"]
        assert r["duenoFuera"] is True, "la prueba necesita el dueño fuera de pantalla"
        # Guarda parcial: con el defecto (seguir cortaba el desvanecimiento) cayó en 2 de 4 corridas;
        # lo que lo mata siempre es test_cada_toque_ocurre_con_el_cursor_opaco.
        assert r["fantasmas"] == 0, f"un cursor fuera de la vista quedó a medio ocultar: {r['fantasmas']}"

    def test_cada_toque_ocurre_con_el_cursor_opaco(self, visto):
        t = visto["scroll"]["toques"]
        assert t, "la prueba necesita algún toque durante el scroll"
        tenues = [x for x in t if x["opac"] < 0.9]
        assert not tenues, f"el scroll cortó la aparición del cursor: {tenues}"


class TestNavegacion:
    def test_al_comparar_se_detiene_y_no_toca_mas(self, visto):
        n = visto["navegacion"]
        assert n["corriendo"]["activos"] == 7 and n["corriendo"]["vivos"] > 0
        assert (n["comparando"]["activos"], n["comparando"]["cursores"], n["comparando"]["vivos"]) == (0, 0, 0), n["comparando"]
        assert n["toquesComparando"] == 0

    def test_si_la_ficha_pasa_a_comparar_sin_repintarse_tambien_se_detiene(self, visto):
        n = visto["navegacion"]["claseSola"]
        assert n["activos"] == 0 and n["cursores"] == 0, n

    def test_al_quitar_la_comparacion_vuelve(self, visto):
        n = visto["navegacion"]
        assert n["vuelve"]["activos"] == 7 and n["vuelveToques"] >= 1, n["vuelve"]

    def test_al_irse_de_la_ficha_no_queda_nada_vivo(self, visto):
        n = visto["navegacion"]
        assert n["sinFicha"] is True, "la prueba debe haber salido de la ficha"
        # A los 120 ms ya no queda ningún cuadro de animación ni temporizador del cursor.
        assert (n["enLaListaYa"]["activos"], n["enLaListaYa"]["vivos"]) == (0, 0), n["enLaListaYa"]
        for k in ("enLaLista", "enLaListaDespues"):
            assert (n[k]["activos"], n[k]["cursores"], n[k]["vivos"]) == (0, 0, 0), (k, n[k])
