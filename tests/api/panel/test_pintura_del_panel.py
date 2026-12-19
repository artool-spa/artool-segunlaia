"""El panel VISTO en un navegador de verdad: la caja del logo, el
encabezado de corrida y el camino de vuelta desde el drill-down.

**Por qué este archivo existe y no alcanza con los otros.** `test_front.py`
lee el texto del JS y `test_front_ejecutado.py` lo ejecuta contra un DOM de
juguete. Ninguno de los dos tiene cascada CSS, y el defecto que se arregla
acá es exactamente de pintura:

- Los 375 activos de `assets/logos/` son **todos 512×256** (2:1). El tile
  los dibujaba en 34×34 con `object-fit: contain`, así que el navegador
  pintaba la marca a 34×17 dentro de un cuadro de 34 y, con el margen
  interno que casi todos los activos traen, lo que quedaba era una hilacha
  o un cuadro en blanco. Un test que lea `styles.css` y afirme que la regla
  dice 2:1 **no prueba nada**: lo que decide es la cascada. Y jsdom resuelve
  por especificidad sin respetar el origen de la hoja del navegador — es el
  mismo verde falso que dejó pasar el `[hidden]` que tapaba el panel entero.
  Por eso acá se mide `getBoundingClientRect` contra `naturalWidth`/
  `naturalHeight` del activo real, en Chrome.

- La miga de pan del drill-down se prueba llamando a `verCelda` con **dos**
  argumentos. El tercero es opcional y el camino de vuelta a la categoría no
  puede depender de que quien llama se acuerde de pasarlo.

**Distinguir «no pasó nada» de «no pude mirar»:** sin `node` o sin Chrome no
se puede mirar nada, y un `skip` silencioso se lee igual que un verde. El
salto dice por qué, y `PANEL_PINTURA=exigir` lo convierte en fallo.
"""
from __future__ import annotations

import json
import re
import os
import shutil
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import pytest
import uvicorn

from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos, Logo
from segunlaia.api.panel.tinta_de_logo import (
    CONTRASTE_MINIMO, FONDO_CLARO, FONDO_OSCURO, contraste,
    decodificar_rgba, luminancia,
)
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.panel.datos_panel import DATOS
from tests.api.navegador import chrome as _chrome
from tests.api.navegador import correr

RAIZ = Path(__file__).resolve().parents[3]
ARNES = Path(__file__).parent / "pintura_arnes_panel.mjs"
LOGOS = RAIZ / "assets" / "logos"
EXIGIR = os.environ.get("PANEL_PINTURA") == "exigir"

# Las CINCO clases de tile que el panel sabe dibujar, todas en una misma
# pantalla, porque un arreglo de fondo que arregla una clase y rompe otra
# pasa desapercibido si cada clase se mira por separado:
#
#   achs.png    tinta oscura sobre un plato verde → papel CLARO (control
#               negativo: lo que ya se veía bien tiene que seguir igual)
#   udp.png     tinta oscura, 0,0 % de tinta casi blanca → papel CLARO
#   arauco.png  94,5 % de tinta casi blanca → papel OSCURO
#   kushki-chile.png  intermedio (44,2 %), texto blanco + isotipo verde → papel OSCURO
#               (reemplaza a uc.png desde el 2026-10-20, que pasó a su logo azul)
#   ist.png     `media`, o sea PROVISORIO, y además necesita papel oscuro:
#               las dos propiedades son independientes y tienen que
#               sobrevivir juntas
#   cero        sin activo → MONOGRAMA, el caso base
#
# Los activos son los de verdad: lo que se mide es su tinta, así que
# inventarlos mediría el invento. Los `brand_id` son los del fixture de
# datos, que no es de este dominio y no se toca.
CATALOGO = CatalogoLogos({
    "achs": Logo("achs", "achs.png", "sitio", "alta"),
    "ist": Logo("ist", "under-armour-chile.oscuro.png", "sitio", "media",
                motivo="isotipo en vez del logotipo"),
    "mutual": Logo("mutual", "arauco.oscuro.png", "sitio", "alta"),
    "uno": Logo("uno", "udp.png", "sitio", "alta"),
    "dos": Logo("dos", "kushki-chile.oscuro.png", "sitio", "alta"),
    # `cero` queda sin logo a propósito: el monograma es el caso base y
    # comparte la caja con la imagen.
})


