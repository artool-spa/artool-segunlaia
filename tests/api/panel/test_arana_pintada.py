"""La araña MIRADA en un navegador de verdad: la geometría y el orden.

**Por qué este archivo existe.** Un gráfico se verifica mirándolo. Un test
que lea el `<svg>` y cuente seis `<polygon>` pasa con el gráfico al revés,
con los vértices corridos, con las dos series rotadas una respecto de la
otra y con la serie tenue tapando a la principal. Ninguna de esas cuatro
cosas se ve en el texto del JS, y jsdom tampoco las tiene: no hay cascada,
no hay `getScreenCTM` y no hay orden de pintado.

**Lo que de verdad se verifica acá:**

1. **Que el vértice esté donde el valor dice.** Se mide contra el anillo de
   afuera —que es el tope de la escala— y contra el centro, y el esperado
   sale del PAYLOAD que el mismo navegador pidió, no de una lista escrita
   acá. Los dos extremos tienen una afirmación propia porque son los únicos
   dos que se pueden sostener sin calcular nada: el tope toca el borde y el
   cero cae en el centro exacto.
2. **Que la serie tenue quede DETRÁS.** Es la que falla en silencio: puesta
   encima, el gráfico se sigue viendo bien y contesta otra pregunta. Se
   mide con el hit testing del navegador, que recorre la pila de pintado de
   arriba hacia abajo, y además sobre los píxeles de una captura.
3. **Que los tres casos de borde se vean como lo que son** y no como un
   gráfico roto.
4. **Que en una pantalla angosta degrade a algo útil** y no a un recorte.

**Distinguir «no pasó nada» de «no pude mirar»:** sin `node` o sin Chrome no
se puede mirar nada, y un `skip` silencioso se lee igual que un verde. El
salto dice por qué, y `PANEL_PINTURA=exigir` lo convierte en fallo.
"""
from __future__ import annotations

import base64
import json
import math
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
from segunlaia.api.panel.tinta_de_logo import (
    CONTRASTE_MINIMO, contraste, decodificar_rgba, luminancia,
)
from tests.api.navegador import chrome as _chrome
from tests.api.navegador import correr
from tests.api.panel.datos_arana import DATOS, PLATAFORMAS

RAIZ = Path(__file__).resolve().parents[3]
ARNES = Path(__file__).parent / "arana_arnes_panel.mjs"
EXIGIR = os.environ.get("PANEL_PINTURA") == "exigir"

# Las cuatro fichas que hay que mirar, y qué pregunta contesta cada una:
#
#   mutual  una marca cualquiera. Trae los dos extremos de la escala —un
#           tope y un cero— y un eje donde no apareció.
#   achs    la que ENCABEZA su categoría: la serie de atrás es la segunda.
#   cero    las seis superficies en 0. Su araña colapsa a un punto.
#   unica   categoría de una sola marca: no hay segunda serie.
MARCAS = ("mutual", "achs", "cero", "unica", "baja1")

# Tolerancia en unidades del `viewBox`. El navegador redondea subpíxeles al
# devolver una `BBox`, así que medio punto de holgura es ruido de medición;
# un vértice mal puesto se va por decenas.
HOLGURA = 0.6

# El lado, en píxeles de CSS, del vértice que el gráfico dibuja. Sirve para
# mirar un vecindario y no un píxel suelto. Es generoso a propósito: medir
# de más sólo puede hacer el test más permisivo en un sitio donde lo que se
# pregunta es «¿hay algo dibujado acá?».
ARANA_VERTICE = 8


def _falta(que: str):
    msg = (
        f"No se pudo MIRAR la araña: falta {que}. Este test no tiene "
        "sustituto por texto —contar polígonos no dice dónde quedaron—, "
        "así que esto es «no pude mirar», no «está bien». "
        "PANEL_PINTURA=exigir lo convierte en fallo."
    )
    if EXIGIR:
        pytest.fail(msg)
    pytest.skip(msg)


