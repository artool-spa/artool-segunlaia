"""El gate de login del panel de producto, VISTO: ¿tapa el panel o no se ve?

**Por qué este archivo existe.** En el panel de avance los tests del gate
miraban su *contenido* —que el texto estuviera, que el botón se montara— y
pasaban en verde mientras el overlay cubría la pantalla entera con la auth
desactivada. El atributo `hidden` estaba bien puesto. Lo que fallaba era el
CSS: `.login{display:grid}` le ganaba al `display:none` que `hidden` hereda
de la hoja del navegador, que es de origen UA y pierde contra cualquier
regla de autor. El CSS de este panel tenía el mismo defecto latente.

De ahí las dos reglas de este archivo:

1. **No sirve buscar cadenas en el HTML servido.** `"caja-login" in html` no
   distingue «está en el DOM, oculto» de «está tapando la pantalla»: con el
   bug puesto y sin él el HTML es byte por byte el mismo.

2. **No sirve un DOM de juguete.** El defecto vive en la cascada CSS. Un DOM
   armado a mano no la tiene, y jsdom la implementa por especificidad sin
   respetar el origen UA — con el bug puesto da verde. Por eso acá va un
   navegador de verdad, contra el servidor de verdad, y se pregunta por
   `getComputedStyle` y por `elementFromPoint`.

**Distinguir «no pasó nada» de «no pude mirar»:** sin `node` o sin Chrome no
se puede mirar nada, y un `skip` silencioso se lee igual que un verde. El
salto dice por qué, y `PANEL_GATE_VISIBLE=exigir` lo convierte en fallo.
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
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.panel.datos_panel import DATOS
from tests.api.navegador import chrome as _chrome
from tests.api.navegador import correr

RAIZ = Path(__file__).resolve().parents[3]
ARNES = Path(__file__).parent / "gate_arnes_panel.mjs"
EXIGIR = os.environ.get("PANEL_GATE_VISIBLE") == "exigir"

def _falta(que: str):
    """Un salto que dice qué falta, o un fallo si se exigió mirar."""
    msg = (
        f"No se pudo MIRAR la pantalla: falta {que}. Este test no tiene "
        "sustituto por texto —el HTML servido es idéntico con el bug y sin "
        "él—, así que esto es «no pude mirar», no «está bien». "
        "PANEL_GATE_VISIBLE=exigir lo convierte en fallo."
    )
    if EXIGIR:
        pytest.fail(msg)
    pytest.skip(msg)


def _verificador_local(_token):
    return {"email": "local@ejemplo.org", "email_verified": True}


class _Registro:
    """Anota qué pidió el navegador, en orden.

    Hace falta para una propiedad que `getComputedStyle` no puede ver: con
    la auth puesta, el front NO debe pedir datos antes de tener credencial.
    Un front que se saltara el login siempre igual terminaba mostrando el
    gate —el 401 del servidor lo empujaba de vuelta— y el test de la
    pantalla daba verde sin distinguir «obedeció» de «lo salvó el 401».
    """

    def __init__(self, app):
        self.app = app
        self.rutas: list[str] = []

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            self.rutas.append(scope["path"])
        await self.app(scope, receive, send)


@contextmanager
def _servidor(*, auth_desactivada: bool):
    """La app REAL, con el front REAL, en un puerto de verdad.

    No se stubea el servidor: lo que se quiere mirar es el HTML y el CSS
    efectivamente servidos, que es justo el par que nadie había cargado
    junto. El store es el estático de los fixtures, para no tocar BigQuery.

    `auth_desactivada` sale de lo mismo que en producción: un
    `token_verifier` propio es el modo local (y `/auth/config` lo declara);
    sin verificador manda el de Google y el gate tiene que aparecer.
    """
    app = create_panel_app(
        PanelStoreEstatico(DATOS),
        token_verifier=_verificador_local if auth_desactivada else None,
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


def _mirar(url: str, modo: str = "normal") -> dict:
    proc = correr(
        ["node", str(ARNES), url, _chrome(), modo],
        cwd=RAIZ, capture_output=True, text=True, timeout=180,
    )
    if proc.returncode != 0:
        raise AssertionError(
            f"el arnés no pudo mirar la pantalla:\n{proc.stderr[-3000:]}")
    return json.loads(proc.stdout)


@pytest.fixture(scope="module")
def mirada():
    """Una sola mirada por estado: levantar Chrome cuesta segundos."""
    if not shutil.which("node"):
        _falta("`node` en el PATH")
    if not _chrome():
        _falta("un Chrome/Chromium instalado")
    cache: dict[tuple, dict] = {}

    def ver(auth_desactivada: bool, modo: str = "normal") -> dict:
        clave = (auth_desactivada, modo)
        if clave not in cache:
            with _servidor(auth_desactivada=auth_desactivada) as (url, registro):
                visto = _mirar(url, modo)
            visto["rutasPedidas"] = list(registro.rutas)
            cache[clave] = visto
        return cache[clave]

    return ver


class TestElGateNoTapaElPanelEnModoLocal:
    """`auth_desactivada: true` — el gate NO se ve y el panel SÍ.

    Esto es el modo local entero mirado de punta a punta: el servidor lo
    declara, `app.js` se salta el login, el CSS deja que `hidden` oculte, y
    la pantalla se arma con datos.
    """

    def test_el_gate_no_se_ve(self, mirada):
        v = mirada(True)
        assert v["gateAtributoHidden"] is True, (
            "`app.js` no debería mostrar el gate con la auth desactivada; "
            "si esto falla el defecto está en el JS, no en el CSS")
        # Lo que un test de contenido no mira: que `hidden` efectivamente oculte.
        assert v["gateDisplay"] == "none", (
            f"el gate tiene el atributo `hidden` pero su display efectivo es "
            f"{v['gateDisplay']!r}: el atributo no está ocultando nada. "
            "Falta la regla `[hidden]{display:none !important}` en styles.css")
        assert v["gateSeVe"] is False
        assert v["gateCajaSeVe"] is False

    def test_el_panel_se_ve_y_nada_lo_tapa(self, mirada):
        v = mirada(True)
        # `elementFromPoint` es la pregunta del usuario —qué hay delante en
        # ese píxel— y es inmune a CÓMO se oculte el overlay.
        assert v["centroEsDelGate"] is False, (
            "en el centro de la pantalla hay un elemento del gate: el "
            "overlay está tapando el panel")
        assert v["cabeceraEsDelGate"] is False, (
            "el gate tapa hasta la cabecera: está cubriendo la pantalla entera")
        assert v["contenidoSeVe"] is True
        assert v["textoDelContenido"], (
            "el área de contenido quedó vacía: el panel no llegó a armarse")

    def test_el_panel_se_armo_con_datos_y_no_con_un_error(self, mirada):
        """Saltarse el login no sirve de nada si lo que queda detrás es el
        mensaje «No se pudo cargar». El modo local tiene que llegar hasta el
        ranking pintado."""
        texto = mirada(True)["textoDelContenido"]
        assert "No se pudo cargar" not in texto, texto
        assert "Cargando" not in texto, texto


class TestElGateApareceCuandoCorresponde:
    """`auth_desactivada: false` y sin token — el gate SÍ se ve.

    La mitad que impide que el arreglo se pase de rosca: una regla `[hidden]`
    demasiado entusiasta o un `app.js` que se saltara el login siempre
    dejarían el panel abierto, que es el defecto que se vino a evitar.
    """

    def test_el_gate_se_ve(self, mirada):
        v = mirada(False)
        assert v["gateAtributoHidden"] is False, (
            "`app.js` no mostró el gate con la auth real puesta: el panel "
            "quedaría visible sin credencial")
        assert v["gateDisplay"] == "grid", (
            f"el gate se muestra con display {v['gateDisplay']!r}: la regla "
            "`[hidden]` se pasó de rosca y ahora oculta también lo que debe "
            "verse")
        assert v["gateSeVe"] is True
        assert v["gateCajaSeVe"] is True
        assert v["centroEsDelGate"] is True, (
            "el gate no está cubriendo el centro de la pantalla: detrás hay "
            "un panel que sin credencial no se puede mirar")

    def test_el_front_NO_pide_datos_antes_de_tener_credencial(self, mirada):
        """La propiedad que la pantalla sola no distingue.

        Un front que se saltara el login siempre —o que tomara una
        `/auth/config` sin el campo como «no hay auth»— igual termina
        mostrando el gate, porque el 401 del servidor lo empuja de vuelta.
        La pantalla final se ve idéntica y el test de pintura da verde. Lo
        que cambia es que ese front **pidió datos sin credencial**, y eso sí
        se ve del lado del servidor.

        Importa porque el 401 es la red de abajo, no la decisión: el día que
        una ruta se escape del router protegido —ya pasó, en la POC 1.1— el
        front que pregunta igual es el que publica el dato.
        """
        pedidas = mirada(False)["rutasPedidas"]
        de_api = [r for r in pedidas if r.startswith("/api")]
        assert de_api == [], (
            f"con la auth puesta y sin credencial el front igual pidió "
            f"{de_api}: no está respetando lo que declara /auth/config, y lo "
            "único que lo frena es el 401 del servidor")
        assert "/auth/config" in pedidas, (
            "el front ni siquiera preguntó por la configuración de auth: el "
            "registro no está viendo lo que pasa")

    def test_la_caja_del_gate_queda_centrada(self, mirada):
        """La caja va al medio del viewport, no en una esquina."""
        c = mirada(False)["caja"]
        assert c["w"] > 0 and c["h"] > 0
        dx = abs(c["cx"] - c["vw"] / 2)
        dy = abs(c["cy"] - c["vh"] / 2)
        assert dx <= 2 and dy <= 2, (
            f"la caja del login quedó descentrada: su centro está en "
            f"({c['cx']:.0f}, {c['cy']:.0f}) y el del viewport en "
            f"({c['vw'] / 2:.0f}, {c['vh'] / 2:.0f})")


class TestSinElCampoDeConfigElFrontFallaCerrado:
    """`/auth/config` sin `auth_desactivada` — un servidor viejo, otra
    versión, un despliegue a medio actualizar.

    El front tiene que pedir credencial igual. Tomar la ausencia del campo
    como «no hay auth» es un fallo ABIERTO: deja el panel a la vista de
    cualquiera cada vez que esa respuesta cambie de forma. El default del
    front es `false` justamente por eso, y esto lo fija.
    """

    def test_el_gate_aparece_igual(self, mirada):
        v = mirada(False, "sin-campo")
        assert v["gateAtributoHidden"] is False, (
            "sin `auth_desactivada` en la config el front se saltó el login: "
            "está tratando «no sé» como «no hay auth»")
        assert v["gateSeVe"] is True

    def test_y_tampoco_pide_datos(self, mirada):
        de_api = [r for r in mirada(False, "sin-campo")["rutasPedidas"]
                  if r.startswith("/api")]
        assert de_api == [], (
            f"sin el campo de config el front igual pidió {de_api}")

    def test_si_la_config_ni_siquiera_responde_tambien_pide_credencial(
        self, mirada
    ):
        """La única rama donde manda el valor por DEFECTO del front.

        Si `/auth/config` se cae, `AUTH_DESACTIVADA` se queda como nació. Y
        tiene que nacer en `false`: un default en `true` convierte cualquier
        caída de esa ruta en un panel abierto.
        """
        v = mirada(False, "config-rota")
        assert v["gateAtributoHidden"] is False, (
            "con /auth/config caída el front se saltó el login: su valor por "
            "defecto está abriendo el panel en vez de cerrarlo")
        assert v["gateSeVe"] is True
        de_api = [r for r in v["rutasPedidas"] if r.startswith("/api")]
        assert de_api == [], f"con la config caída el front igual pidió {de_api}"


class TestLaReglaEsGlobalYNoPorCaso:
    """El arreglo no puede depender de que alguien se acuerde.

    Una `.login[hidden]{display:none}` arregla el gate de hoy y deja vivo
    el defecto para el próximo elemento que combine `hidden` con una clase o
    un id que traiga `display` — `#login-btn{display:flex}` ya está ahí
    esperando. La sonda es un elemento que NO es el gate y que trae
    `display` por un id, (1,0,0): la especificidad contra la que una
    `[hidden]` sin `!important` pierde de plano.
    """

    @pytest.mark.parametrize("auth_desactivada", [True, False])
    def test_un_elemento_cualquiera_con_hidden_tampoco_ocupa_lugar(
        self, mirada, auth_desactivada
    ):
        v = mirada(auth_desactivada)
        assert v["sondaDisplay"] == "none", (
            f"un elemento con `hidden` y `#id{{display:flex}}` quedó con "
            f"display {v['sondaDisplay']!r}: la regla `[hidden]` no es "
            "global, o le falta el `!important` para ganarle a (1,0,0)")
        assert v["sondaSeVe"] is False