def _falta(que: str):
    msg = (
        f"No se pudo MIRAR la pantalla: falta {que}. Este test no tiene "
        "sustituto por texto —leer la regla CSS no dice qué pinta el "
        "navegador—, así que esto es «no pude mirar», no «está bien». "
        "PANEL_PINTURA=exigir lo convierte en fallo."
    )
    if EXIGIR:
        pytest.fail(msg)
    pytest.skip(msg)


def _verificador_local(_token):
    return {"email": "local@ejemplo.org", "email_verified": True}


class _Registro:
    """Anota qué pidió el navegador, en orden.

    Hace falta para una propiedad que ninguna medida de la pantalla puede
    ver: que el encabezado de corrida **no** haya costado una segunda
    llamada bloqueante al arranque.
    """

    def __init__(self, app):
        self.app = app
        self.rutas: list[str] = []

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            self.rutas.append(scope["path"])
        await self.app(scope, receive, send)


@contextmanager
def _servidor():
    """La app REAL, con el front REAL y los logos REALES en un puerto de
    verdad. El store es el estático de los fixtures, para no tocar BigQuery;
    los activos no se inventan, porque la proporción que se mide es la de
    ellos."""
    app = create_panel_app(
        PanelStoreEstatico(DATOS),
        logos=CATALOGO,
        logos_dir=LOGOS,
        token_verifier=_verificador_local,
        servir_front=True,
    )
    registro = _Registro(app)
    cfg = uvicorn.Config(registro, host="127.0.0.1", port=0, log_level="error")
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
        puerto = server.servers[0].sockets[0].getsockname()[1]
        yield f"http://127.0.0.1:{puerto}/panel", registro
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
    if not LOGOS.is_dir() or not (LOGOS / "achs.png").is_file():
        _falta("los activos de `assets/logos/`")
    with _servidor() as (url, registro):
        proc = correr(
            ["node", str(ARNES), url, _chrome()],
            cwd=RAIZ, capture_output=True, text=True, timeout=180,
        )
        if proc.returncode != 0:
            raise AssertionError(
                f"el arnés no pudo mirar la pantalla:\n{proc.stderr[-3000:]}")
        v = json.loads(proc.stdout)
    v["rutasPedidas"] = list(registro.rutas)
    return v


# ── 0 · Lo PINTADO: el logotipo contra el fondo en que quedó ─────────────


def _rgb(css: str) -> tuple[int, int, int]:
    """`rgb(34, 38, 44)` → `(34, 38, 44)`."""
    n = css[css.index("(") + 1:css.index(")")].split(",")
    return tuple(int(float(v)) for v in n[:3])  # type: ignore[return-value]


def _medir_tile(px: bytes, ancho: int, t: dict, escala: float) -> dict:
    """Mide un tile en la captura de pantalla real.

    Dos cifras, porque preguntan cosas distintas:

    - `visible` — qué fracción del tile se distingue de SU PROPIO fondo.
      Es la respuesta directa a «¿el tile quedó en blanco?», que es el
      defecto de esta tanda: un logotipo blanco sobre papel claro deja un
      rectángulo uniforme, y uniforme es exactamente `visible ≈ 0`.

    - `vsFondo` — el contraste máximo contra ese fondo, para decir no sólo
      que hay algo sino cuánto resalta.

    Las dos se miden sobre los píxeles que Chrome pintó. Leer la hoja de
    estilos y afirmar que el fondo es oscuro no prueba que el logo se lea:
    prueba que alguien escribió una regla.
    """
    fondo = _rgb(t["fondoCss"])
    lum_fondo = luminancia(*fondo)
    x0, y0 = round(t["x"] * escala), round(t["y"] * escala)
    x1, y1 = round((t["x"] + t["w"]) * escala), round((t["y"] + t["h"]) * escala)
    total = visibles = 0
    maximo = 1.0
    for y in range(y0, y1):
        for x in range(x0, x1):
            i = (y * ancho + x) * 4
            c = contraste(luminancia(px[i], px[i + 1], px[i + 2]), lum_fondo)
            total += 1
            if c >= CONTRASTE_MINIMO:
                visibles += 1
            maximo = max(maximo, c)
    return {
        "etiqueta": t["etiqueta"], "esImagen": t["esImagen"],
        "provisorio": t["provisorio"], "clases": t["clases"], "src": t["src"],
        "fondo": fondo, "bordeEstilo": t["bordeEstilo"], "opacidad": t["opacidad"],
        "ancho": x1 - x0, "alto": y1 - y0,
        "visible": visibles / total if total else 0.0,
        "vsFondo": maximo,
    }