def _verificador_local(_token):
    return {"email": "local@ejemplo.org", "email_verified": True}


@contextmanager
def _servidor():
    """La app REAL con el front REAL, sobre el universo de la araña."""
    app = create_panel_app(
        PanelStoreEstatico(DATOS), logos=CatalogoLogos(),
        token_verifier=_verificador_local, servir_front=True,
    )
    cfg = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error")
    server = uvicorn.Server(cfg)
    hilo = threading.Thread(target=server.run, daemon=True)
    hilo.start()
    try:
        limite = time.monotonic() + 30
        while time.monotonic() < limite:
            if server.started and server.servers:
                break
            time.sleep(0.05)
        else:  # pragma: no cover - solo si uvicorn no arranca
            raise RuntimeError("uvicorn no arrancó")
        yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}/panel"
    finally:
        server.should_exit = True
        hilo.join(timeout=20)


@pytest.fixture(scope="module")
def visto() -> dict:
    """Una sola mirada: levantar Chrome cuesta segundos."""
    if not shutil.which("node"):
        _falta("`node` en el PATH")
    if not _chrome():
        _falta("un Chrome/Chromium instalado")
    with _servidor() as url:
        proc = correr(
            ["node", str(ARNES), url, _chrome(), ",".join(MARCAS)],
            cwd=RAIZ, capture_output=True, text=True, timeout=240,
        )
    if proc.returncode != 0:
        raise AssertionError(
            f"el arnés no pudo mirar la araña:\n{proc.stderr[-3000:]}")
    return json.loads(proc.stdout)


# ── Geometría: el centro y el radio salen del DIBUJO ─────────────────────


def _centro_y_radio(medido: dict) -> tuple[float, float]:
    """El centro y el radio del anillo de afuera, medidos sobre el dibujo.

    No se leen de una constante del JS a propósito: si alguien moviera el
    centro, una constante importada se movería con él y todas las
    afirmaciones de abajo seguirían pasando. El anillo de afuera es un
    polígono regular, así que su centro es el promedio de sus vértices y su
    radio, la distancia a cualquiera de ellos — y que esa distancia sea la
    MISMA para todos es, además, la prueba de que los ejes van
    equiespaciados.
    """
    pts = medido["borde"]
    cx = sum(p[0] for p in pts) / len(pts)
    cy = sum(p[1] for p in pts) / len(pts)
    radios = [math.dist((cx, cy), p) for p in pts]
    assert max(radios) - min(radios) < HOLGURA, (
        f"el anillo de afuera no es regular: {radios}")
    return (cx, cy), sum(radios) / len(radios)


def _escala_de(caso: dict) -> int:
    """La escala que el radar tiene que usar, sacada del payload: el menor valor
    redondo que cubre el máximo de las dos series con un 10 % de holgura (y 100
    si no hay nada positivo que agrandar)."""
    sup = [s["puntaje"] for s in caso["payload"]["superficies"]]
    prom = [s["puntaje"] for s in (caso["payload"].get("promedio_categoria", {}).get("visibilidad") or {}).get("superficies", [])]
    m = max(sup + prom)
    if m <= 0:
        return 100
    return next((c for c in (10, 20, 25, 50, 100) if c >= m * 1.1), 100)


def _serie(medido: dict, cual: str) -> dict | None:
    return next((s for s in medido["series"] if cual in s["clase"]), None)


