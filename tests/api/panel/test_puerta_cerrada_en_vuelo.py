"""Al invitado al que le sacaron el acceso con la sesión viva, ¿qué le sale?

**El agujero.** `/auth/puerta` cerró el callejón del invitado que entra con
la cuenta equivocada: el front le PREGUNTA al servidor antes de pedir un
dato y escribe el mensaje en el gate. Pero esa pregunta vive en el handler
del botón de login, y hay un camino que no pasa por ahí: la vía SILENCIOSA
de `entrar`. Si ya hay una sesión de Firebase viva, el front saca un token
de ella y entra sin preguntarle nada a nadie.

Para el invitado al que le sacaron el acceso ENTRE dos cargas de página —la
sesión de Firebase le sigue viva, porque revocar su alta en
`segunlaia_roles` no la toca— eso significa que el «no» del servidor llega recién en
`/api/categorias`. Antes de este arreglo lo veía como un error de carga en
el área de contenido, con el gate oculto: «No se pudo cargar: Acceso
restringido…», sin saber que el problema era la cuenta y sin forma de
intentar con otra. El mismo callejón que `/auth/puerta` vino a cerrar, una
pantalla más allá.

**Qué se monta acá y por qué no se puede montar de otra forma.** El estado
que importa es «hay sesión viva Y el servidor contesta 403», y las dos
mitades hay que fabricarlas:

* La sesión de Firebase se simula con un `window.firebase` de juguete
  puesto antes de `app.js`. No hay login real que hacer en un headless.
* El 403 exige un `token_verifier` inyectado —es la única manera de que un
  token de juguete llegue a `require_user`— y eso, por construcción, hace
  que `/auth/config` declare el modo local. Por eso el arnés fuerza
  `auth_desactivada: false` parcheando `fetch`, con el mismo recurso que ya
  usa `gate_arnes_panel.mjs`.

**Por qué en un navegador y no en un DOM de juguete.** Lo que se mira es si
el gate QUEDA A LA VISTA, y eso depende de la cascada CSS igual que en
`test_gate_visible.py`: `hidden` hereda su `display:none` de la hoja del
navegador, que pierde contra cualquier regla de autor. Y `pedir`, `entrar`
y `arrancar` solo se encadenan de verdad corriendo la página entera.

**Distinguir «no pasó nada» de «no pude mirar»:** sin `node` o sin Chrome no
se puede mirar nada. El salto dice por qué, y `PANEL_PUERTA_EN_VUELO=exigir`
lo convierte en fallo.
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
from tests.api.navegador import chrome as _chrome
from tests.api.navegador import correr
from tests.api.panel.datos_panel import DATOS
from tests.api.panel.altas_falsas import resolutor_con_altas

RAIZ = Path(__file__).resolve().parents[3]
ARNES = Path(__file__).parent / "puerta_arnes_panel.mjs"
EXIGIR = os.environ.get("PANEL_PUERTA_EN_VUELO") == "exigir"

# El correo con el que el arnés trae la sesión viva. Fuera de @ejemplo.org a
# propósito: un invitado, que es quien puede perder el acceso sin que nadie
# le toque la sesión de Firebase.
INVITADO = "invitado@fuera.cl"


def _falta(que: str):
    msg = (
        f"No se pudo MIRAR la pantalla: falta {que}. Este test no tiene "
        "sustituto por texto —lo que cambia es qué queda a la vista después "
        "de que el servidor contesta 403—, así que esto es «no pude mirar», "
        "no «está bien». PANEL_PUERTA_EN_VUELO=exigir lo convierte en fallo."
    )
    if EXIGIR:
        pytest.fail(msg)
    pytest.skip(msg)


def _verificador(token: str) -> dict:
    """Todo token de juguete es el del invitado de la sesión viva.

    Quien decide si entra NO es esto: es `make_require_user` mirando el
    dominio y la lista. Acá solo se verifica la credencial, que es
    exactamente el reparto de papeles de producción — y es lo que hace que
    el 403 de abajo sea el 403 de verdad y no uno fabricado.
    """
    return {"email": INVITADO, "email_verified": True}


@contextmanager
def _servidor(*, invitados: list[str]):
    """La app REAL con el front REAL. `invitados` decide si el 403 ocurre."""
    app = create_panel_app(
        PanelStoreEstatico(DATOS),
        token_verifier=_verificador,
        servir_front=True,
        resolutor=resolutor_con_altas(invitados),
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
def mirada():
    if not shutil.which("node"):
        _falta("`node` en el PATH")
    if not _chrome():
        _falta("un Chrome/Chromium instalado")
    cache: dict[tuple, dict] = {}

    def ver(*, tiene_acceso: bool) -> dict:
        if tiene_acceso not in cache:
            invitados = [INVITADO] if tiene_acceso else []
            with _servidor(invitados=invitados) as url:
                proc = correr(
                    ["node", str(ARNES), url, _chrome()],
                    cwd=RAIZ, capture_output=True, text=True, timeout=180,
                )
                if proc.returncode != 0:
                    raise AssertionError(
                        "el arnés no pudo mirar la pantalla:\n"
                        f"{proc.stderr[-3000:]}")
                cache[tiene_acceso] = json.loads(proc.stdout)
        return cache[tiene_acceso]

    return ver


class TestAlInvitadoSinAccesoLeSaleElGate:
    """El 403 en vuelo tiene que terminar en el gate, no en el contenido."""

    def test_el_gate_queda_a_la_vista(self, mirada):
        v = mirada(tiene_acceso=False)
        assert v["gateAtributoHidden"] is False, (
            "el servidor contestó 403 y el gate siguió oculto: la persona se "
            "queda mirando un error de carga sin saber que el problema es su "
            "cuenta. Falta la rama de 403 en `pedir()`")
        assert v["gateSeVe"] is True, (
            "el gate tiene el atributo puesto pero no se ve: lo oculta el CSS")

    def test_el_gate_dice_que_el_problema_es_LA_CUENTA(self, mirada):
        """«Acceso restringido» a secas no se distingue de un error del
        servidor. El gate tiene que nombrar qué pasó y qué hacer."""
        msg = mirada(tiene_acceso=False)["gateMensaje"]
        assert "cuenta" in msg.lower(), msg
        assert "acceso" in msg.lower(), msg

    def test_y_le_ofrece_entrar_con_otra(self, mirada):
        """Lo que convierte el mensaje en una salida: sin botón, enterarse
        de que la cuenta no sirve no cambia nada."""
        assert mirada(tiene_acceso=False)["hayBotonDeEntrar"] is True, (
            "el gate apareció sin botón de login: el invitado se entera de "
            "que la cuenta no entra y no puede probar con otra")

    def test_el_contenido_NO_se_queda_con_el_error_de_carga(self, mirada):
        """La pantalla vieja. `No se pudo cargar: …` es el mensaje de «el
        servidor no contestó lo que se le pidió», y manda a buscar el
        problema al lugar equivocado."""
        texto = mirada(tiene_acceso=False)["textoDelContenido"]
        assert "No se pudo cargar" not in texto, texto

    def test_el_panel_no_pinto_ni_una_tarjeta(self, mirada):
        """El 403 no puede dejar datos en pantalla. Si hubiera tarjetas, el
        gate estaría tapando un panel cargado."""
        assert mirada(tiene_acceso=False)["tarjetas"] == 0


class TestAlInvitadoCONAccesoNoLeSaleNada:
    """El control. Sin esto, «sale el gate» podría ser verdad siempre —un
    `entrar()` llamado de más deja el panel inusable para todo el mundo— y
    la clase de arriba daría verde por la razón equivocada."""

    def test_el_gate_no_aparece(self, mirada):
        v = mirada(tiene_acceso=True)
        assert v["gateAtributoHidden"] is True, (
            "al invitado que SÍ tiene acceso le salió el gate: la rama de "
            "403 se está disparando cuando no corresponde")
        assert v["gateSeVe"] is False

    def test_y_el_panel_se_arma_con_datos(self, mirada):
        v = mirada(tiene_acceso=True)
        assert v["tarjetas"] == 2, (
            f"el fixture tiene 2 categorías y salieron {v['tarjetas']} "
            "tarjetas: la sesión viva no llegó a pintar el panel")
        assert "No se pudo cargar" not in v["textoDelContenido"]