# Por debajo de esto el tile se lee como un hueco y no como una marca. Es
# fracción del tile, no de la tinta: lo que el lector ve es el rectángulo.
# El caso más ajustado de la pantalla es el MONOGRAMA, que son dos letras
# sobre un plato de color y llega a 0,059 — de ahí que el piso sea 0,04 y
# no algo más cómodo.
PISO_VISIBLE = 0.04


@pytest.fixture(scope="module")
def pintura(visto: dict) -> dict[str, dict]:
    """Cada tile de la pantalla, medido sobre la captura de Chrome."""
    import base64

    ancho, _alto, px = decodificar_rgba(
            base64.b64decode(visto["captura"]), pixeles_maximos=50_000_000)
    escala = visto["escala"] or 1
    tiles = [_medir_tile(px, ancho, t, escala) for t in visto["pintadas"]]
    return {t["etiqueta"]: t for t in tiles}


class TestTodosLosLogosSeLeenSobreElPapelEnQueQuedaron:
    """El defecto de esta tanda, medido donde vive: en los píxeles.

    69 de los 375 activos son variantes de logotipo blanco sobre
    transparente. Sobre el papel claro del panel no se ven —la tinta y el
    papel tienen el mismo tono— y arreglar la geometría del tile sólo
    agrandó el hueco. El arreglo decide el papel por activo, una vez, fuera
    del camino de render; esto comprueba que el resultado se lee.
    """

    def test_el_arnes_capturo_la_pantalla(self, visto: dict, pintura: dict) -> None:
        """El control del arnés. Nace verde y tiene que nacer verde: sin
        captura, todo lo de abajo mediría el aire en vez de fallar."""
        assert visto["captura"], "el arnés no trajo captura de pantalla"
        assert len(pintura) >= 5, (
            f"sólo se midieron {len(pintura)} tiles; esta batería necesita "
            "las cinco clases en pantalla")

    def test_ningun_tile_queda_en_blanco(self, pintura: dict) -> None:
        """La propiedad de la tanda, sobre TODOS los tiles a la vez.

        Sin distinguir clases a propósito: lo que se exige es que *todos*
        los logos se lean, y un tile uniforme es un hueco sin importar por
        qué quedó uniforme.
        """
        for nombre, t in pintura.items():
            assert t["visible"] >= PISO_VISIBLE, (
                f"el tile de {nombre!r} ({t['src'] or 'monograma'}) quedó "
                f"prácticamente en blanco: sólo el {t['visible'] * 100:.1f} % "
                f"se distingue de su fondo {t['fondo']}, y el contraste "
                f"máximo contra ese fondo es {t['vsFondo']:.2f}")

    def test_el_activo_de_tinta_blanca_quedo_en_papel_oscuro_y_contrasta(
        self, pintura: dict
    ) -> None:
        """`arauco.png`: 94,5 % de tinta casi blanca. Es el caso que no se
        veía. Se afirma el fondo PINTADO, no la clase CSS: la clase puede
        estar puesta y la cascada habérsela comido."""
        t = pintura["Mutual de Seguridad"]
        assert t["src"] and "arauco" in t["src"], t["src"]
        assert t["fondo"] == FONDO_OSCURO, (
            f"el activo de tinta blanca quedó pintado sobre {t['fondo']}, "
            f"no sobre el papel oscuro {FONDO_OSCURO}")
        assert t["vsFondo"] >= 7.0, (
            f"la tinta de arauco.png contrasta {t['vsFondo']:.2f} contra el "
            "papel en que quedó: no alcanza para leerla")
        assert t["visible"] >= 0.10, t["visible"]

    def test_el_activo_intermedio_tambien_se_lee(self, pintura: dict) -> None:
        """`kushki-chile.png`, intermedio por traer 44,2 % de tinta casi blanca
        (hasta el 2026-10-20 lo era `uc.png`, con 50,9 %, que pasó a su logo
        azul oficial para fondo claro).

        Medido sobre el papel claro NO es intermedio: no se lee nada de él
        (0,000 de su tinta contrasta). El resto que no es casi blanco es el
        verde claro del isotipo y el borde difuminado de las letras, que
        tampoco contrastan con el papel claro. Por eso cae del lado oscuro
        sin que el umbral tenga que decidir nada dudoso.
        """
        t = pintura["Marca Dos"]
        assert t["src"] and "kushki" in t["src"], t["src"]
        assert t["fondo"] == FONDO_OSCURO, t["fondo"]
        assert t["vsFondo"] >= 7.0, t["vsFondo"]
        assert t["visible"] >= 0.10, t["visible"]

    def test_los_activos_de_tinta_oscura_siguen_en_papel_claro(
        self, pintura: dict
    ) -> None:
        """El CONTROL NEGATIVO, que es el que impide el arreglo barato.

        Oscurecer el tile para todos haría pasar los dos tests de arriba y
        rompería los 288 activos de tinta oscura. `udp.png` tiene 0,0 % de
        tinta casi blanca y `achs.png` un 11 %: los dos se leían bien antes
        de esta tanda y tienen que seguir exactamente donde estaban.
        """
        for etiqueta, archivo in (("Marca Uno", "udp"), ("ACHS", "achs")):
            t = pintura[etiqueta]
            assert archivo in (t["src"] or ""), t["src"]
            assert t["fondo"] == FONDO_CLARO, (
                f"{archivo}.png es de tinta oscura y se le cambió el papel a "
                f"{t['fondo']}: sobre papel oscuro deja de leerse")
            assert "en-oscuro" not in t["clases"], t["clases"]
            assert t["visible"] >= PISO_VISIBLE, t["visible"]

    def test_el_monograma_no_cambio_de_papel(self, pintura: dict) -> None:
        """El monograma es el fallback de las 52 marcas sin logo defendible
        y es información, no decoración. Trae su propio color de fondo y sus
        iniciales en blanco: si el papel oscuro se le aplicara encima,
        perdería el color que lo hace reconocible entre vistas."""
        t = pintura["MC"]
        assert not t["esImagen"], "se esperaba un monograma y vino una imagen"
        assert "en-oscuro" not in t["clases"], (
            f"el monograma recibió el papel oscuro: {t['clases']!r}")
        assert t["fondo"] not in (FONDO_CLARO, FONDO_OSCURO), (
            f"el monograma quedó sobre {t['fondo']}, que es uno de los dos "
            "papeles del tile: perdió su color propio")
        assert t["vsFondo"] >= 4.5, (
            f"las iniciales contrastan {t['vsFondo']:.2f} contra su plato: "
            "dejan de leerse")

    def test_el_provisorio_sobre_papel_oscuro_conserva_sus_dos_senales(
        self, pintura: dict
    ) -> None:
        """`ist.png` es `media` —o sea provisorio— Y necesita papel oscuro.

        Son dos propiedades independientes y el riesgo era de cascada:
        `.caja-logo.provisorio .logo` es (0,3,0) y le ganaba a
        `.logo.en-oscuro`, que es (0,2,0), así que un provisorio de tinta
        blanca volvía al papel claro y quedaba invisible igual que antes.
        """
        t = pintura["IST"]
        assert t["provisorio"], "IST tenía que salir marcado como provisorio"
        assert t["fondo"] == FONDO_OSCURO, (
            f"el provisorio de tinta blanca quedó sobre {t['fondo']}: la "
            "regla de `provisorio` le ganó al papel oscuro")
        assert t["bordeEstilo"] == "dashed", (
            f"el provisorio sobre papel oscuro perdió el borde discontinuo: "
            f"{t['bordeEstilo']!r}")
        assert t["visible"] >= 0.10 and t["vsFondo"] >= 7.0, t