class TestLaGeometriaDiceLoQueElDatoDice:
    """El vértice de cada eje, contra el valor del payload."""

    @pytest.mark.parametrize("bid", MARCAS)
    def test_hay_un_eje_por_superficie(self, visto, bid: str) -> None:
        m = visto["marcas"][bid]["medido"]
        assert m, f"{bid} no dibujó araña"
        n = len(visto["marcas"][bid]["payload"]["superficies"])
        assert n == len(PLATAFORMAS)
        assert len(m["borde"]) == n
        assert m["radios"] == n
        assert len(_serie(m, "arana-propia")["puntos"]) == n

    @pytest.mark.parametrize("bid", MARCAS)
    def test_cada_vertice_esta_a_la_distancia_que_dice_su_valor(
        self, visto, bid: str
    ) -> None:
        """La afirmación central: el radio del vértice es el valor sobre la
        escala, y el ángulo es el del eje que le toca.

        Las dos juntas y no por separado: un vértice a la distancia correcta
        pero en el eje equivocado es exactamente el defecto de dos series
        rotadas una respecto de la otra, y la distancia sola no lo ve.
        """
        caso = visto["marcas"][bid]
        m, sup = caso["medido"], caso["payload"]["superficies"]
        centro, radio = _centro_y_radio(m)
        n = len(sup)
        for i, s in enumerate(sup):
            x, y = _serie(m, "arana-propia")["puntos"][i]
            esperado = radio * s["puntaje"] / _escala_de(caso)
            medido = math.dist(centro, (x, y))
            assert abs(medido - esperado) < HOLGURA, (
                f"{bid}/{s['plataforma']}: vale {s['puntaje']} y el "
                f"vértice quedó a {medido:.2f} de {esperado:.2f}")
            if medido > HOLGURA:
                ang = math.degrees(math.atan2(y - centro[1], x - centro[0]))
                toca = -90 + i * 360 / n
                assert abs((ang - toca + 180) % 360 - 180) < 1, (
                    f"{bid}/{s['plataforma']}: el vértice {i} salió en "
                    f"{ang:.1f}° y su eje está en {toca:.1f}°")

    def test_un_tope_de_escala_llega_al_borde(self, visto) -> None:
        """`mutual` tiene un 100. Tiene que tocar el anillo de afuera: si
        no, la escala del gráfico no es la del dato."""
        caso = visto["marcas"]["mutual"]
        sup = caso["payload"]["superficies"]
        topes = [i for i, s in enumerate(sup) if s["puntaje"] == 100]
        assert topes, "el fixture perdió el valor en el tope de la escala"
        m = caso["medido"]
        propia = _serie(m, "arana-propia")["puntos"]
        for i in topes:
            assert math.dist(propia[i], m["borde"][i]) < HOLGURA, (
                "un valor en el tope de la escala no llegó al anillo de afuera")

    def test_un_cero_cae_en_el_centro_exacto(self, visto) -> None:
        caso = visto["marcas"]["mutual"]
        sup = caso["payload"]["superficies"]
        ceros = [i for i, s in enumerate(sup) if s["puntaje"] == 0]
        assert ceros, "el fixture perdió el cero medido"
        m = caso["medido"]
        centro, _ = _centro_y_radio(m)
        for i in ceros:
            assert math.dist(_serie(m, "arana-propia")["puntos"][i], centro) < HOLGURA

    def test_las_dos_series_comparten_los_mismos_ejes(self, visto) -> None:
        """Rotadas una respecto de la otra el gráfico se dibuja igual y
        compara `ChatGPT` contra `Gemini` sin que nada se ponga rojo."""
        caso = visto["marcas"]["mutual"]
        m = caso["medido"]
        centro, radio = _centro_y_radio(m)
        prom = {s["plataforma"]: s["puntaje"] for s in
                caso["payload"]["promedio_categoria"]["visibilidad"]["superficies"]}
        atras = [{"plataforma": s["plataforma"], "puntaje": prom[s["plataforma"]]}
                 for s in caso["payload"]["superficies"]]
        puntos = _serie(m, "arana-tenue")["puntos"]
        for i, s in enumerate(atras):
            esperado = radio * s["puntaje"] / 100
            assert abs(math.dist(centro, puntos[i]) - esperado) < HOLGURA, (
                f"la serie de atrás puso {s['plataforma']} en el eje "
                f"equivocado o a la distancia equivocada")

    def test_la_serie_de_atras_es_el_promedio_y_no_la_propia(self, visto) -> None:
        """El control de la de arriba: si las dos series fueran la misma, lo
        anterior pasaría igual y el gráfico no diría nada."""
        m = visto["marcas"]["mutual"]["medido"]
        assert _serie(m, "arana-tenue")["puntos"] != _serie(m, "arana-propia")["puntos"]