# ── 1 · La caja del logo respeta la proporción del activo ─────────────────


class TestElTileRespetaLaProporcionDelActivo:
    def test_los_activos_llegaron_y_son_2a1(self, visto: dict) -> None:
        """El control: sin esto, todo lo de abajo mediría el aire.

        No se afirma 512×256 sino la PROPORCIÓN, que es lo que el tile tiene
        que respetar. Si mañana los activos se reexportan a 1024×512 el
        arreglo sigue siendo correcto y este test también.
        """
        imgs = [c["img"] for c in visto["tiles"]["cajas"] if c["img"]]
        assert imgs, (
            "Ninguna imagen de logo llegó a la pantalla: el resto de este "
            "archivo no estaría midiendo nada.")
        for i in imgs:
            assert i["cargo"], f"el activo {i['src']!r} no cargó en el navegador"
            assert abs(i["natW"] / i["natH"] - 2.0) < 0.01, (
                f"{i['src']}: el activo es {i['natW']}×{i['natH']}, y esta "
                "batería supone que son 2:1")

    def test_la_caja_tiene_la_proporcion_del_activo(self, visto: dict) -> None:
        """El defecto, medido donde vive: en los píxeles pintados.

        Con la caja cuadrada el navegador pintaba la marca a la mitad de la
        altura —34×17 dentro de un cuadro de 34— y el resto quedaba vacío.
        """
        for c in visto["tiles"]["cajas"]:
            i = c["img"]
            if not i:
                continue
            esperada = i["natW"] / i["natH"]
            real = i["cajaW"] / i["cajaH"]
            assert abs(real - esperada) < 0.02, (
                f"{i['src']}: la caja mide {i['cajaW']}×{i['cajaH']} "
                f"(proporción {real:.2f}) y el activo es {i['natW']}×"
                f"{i['natH']} (proporción {esperada:.2f}). El navegador "
                f"pinta la marca en {i['pintW']:.0f}×{i['pintH']:.0f} y "
                "deja el resto del tile vacío.")

    def test_lo_pintado_llena_la_caja(self, visto: dict) -> None:
        """La otra cara: que no sobre caja.

        Es la pregunta del lector —«¿cuánto de este tile es la marca?»— y
        no depende de cómo se haya escrito la regla.
        """
        for c in visto["tiles"]["cajas"]:
            i = c["img"]
            if not i:
                continue
            assert i["pintW"] >= i["cajaW"] - 1 and i["pintH"] >= i["cajaH"] - 1, (
                f"{i['src']}: de un tile de {i['cajaW']}×{i['cajaH']} la "
                f"marca solo ocupa {i['pintW']:.0f}×{i['pintH']:.0f}")

    def test_la_marca_no_sale_como_una_hilacha(self, visto: dict) -> None:
        """Una proporción correcta con 6 píxeles de alto también es correcta
        y no se ve. El tile tiene que seguir siendo un tile."""
        for c in visto["tiles"]["cajas"]:
            i = c["img"]
            if not i:
                continue
            assert i["pintH"] >= 24, (
                f"{i['src']}: la marca se pinta con {i['pintH']:.0f}px de "
                "alto; a eso no se le reconoce un logotipo")
            assert i["pintW"] >= 48, (
                f"{i['src']}: la marca se pinta con {i['pintW']:.0f}px de ancho")

    def test_la_columna_de_la_fila_acompana_a_la_caja(self, visto: dict) -> None:
        """La fila fija la columna del logo. Si la caja crece y la columna
        no, el logo se monta sobre el nombre de la marca."""
        cols = visto["tiles"]["columnaDeLaFila"]
        assert cols, "no se pudo leer la grilla de la fila"
        primera = float(cols.split()[0].replace("px", ""))
        cajas = [c["cajaW"] for c in visto["tiles"]["cajas"]]
        assert cajas, "no hay cajas de logo en el dorso de la tarjeta"
        assert primera >= max(cajas) - 0.5, (
            f"la primera columna de la fila mide {primera}px y la caja del "
            f"logo {max(cajas)}px: el logo se desborda sobre el nombre")


class TestElMonogramaSigueLegibleEnLaCajaNueva:
    """El monograma es el fallback de las marcas sin logo y comparte el
    selector del tile. Cambiar la caja no puede dejarlo ilegible ni
    descentrado."""

    def test_hay_monogramas_que_mirar(self, visto: dict) -> None:
        assert [c for c in visto["tiles"]["cajas"] if c["mono"]], (
            "ninguna marca salió con monograma: el resto de esta clase no "
            "estaría midiendo nada")

    def test_el_monograma_usa_la_misma_caja_que_la_imagen(self, visto: dict) -> None:
        """«Una categoría entera sin logos tiene que verse igual de terminada
        que una con todos» — la grilla no puede bailar según haya activo.

        Se miden los DOS elementos, no sus contenedores: el contenedor mide
        lo mismo igual, y un monograma dos píxeles más chico adentro se ve
        como un tile hundido respecto del de al lado.
        """
        conImagen = [c for c in visto["tiles"]["cajas"] if c["img"]]
        conMono = [c for c in visto["tiles"]["cajas"] if c["mono"]]
        if not conImagen or not conMono:
            pytest.skip("hacen falta las dos clases de caja en la pantalla")
        a, b = conImagen[0], conMono[0]
        assert abs(a["cajaW"] - b["cajaW"]) < 0.5, (
            f"el contenedor con imagen mide {a['cajaW']} y el del monograma "
            f"{b['cajaW']}: la grilla se mueve según haya activo")
        assert abs(a["cajaH"] - b["cajaH"]) < 0.5
        assert abs(a["img"]["bordeW"] - b["mono"]["w"]) < 0.5, (
            f"la imagen ocupa {a['img']['bordeW']}px de ancho y el monograma "
            f"{b['mono']['w']}px: no están usando la misma caja")
        assert abs(a["img"]["bordeH"] - b["mono"]["h"]) < 0.5, (
            f"la imagen ocupa {a['img']['bordeH']}px de alto y el monograma "
            f"{b['mono']['h']}px: no están usando la misma caja")

    def test_las_iniciales_caben_y_se_ven(self, visto: dict) -> None:
        for c in visto["tiles"]["cajas"]:
            m = c["mono"]
            if not m:
                continue
            assert m["seVe"], f"el monograma {m['texto']!r} no se ve"
            assert m["texto"].strip(), "un monograma salió sin iniciales"
            assert not m["desborda"], (
                f"las iniciales {m['texto']!r} desbordan su caja de "
                f"{m['w']}×{m['h']}")
            assert m["fontPx"] >= 11, (
                f"el monograma quedó en {m['fontPx']}px: deja de leerse")