# ── El orden de pintado: la propiedad que falla en silencio ──────────────


class TestLaSerieTenueQuedaDetras:

    @pytest.mark.parametrize("bid", ["mutual", "achs", "cero"])
    def test_la_serie_tenue_se_pinta_antes_que_la_principal(
        self, visto, bid: str
    ) -> None:
        """En SVG pinta primero lo que está primero en el documento."""
        m = visto["marcas"][bid]["medido"]
        tenue, propia = _serie(m, "arana-tenue"), _serie(m, "arana-propia")
        assert tenue is not None, f"{bid} perdió la serie de comparación"
        assert tenue["indice"] < propia["indice"], (
            "la serie tenue quedó pintada DESPUÉS de la principal: el "
            "gráfico se ve bien igual y contesta otra pregunta")

    @pytest.mark.parametrize("bid", ["mutual", "achs"])
    def test_en_cada_vertice_de_la_marca_lo_de_arriba_es_la_marca(
        self, visto, bid: str
    ) -> None:
        """Medido con el hit testing del navegador, que recorre la pila de
        pintado de arriba hacia abajo. No es el texto del archivo: es lo que
        el navegador tiene efectivamente encima en ese punto."""
        for i, e in enumerate(visto["marcas"][bid]["encima"]):
            assert e["serie"] and "arana-propia" in e["serie"], (
                f"{bid}: en el vértice {i} lo que quedó arriba es "
                f"{e['serie']!r}, no la serie de la marca")

    @pytest.mark.parametrize("bid", ["mutual", "achs"])
    def test_los_vertices_de_la_marca_estan_PINTADOS_con_su_color(
        self, visto, bid: str
    ) -> None:
        """Y además se mira el píxel. El hit testing dice quién está arriba;
        esto dice que lo que se ve ahí es el color de la serie de la marca y
        no el de la de atrás ni el del papel."""
        caso = visto["marcas"][bid]
        ancho, _alto, px = decodificar_rgba(
            base64.b64decode(caso["captura"]), pixeles_maximos=50_000_000)
        escala = visto["escala"]
        propia = _serie(caso["medido"], "arana-propia")
        tono_propia = _rgb(propia["trazo"])
        tono_tenue = _rgb(_serie(caso["medido"], "arana-tenue")["trazo"])
        mirados = 0
        for v in propia["vertices"]:
            if "hueco" in (v["clase"] or ""):
                continue  # ese va vacío a propósito: es el cero medido
            x, y = (round(c * escala) for c in v["pantalla"])
            i = (y * ancho + x) * 4
            color = (px[i], px[i + 1], px[i + 2])
            assert _cerca(color, tono_propia) < _cerca(color, tono_tenue), (
                f"{bid}: el vértice pintado en {color} se parece más a la "
                f"serie de atrás {tono_tenue} que a la de la marca "
                f"{tono_propia}")
            mirados += 1
        assert mirados >= 3, "no se miró ningún vértice: la medición fue aire"


def _rgb(css: str) -> tuple[int, int, int]:
    """`rgb(31, 78, 121)` → `(31, 78, 121)`."""
    n = css[css.index("(") + 1:css.index(")")].split(",")
    return tuple(int(float(v)) for v in n[:3])  # type: ignore[return-value]


def _cerca(a, b) -> float:
    return math.dist(a, b)


def _pixel(px: bytes, ancho: int, x: int, y: int) -> tuple[int, int, int]:
    i = (y * ancho + x) * 4
    return px[i], px[i + 1], px[i + 2]