class TestElProvisorioSigueDistinguiendose:
    """78 marcas llevan el tratamiento `provisorio`. Es información, no
    decoración: el borde discontinuo y la esquina doblada sobreviven en
    blanco y negro y en papel, que es como va a circular este panel."""

    def test_hay_una_caja_provisoria_y_una_que_no(self, visto: dict) -> None:
        assert [c for c in visto["tiles"]["cajas"] if c["provisorio"]]
        assert [c for c in visto["tiles"]["cajas"] if not c["provisorio"]]

    def test_el_borde_sigue_siendo_discontinuo(self, visto: dict) -> None:
        for c in visto["tiles"]["cajas"]:
            if c["provisorio"]:
                assert c["bordeEstilo"] == "dashed", (
                    f"la caja provisoria de {c['title']!r} tiene borde "
                    f"{c['bordeEstilo']!r}: perdió la primera señal")

    def test_la_esquina_doblada_sigue_dibujandose(self, visto: dict) -> None:
        for c in visto["tiles"]["cajas"]:
            if not c["provisorio"]:
                continue
            assert c["esquinaContent"] not in (None, "none"), (
                "la caja provisoria perdió la esquina doblada")
            assert float(c["esquinaBorde"].replace("px", "")) > 0, (
                "la esquina doblada quedó con tamaño cero")

    def test_una_caja_confirmada_no_lleva_las_senales(self, visto: dict) -> None:
        """El control: si TODAS las cajas salieran marcadas, la marca no
        distinguiría nada."""
        normales = [c for c in visto["tiles"]["cajas"] if not c["provisorio"]]
        for c in normales:
            assert c["bordeEstilo"] != "dashed", (
                "una caja confirmada salió con el borde de provisorio")
            assert c["esquinaContent"] in (None, "none"), (
                "una caja confirmada salió con la esquina doblada")


# ── 1 · El texto derivado, en la pantalla filtrada ────────────────────────


class TestElEncabezadoDiceCuandoSeMidio:
    """La línea de corrida sigue llegando al DOM, pero desde el rediseño de
    «Según la IA» la cabecera NO la pinta: queda como en el diseño."""

    def test_la_corrida_llega_pero_no_se_ve(self, visto: dict) -> None:
        c = visto["corrida"]
        assert not c["seVe"], "la línea de corrida se pinta en la cabecera"
        assert c["texto"] and c["texto"] != "—", (
            f"el encabezado de corrida quedó en {c['texto']!r}")

    def test_trae_el_identificador_de_la_corrida(self, visto: dict) -> None:
        """El identificador sale del store, no de una cadena del JS."""
        store = PanelStoreEstatico(DATOS)
        assert store.run_id in visto["corrida"]["texto"], (
            f"el encabezado no nombra la corrida {store.run_id!r}: "
            f"{visto['corrida']['texto']!r}")

    def test_trae_la_fecha_de_calculo_legible(self, visto: dict) -> None:
        """Legible para un humano, no un ISO. El año alcanza para distinguir
        «hay fecha» de «hay un hueco» sin fosilizar el formato entero."""
        import re

        txt = visto["corrida"]["texto"]
        assert re.search(r"\b20\d{2}\b", txt), (
            f"el encabezado no trae fecha de cálculo: {txt!r}")
        assert "T" not in txt.split("·")[-1] or ":" in txt, txt

    def test_no_costo_una_segunda_llamada_bloqueante(self, visto: dict) -> None:
        """La fecha viaja pegada a una llamada que el arranque YA hacía.

        Un segundo round-trip bloqueante retrasaría la primera pantalla por
        un dato de encabezado, y `/api/validacion` —que es donde la fecha
        asomaba— corre las invariantes completas.
        """
        api = [r for r in visto["rutasPedidas"] if r.startswith("/api/")]
        hasta_la_grilla = api[: api.index("/api/categorias/orden") + 1] \
            if "/api/categorias/orden" in api else api
        assert "/api/validacion" not in hasta_la_grilla, (
            f"el arranque llamó a /api/validacion para el encabezado: {api}")
        assert hasta_la_grilla.count("/api/categorias") == 1, (
            f"el arranque pidió /api/categorias más de una vez: {api}")
        assert len(hasta_la_grilla) == 2, (
            f"el arranque hace {len(hasta_la_grilla)} llamadas de API antes "
            f"de la primera pantalla: {hasta_la_grilla}")
        # Y la grilla cuesta UNA llamada, no una por categoría: 55 idas al
        # servidor para pintar la primera pantalla es la forma cara de
        # hacer lo mismo.
        assert api.count("/api/categorias/orden") == 1, api


# ── 4 · La miga de pan del drill-down ─────────────────────────────────────


class TestLaMigaDeLaCeldaIncluyeLaCategoria:
    """Desde la evidencia cruda tiene que haber camino de vuelta a la
    categoría. `verCelda` se llama con DOS argumentos: el tercero es
    opcional y el camino no puede depender de él."""

    def test_llego_a_la_celda(self, visto: dict) -> None:
        # «Gemini» y no «gemini»: la URL nombra la superficie con su
        # identificador, la pantalla con su nombre de producto.
        assert "Gemini" in visto["celda"]["encabezado"], (
            f"no se llegó al drill-down: {visto['celda']['encabezado']!r}")

    def test_la_categoria_esta_entre_el_ranking_y_la_marca(self, visto: dict) -> None:
        textos = [m["texto"] for m in visto["celda"]["migas"]]
        assert "Mutuales de seguridad" in textos, (
            f"la miga de la celda perdió la categoría: {textos}")
        assert textos.index("Rubros") < textos.index("Mutuales de seguridad") < \
            textos.index("Mutual de Seguridad"), (
            f"la categoría no está entre el ranking y la marca: {textos}")

    def test_la_categoria_es_clickeable(self, visto: dict) -> None:
        paso = next(m for m in visto["celda"]["migas"]
                    if m["texto"] == "Mutuales de seguridad")
        assert paso["esBoton"], (
            "la categoría está en la miga pero como texto muerto: no es un "
            "camino de vuelta, es un adorno con forma de camino")

    def test_pinchar_la_categoria_abre_su_ficha(self, visto: dict) -> None:
        """Que sea un botón no basta: tiene que llevar a alguna parte."""
        v = visto["celdaVuelta"]
        assert v["pudo"], "no se encontró el botón de la categoría en la miga"
        assert v["encabezado"].strip() == "Mutuales de seguridad", (
            f"la miga de la categoría llevó a {v['encabezado']!r}")


# ── 5 · El vocabulario, mirado en las cinco vistas ────────────────────────


def _identificadores_con_nombre() -> dict[str, str]:
    """Los identificadores que el fixture pone en pantalla y SU nombre.

    **Se le pregunta a la DECLARACIÓN, no a `vocabulario`.** Es la
    diferencia entre un test y un espejo: si estos nombres salieran del
    mismo módulo que los pone en la pantalla, hacer que ese módulo
    devuelva siempre el identificador vaciaría la lista de prohibidos y el
    test pasaría con la pantalla llena de `google_ai_mode`. Una mutación lo
    mostró.

    Qué identificadores mirar sale de la fixture, así que si mañana trae
    otra plataforma esto la mira sola. Se quedan fuera los que no tienen
    nombre declarado —`chica` es uno— porque ahí el identificador **es** lo
    correcto, y exigir un nombre sería exigir que el panel invente uno.
    """
    from segunlaia.api.maqueta.universe import SURFACES
    from segunlaia.config import DATA_DIR, load_alpha_categories

    declarados = {s.platform: s.label for s in SURFACES}
    declarados.update({
        c.category_id: c.name
        for c in load_alpha_categories(DATA_DIR / "categories.alpha.yaml")
    })
    en_pantalla = {f["category_id"] for f in DATOS["puntajes"]}
    en_pantalla |= {
        s["plataforma"] for sup in DATOS["superficies"].values() for s in sup
    }
    return {
        i: declarados[i]
        for i in en_pantalla
        if declarados.get(i) and declarados[i] != i
    }