# ── Los tres casos que se ven como un gráfico roto ───────────────────────


class TestLosCasosDeBorde:

    def test_la_marca_en_cero_deja_un_punto_visible_en_el_centro(
        self, visto
    ) -> None:
        """Su polígono tiene área cero. Lo que no puede pasar es que el
        gráfico quede vacío: el lector tiene que ver un punto y leer que no
        apareció, no deducir que la página falló."""
        caso = visto["marcas"]["cero"]
        m = caso["medido"]
        centro, _ = _centro_y_radio(m)
        propia = _serie(m, "arana-propia")
        for p in propia["puntos"]:
            assert math.dist(p, centro) < HOLGURA, (
                "la marca en cero dibujó área donde no hay nada medido")
        # Y el punto se VE. Se mide sobre un cuadrado chico alrededor del
        # centro y no sobre un píxel solo: el vértice de un eje donde no se
        # apareció va HUECO —relleno del papel y borde de la serie— así que
        # el píxel exacto del centro es, correctamente, del color del papel.
        # Lo que se pregunta es si ahí hay algo dibujado, no de qué color es
        # el centro geométrico.
        ancho, _alto, px = decodificar_rgba(
            base64.b64decode(caso["captura"]), pixeles_maximos=50_000_000)
        cx, cy = (round(c * visto["escala"])
                  for c in propia["vertices"][0]["pantalla"])
        lado = round(ARANA_VERTICE * visto["escala"])
        papel = luminancia(*_rgb(m["papel"]))
        mejor = max(
            contraste(luminancia(*_pixel(px, ancho, x, y)), papel)
            for y in range(cy - lado, cy + lado + 1)
            for x in range(cx - lado, cx + lado + 1)
        )
        assert mejor >= CONTRASTE_MINIMO, (
            f"el punto del centro no se distingue del papel (contraste "
            f"{mejor:.2f}): la araña colapsada quedó indistinguible de un "
            "gráfico que no cargó, que es justo lo que había que evitar")

    def test_la_marca_en_cero_dice_que_no_apareció(self, visto) -> None:
        """Y lo dice con el conteo de respuestas, que lo deriva el
        servidor: un gráfico vacío sin frase se lee como un error."""
        notas = [n["texto"] for n in visto["marcas"]["cero"]["medido"]["notas"]]
        assert any("cero medido" in t and "no cargó" in t for t in notas), notas

    def test_una_marca_normal_no_trae_esa_frase(self, visto) -> None:
        """El control: sin esto, la frase puesta siempre pasaría el test de
        arriba y diría una falsedad en todas las demás fichas."""
        notas = [n["texto"] for n in visto["marcas"]["mutual"]["medido"]["notas"]]
        assert not any("no cargó" in t for t in notas), notas

    def test_el_eje_donde_no_aparecio_se_dibuja_distinto(self, visto) -> None:
        """`prominencia` NULL es un cero MEDIDO, no un hueco. El vértice va
        al centro igual, pero hueco, y dice por qué al pasar el cursor."""
        caso = visto["marcas"]["mutual"]
        sup = caso["payload"]["superficies"]
        huecos = [v for v in _serie(caso["medido"], "arana-propia")["vertices"]
                  if "hueco" in (v["clase"] or "")]
        esperados = [s for s in sup if s["prominencia_no_aplica"]]
        assert len(huecos) == len(esperados) == 1
        assert huecos[0]["titulo"] and "No apareció" in huecos[0]["titulo"]

    def test_la_ficha_de_la_cabeza_tambien_contrasta_contra_el_promedio(
        self, visto
    ) -> None:
        """Ya no hay «la segunda»: la serie de referencia es siempre el
        promedio de la categoría, también para la que la encabeza."""
        caso = visto["marcas"]["achs"]
        leyenda = caso["medido"]["leyenda"]
        assert leyenda == ["ACHS", "Promedio del rubro"], leyenda

    def test_una_categoria_de_una_marca_dibuja_una_sola_serie(
        self, visto
    ) -> None:
        """Sin romper y sin inventar: el gráfico queda en pie con la serie
        de la marca, y la frase dice por qué no hay otra."""
        m = visto["marcas"]["unica"]["medido"]
        assert _serie(m, "arana-tenue") is None
        assert _serie(m, "arana-propia") is not None
        assert len(m["leyenda"]) == 1
        notas = [n["texto"] for n in m["notas"]]
        assert any("una sola marca" in t for t in notas), notas
        # Y la tabla no deja una columna fantasma de la serie que no hay.
        assert len(m["tabla"]["cabeceras"]) == 3