class TestNingunIdentificadorCrudoLlegaADondeVaUnNombre:
    """El vocabulario del panel, mirado donde lo lee el cliente.

    La pantalla decía `chatgpt`, `google_ai_mode`, `universidades` y
    `combustibles-gas`: identificadores de la tabla puestos donde va un
    nombre. Un test de payload no alcanza —el payload SIGUE trayendo el
    identificador, y tiene que traerlo, porque es lo que la URL nombra—:
    la propiedad es sobre lo que se dibuja.

    Y hay que mirar las cuatro vistas, no una. El vocabulario vive
    repartido: la plataforma se nombra en la ficha de marca y otra vez en
    el drill-down; la categoría, en la cara de su tarjeta, en el dorso y en
    dos migas distintas. Arreglar tres de los cuatro sitios pasa cualquier
    test que mire una sola pantalla.

    **Es el test que impide que la séptima plataforma entre sin nombre por
    el lado de la pantalla**; el que lo impide por el lado de la
    declaración está en `test_vocabulario.py`, y hacen falta los dos: uno
    mira que el nombre exista, el otro que llegue a dibujarse.
    """

    def test_se_miraron_las_cuatro_vistas(self, visto: dict) -> None:
        """El control del arnés. Sin esto, un recorrido que se rompiera a
        la segunda vista dejaría a los tres de abajo midiendo el aire."""
        assert set(visto["etiquetas"]) == {
            "grilla", "categoria", "marca", "celda"}
        for vista, et in visto["etiquetas"].items():
            assert et["vista"], f"la vista {vista!r} no trajo una sola etiqueta"
            assert et["migas"], f"la vista {vista!r} no trajo migas"

    def test_ninguna_etiqueta_es_un_identificador_crudo(self, visto: dict) -> None:
        crudos = _identificadores_con_nombre()
        assert crudos, "el fixture no trae identificadores con nombre declarado"
        for vista, et in visto["etiquetas"].items():
            for texto in et["vista"] + et["migas"]:
                for ident in crudos:
                    assert not re.search(
                        rf"(?<![\w-]){re.escape(ident)}(?![\w-])", texto), (
                        f"la vista {vista!r} dibuja el identificador "
                        f"{ident!r} donde va «{crudos[ident]}»: {texto!r}")

    def test_los_nombres_declarados_SI_estan_en_la_pantalla(
        self, visto: dict
    ) -> None:
        """El control. Sin esto, la forma barata de pasar el test de arriba
        sería dejar de dibujar la plataforma y la categoría."""
        todo = " · ".join(
            t for et in visto["etiquetas"].values()
            for t in et["vista"] + et["migas"]
        )
        for esperado in _identificadores_con_nombre().values():
            assert esperado in todo, (
                f"el nombre «{esperado}» no aparece en ninguna de las "
                "cuatro vistas: el identificador no se reemplazó, se borró")

    def test_una_categoria_sin_nombre_declarado_sale_con_su_identificador(
        self, visto: dict
    ) -> None:
        """La degradación, mirada en la pantalla y no en el módulo.

        `chica` no está en el universo, así que no tiene nombre. Lo que
        tiene que pasar es que se dibuje `chica` — un panel que muestra un
        identificador es feo; uno que deja el hueco está roto, y lo está en
        la pantalla de un cliente.
        """
        textos = visto["etiquetas"]["grilla"]["vista"]
        assert any(t == "chica" for t in textos), (
            "la categoría sin nombre declarado no se dibujó con su "
            f"identificador: {textos}")

    def test_el_nombre_de_la_categoria_no_se_repite_bajo_cada_fila(
        self, visto: dict
    ) -> None:
        """El dorso de una tarjeta es UNA categoría y su encabezado la
        nombra: repetirla debajo de cada fila es la misma palabra N veces.
        Con 18 marcas eran 18 repeticiones de lo mismo.

        Antes esto dependía de un `conCategoria` que el ranking unificado
        necesitaba. Ahora la pantalla no tiene cómo mezclar categorías, y lo
        que se comprueba es que el nombre esté UNA vez —el encabezado— y no
        una por fila.
        """
        nombre = "Mutuales de seguridad"
        dorso = visto["etiquetas"]["categoria"]["vista"]
        repeticiones = [t for t in dorso if t == nombre]
        assert len(repeticiones) <= 1, (
            f"«{nombre}» aparece {len(repeticiones)} veces en el dorso: "
            "volvió a dibujarse bajo cada fila")
        # Y el control: el nombre SÍ está, en el encabezado del dorso.
        assert repeticiones, (
            f"el dorso no nombra su categoría: {dorso}")