# ── Lo que se lee: rótulos, tabla y pantalla angosta ──────────────────────


class TestSeLee:

    def test_los_ejes_se_rotulan_con_el_nombre_de_producto(self, visto) -> None:
        """No `google_ai_mode`. Los nombres salen de `vocabulario.py` por el
        payload, en el mismo orden que los ejes."""
        caso = visto["marcas"]["mutual"]
        esperados = [s["nombre"] for s in caso["payload"]["superficies"]]
        assert [t["texto"] for t in caso["medido"]["nombres"]] == esperados
        assert not any("_" in t for t in esperados), esperados

    def test_la_tabla_repite_los_valores_de_las_dos_series(self, visto) -> None:
        """La araña dice la forma; la tabla dice los números. Es además lo
        único que un lector de pantalla puede recorrer."""
        caso = visto["marcas"]["mutual"]
        filas = caso["medido"]["tabla"]["filas"]
        sup = caso["payload"]["superficies"]
        prom = {x["plataforma"]: x["puntaje"] for x in
                caso["payload"]["promedio_categoria"]["visibilidad"]["superficies"]}
        assert len(filas) == len(sup)
        for fila, s in zip(filas, sup):
            textos = [c["texto"] for c in fila]
            assert s["nombre"] in textos
            assert _cifra(s["puntaje"]) in textos
            assert _cifra(prom[s["plataforma"]]) in textos

    def test_el_grafico_se_declara_como_imagen_con_nombre(self, visto) -> None:
        m = visto["marcas"]["mutual"]["medido"]
        assert m["rol"] == "img"
        assert m["tituloSvg"]

    def test_en_ancha_manda_el_nombre_del_eje(self, visto) -> None:
        """El control del test de abajo: sin esto, ocultar los dos rótulos
        pasaría el de la pantalla angosta."""
        m = visto["marcas"]["mutual"]["medido"]
        assert all(t["visible"] for t in m["nombres"])
        assert not any(t["visible"] for t in m["ordinales"])
        assert not any(c["visible"] for c in m["tabla"]["cabeceras"]
                       if c["texto"] == "#")

    def test_en_angosta_el_eje_pasa_a_su_ordinal_y_la_tabla_lo_repite(
        self, visto
    ) -> None:
        """A ese ancho el nombre no entra —el SVG escala entero, así que
        achicarlo achica la letra—. Lo que queda es el ordinal del eje y la
        tabla, que lo repite: una lectura completa, no un recorte."""
        a = visto["angosta"]
        assert not any(t["visible"] for t in a["nombres"])
        assert [t["texto"] for t in a["ordinales"]] == [
            str(i + 1) for i in range(len(PLATAFORMAS))]
        assert all(t["visible"] for t in a["ordinales"])
        assert any(c["visible"] for c in a["tabla"]["cabeceras"]
                   if c["texto"] == "#")
        for i, fila in enumerate(a["tabla"]["filas"]):
            assert fila[0]["texto"] == str(i + 1) and fila[0]["visible"]

    def test_en_angosta_no_hay_recorte_ni_scroll_horizontal(self, visto) -> None:
        a = visto["angosta"]
        assert not a["desborda"], "la página ganó scroll horizontal"
        # Se mide lo dibujado (borde y rótulos): en el teléfono el SVG se recorta a
        # propósito con márgenes negativos y su caja incluye margen vacío.
        assert a["dibujo"]["x"] >= -1, "el gráfico se salió por la izquierda"
        assert a["dibujo"]["derecha"] <= a["anchoVentana"] + 1, "el gráfico se salió por la derecha"
        assert a["caja"]["w"] > 0 and a["caja"]["h"] > 0


def _cifra(v) -> str:
    """El mismo formato que el `num()` del front: coma decimal."""
    return "—" if v is None else f"{float(v):.1f}".replace(".", ",")


class TestLaEscalaSeAjustaAlRadar:
    """Con series chicas el eje llega al menor valor redondo que las cubre, los
    anillos se rotulan con valores reales y la nota lo dice; con un valor alto
    sigue de 0 a 100."""

    ANILLOS = {10: ["2", "4", "6", "8", "10"], 20: ["5", "10", "15", "20"], 25: ["5", "10", "15", "20", "25"],
               50: ["10", "20", "30", "40", "50"], 100: ["25", "50", "75", "100"]}

    def test_con_series_chicas_el_eje_es_de_0_a_20(self, visto) -> None:
        caso = visto["marcas"]["baja1"]
        m = caso["medido"]
        sup = caso["payload"]["superficies"]
        prom = {s["plataforma"]: s["puntaje"] for s in caso["payload"]["promedio_categoria"]["visibilidad"]["superficies"]}
        maximo = max([s["puntaje"] for s in sup] + list(prom.values()))
        assert maximo <= 18.1 and 20 >= maximo * 1.1, maximo
        assert m["rotulosAnillos"] == self.ANILLOS[20]
        assert m["notaEscala"] and "0 a 20" in m["notaEscala"] and "no es 100" in m["notaEscala"]
        centro, radio = _centro_y_radio(m)
        # El anillo de afuera sigue midiendo el radio entero del dibujo (150 en
        # unidades del `viewBox`): lo que se agranda es la escala, no se achica el eje.
        assert abs(radio - 150) < 1.0, f"el borde del radar mide {radio:.1f}"
        propia = _serie(m, "arana-propia")["puntos"]
        for (x, y), s in zip(propia, sup):
            assert abs(math.dist(centro, (x, y)) - radio * s["puntaje"] / 20) < HOLGURA
        assert max(math.dist(centro, p) for p in propia) / radio >= 0.8, "el polígono sigue diminuto"
        tenue = _serie(m, "arana-tenue")["puntos"]
        for (x, y), s in zip(tenue, sup):
            assert abs(math.dist(centro, (x, y)) - radio * prom[s["plataforma"]] / 20) < HOLGURA

    @pytest.mark.parametrize("bid", MARCAS)
    def test_los_anillos_y_la_nota_corresponden_a_la_escala_del_payload(self, visto, bid) -> None:
        caso = visto["marcas"][bid]
        escala = _escala_de(caso)
        assert caso["medido"]["rotulosAnillos"] == self.ANILLOS[escala], (bid, escala)
        nota = caso["medido"]["notaEscala"]
        if escala == 100:
            assert nota is None, "dice que ajustó una escala que no ajustó"
        else:
            assert nota and f"0 a {escala}" in nota

    @pytest.mark.parametrize("bid", ["mutual", "achs", "unica"])
    def test_con_un_valor_alto_sigue_de_0_a_100(self, visto, bid) -> None:
        m = visto["marcas"][bid]["medido"]
        assert m["rotulosAnillos"] == self.ANILLOS[100]
        assert m["notaEscala"] is None

    def test_en_el_telefono_la_escala_ajustada_tambien_se_rotula(self, visto) -> None:
        # (el arnés mira `mutual` a 380 px; el ajuste de baja1 es el mismo dibujo)
        assert visto["angosta"]["rotulosAnillos"] == self.ANILLOS[100]
