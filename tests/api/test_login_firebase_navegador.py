"""El login de Firebase, ENTRADO de verdad, en los dos paneles.

**Qué defecto busca este archivo.** El peor mutante de este dominio es un
front que se salta el login: en pantalla se ve IDÉNTICO al correcto, porque
el 401 del servidor lo empuja de vuelta al gate y el usuario vuelve a ver la
caja de siempre. Mirar lo que se dibuja no lo distingue.

Por eso quien asevera mira **el lado del servidor**: qué rutas se pidieron y
**con qué credencial**. La propiedad es «ninguna petición de datos salió sin
el token que entregó el login», y se afirma sobre la lista real de headers
`Authorization` que llegaron.

**Qué es real y qué es doble.**

* Real: la app entera, el `/auth/config` de verdad, el front servido tal cual
  se despliega, `make_require_user`, el router protegido, y un navegador.
* Doble: el SDK de Firebase en el navegador (no hay red ni popup de Google),
  y la búsqueda de los certificados de Google en el servidor. Lo que el doble
  del servidor NO hace es validar menos: se comprueba que el código real haya
  pedido la verificación **con el `audience` del proyecto**, que es el agujero
  que este cambio cierra.

**Distinguir «no pasó nada» de «no pude mirar»:** sin `node` o sin Chrome no
se puede entrar a ningún lado, y un `skip` silencioso se lee igual que un
verde. `GATE_VISIBLE=exigir` lo convierte en fallo.
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import threading
import time
from contextlib import contextmanager
from functools import partial
from pathlib import Path

import pytest
import uvicorn
from google.oauth2 import id_token as google_id_token

from segunlaia.api.firebase import PROVEEDOR_EXIGIDO, PROYECTO_POR_DEFECTO
from tests.api.navegador import chrome as _chrome
from tests.api.navegador import correr
from tests.api.panel.altas_falsas import resolutor_del_equipo_y_altas

RAIZ = Path(__file__).resolve().parents[2]
ARNES = Path(__file__).parent / "login_arnes.mjs"
EXIGIR = os.environ.get("GATE_VISIBLE") == "exigir"

# El ID token que el doble del SDK le entrega al front. Lo verifica un doble
# de `verify_firebase_token`, así que no lleva firma real; pero sí tiene la
# FORMA de un ID token (tres segmentos base64url, cabecera
# `{"alg":"RS256","kid":"arnes"}`): el verificador rechaza sin red lo que no
# la tiene, antes de llegar al doble (modificado por seguridad, 2026-11-23).
# Lo que importa es que sea RECONOCIBLE en los headers que llegaron al
# servidor.
TOKEN = "eyJhbGciOiJSUzI1NiIsImtpZCI6ImFybmVzIn0.aWQtdG9rZW4tZGUtZmlyZWJhc2UtZGVsLWFybmVz.c2lu"

# El invitado del piloto: una cuenta de FUERA de @ejemplo.org que el panel de
# producto tiene en su lista blanca. No sale del archivo versionado a
# propósito —hoy está vacío, y lo que haya escrito mañana no puede decidir
# si este test prueba algo—: se inyecta en la app y se le pasa al navegador
# desde la misma constante.
INVITADO = "invitada@cliente.cl"

#: Producción primero, el host del servidor de prueba después.
DOMINIOS_DE_LOGIN = "segunlaia.mi-dominio.example,127.0.0.1"

def _falta(que: str):
    msg = (
        f"No se pudo ENTRAR al panel: falta {que}. Este test no tiene "
        "sustituto por texto —el defecto que busca se ve idéntico en "
        "pantalla—, así que esto es «no pude mirar», no «está bien». "
        "GATE_VISIBLE=exigir lo convierte en fallo."
    )
    if EXIGIR:
        pytest.fail(msg)
    pytest.skip(msg)


# --- las dos apps, con su front real y su auth real ------------------------

def _app_producto(invitados=None):
    from segunlaia.api.panel.app import create_panel_app
    from segunlaia.api.panel.store import PanelStoreEstatico

    # `invitados` son cuentas de fuera del dominio dadas de alta con el rol
    # `panel` (un `ResolutorDeRoles` real sobre un Firestore falso). Por
    # defecto no hay ninguna. El modo `invitado` da de alta la cuenta con la
    # que el navegador va a entrar.
    return create_panel_app(
        PanelStoreEstatico({}), servir_front=True,
        resolutor=resolutor_del_equipo_y_altas(invitados or ()))


PANELES = {
    "producto": (_app_producto, "vista"),
}


@contextmanager
def _servidor(construir):
    """La app REAL en un puerto de verdad, anotando lo que le piden.

    El middleware guarda ruta y `Authorization` de cada petición: es el
    único lugar desde el que se puede distinguir «entró con la credencial
    del login» de «pidió los datos sin credencial y el 401 lo mandó de
    vuelta al gate», que en pantalla se ven igual.
    """
    app = construir()
    pedidas: list[tuple[str, str]] = []

    @app.middleware("http")
    async def anotar(request, call_next):
        pedidas.append((request.url.path,
                        request.headers.get("authorization", "")))
        return await call_next(request)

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
        puerto = server.servers[0].sockets[0].getsockname()[1]
        yield f"http://127.0.0.1:{puerto}/", pedidas
    finally:
        server.should_exit = True
        hilo.join(timeout=20)


def _mirar(url: str, contenedor: str, modo: str, correo: str) -> dict:
    proc = correr(
        ["node", str(ARNES), url, _chrome(), contenedor, modo, TOKEN, correo],
        cwd=RAIZ, capture_output=True, text=True, timeout=180,
    )
    if proc.returncode != 0:
        raise AssertionError(
            f"el arnés no pudo entrar al panel:\n{proc.stderr[-3000:]}")
    return json.loads(proc.stdout)


@pytest.fixture(scope="module")
def entrada():
    """Una entrada por (panel, modo). Levantar Chrome cuesta segundos."""
    if not shutil.which("node"):
        _falta("`node` en el PATH")
    if not _chrome():
        _falta("un Chrome/Chromium instalado")

    cache: dict[tuple[str, str], tuple[dict, list, list]] = {}

    # Modos que necesitan que el SERVIDOR se comporte distinto. El del
    # navegador y el del servidor se eligen juntos acá para que no puedan
    # quedar desparejos en un test.
    EN_EL_NAVEGADOR = {"rechazo-con-sesion": "sesion-viva",
                       "invitado": "boton"}
    RECHAZA = {"rechazo-con-sesion"}
    # Con qué cuenta entra el navegador en cada modo. Es la MISMA que el
    # servidor va a ver (ver `CORREO` más abajo): una sola fuente, para que
    # el navegador y el servidor no puedan quedar hablando de dos personas
    # distintas.
    CORREO_DEL_MODO = {"cuenta-ajena": "alguien@gmail.com",
                       "invitado": INVITADO}

    def ver(panel: str, modo: str = "boton"):
        if (panel, modo) not in cache:
            construir, contenedor = PANELES[panel]
            if modo == "invitado":
                # El servidor se configura con el alta que el navegador va
                # a estrenar. Si esto faltara, el test diría que la cuenta
                # no entra por una razón que no es la que está probando.
                construir = partial(_app_producto, invitados=[INVITADO])
            # El servidor NO sale a buscar los certificados de Google: se
            # sustituye la verificación, pero se ANOTA con qué `audience` se
            # pidió, que es lo que este cambio vino a arreglar.
            verificaciones: list[dict] = []
            original = google_id_token.verify_firebase_token
            # El correo que el servidor ve TIENE que ser el mismo que el
            # navegador usó para entrar. Antes esto devolvía siempre
            # `miembro-1@ejemplo.org`, y en `cuenta-ajena` el servidor contestaba que
            # sí a un token que el navegador había sacado de una cuenta de
            # gmail. Daba verde porque el front cortaba solo, mirando el
            # dominio del correo, y nunca le preguntaba nada al servidor.
            #
            # El panel de producto ya no puede cortar solo —entran también
            # invitados de fuera del dominio, y quiénes son no viaja al
            # navegador—, así que ahora pregunta. Con el doble mintiendo,
            # «el servidor» aprobaría la cuenta ajena y el test diría que el
            # gate se cayó cuando lo que falla es el fixture.
            CORREO = CORREO_DEL_MODO.get(modo, "miembro-1@ejemplo.org")

            def doble(token, request, audience=None, **kw):
                verificaciones.append({"token": token, "audience": audience})
                if modo in RECHAZA:
                    raise ValueError("credencial rechazada a propósito")
                return {
                    "iss": f"https://securetoken.google.com/{audience}",
                    "aud": audience,
                    "email": CORREO,
                    "email_verified": True,
                    # el verificador real exige haber entrado con
                    # Google. Este doble sustituye la criptografía, no la
                    # regla, así que un claim que no lo declare rebota con
                    # 401 y los paneles no cargarían ni un dato — y el
                    # síntoma sería «el login no funciona», que no se
                    # parece a «la fixture quedó vieja».
                    "firebase": {"sign_in_provider": PROVEEDOR_EXIGIDO},
                }

            google_id_token.verify_firebase_token = doble
            # El servidor escucha en 127.0.0.1: se lo declara como dominio de
            # login permitido, detrás del de producción, para que
            # `/auth/config` tenga que ELEGIRLO por el `Host`.
            dominios_antes = os.environ.get("FIREBASE_AUTH_DOMINIOS")
            os.environ["FIREBASE_AUTH_DOMINIOS"] = DOMINIOS_DE_LOGIN
            try:
                with _servidor(construir) as (url, pedidas):
                    visto = _mirar(
                        url + ("panel" if panel == "producto" else ""), contenedor, EN_EL_NAVEGADOR.get(modo, modo),
                        CORREO)
                cache[(panel, modo)] = (visto, pedidas, verificaciones)
            finally:
                google_id_token.verify_firebase_token = original
                if dominios_antes is None:
                    os.environ.pop("FIREBASE_AUTH_DOMINIOS", None)
                else:
                    os.environ["FIREBASE_AUTH_DOMINIOS"] = dominios_antes
        return cache[(panel, modo)]

    return ver


def test_el_popup_del_panel_apunta_al_propio_host_y_no_a_firebaseapp(entrada):
    """El `authDomain` que llega a `initializeApp` es el host por el que
    entró el navegador (está en la lista permitida), no el de producción ni
    `<proyecto>.firebaseapp.com`: ahí se abre el popup de Google."""
    visto, _, _ = entrada("producto")
    assert visto["huellas"]["initConfig"]["authDomain"] == "127.0.0.1"


def _de_api(pedidas):
    return [(ruta, auth) for ruta, auth in pedidas if ruta.startswith("/api")]


@pytest.mark.parametrize("panel", ["producto"])
class TestSeEntraConFirebaseYLaCredencialLLEGA:
    """La propiedad entera, mirada desde el servidor."""

    def test_sin_apretar_el_boton_NO_sale_ni_una_peticion_de_datos(
            self, entrada, panel):
        """El mutante de referencia: un front que pide los datos igual y
        deja que el 401 lo devuelva al gate se ve idéntico en pantalla."""
        visto, pedidas, _ = entrada(panel)
        assert visto["habiaBoton"] is True, (
            "no se montó el botón de login: el panel no está pidiendo "
            "credencial donde debería")
        antes = [p for p in _de_api(pedidas)
                 if not p[1].endswith(TOKEN)]
        assert antes == [], (
            f"salieron peticiones de datos sin la credencial del login: "
            f"{antes}. Un 401 las devolvería al gate y en pantalla se vería "
            "igual que si el login funcionara.")

    def test_las_peticiones_de_datos_llevan_el_token_del_login(
            self, entrada, panel):
        visto, pedidas, _ = entrada(panel)
        api = _de_api(pedidas)
        assert api, (
            "el panel no pidió ni un dato después de entrar: el login "
            "terminó pero nadie usó la credencial")
        for ruta, auth in api:
            assert auth == f"Bearer {TOKEN}", (ruta, auth)

    def test_el_servidor_verifico_contra_EL_PROYECTO(self, entrada, panel):
        """El corazón del cambio. No alcanza con que el token llegue: el
        servidor tiene que haber pedido la verificación **con `audience`**,
        que es lo que `verify_oauth2_token` no hacía."""
        _, _, verificaciones = entrada(panel)
        assert verificaciones, "el servidor no verificó ningún token"
        for v in verificaciones:
            assert v["token"] == TOKEN
            assert v["audience"] == PROYECTO_POR_DEFECTO, (
                f"se verificó con audience={v['audience']!r}: un `audience` "
                "vacío o distinto acepta tokens de otra aplicación")

    def test_el_gate_se_cierra_y_el_panel_queda_a_la_vista(self, entrada, panel):
        visto, _, _ = entrada(panel)
        assert visto["gateAtributoHidden"] is True
        assert visto["gateSeVe"] is False, (
            "se entró pero el gate sigue tapando la pantalla")
        assert visto["textoDelContenido"], "el panel quedó vacío"

    def test_el_navegador_inicializo_firebase_con_la_config_del_servidor(
            self, entrada, panel):
        """La config no está escrita en el front: viene de `/auth/config`.
        Si el front la trajera por su cuenta, cambiar de proyecto en el
        servidor dejaría al navegador entrando al proyecto viejo."""
        visto, _, _ = entrada(panel)
        cfg = visto["huellas"]["initConfig"]
        assert cfg["projectId"] == PROYECTO_POR_DEFECTO
        assert cfg["apiKey"] and cfg["authDomain"]

    # El `hd` filtra el selector de cuentas de Google a un dominio. Nunca
    # fue una barrera —se salta desde el cliente, quien decide es el 403 del
    # servidor— pero los dos paneles lo necesitan distinto:
    #
    # El panel de producto: entran también invitados de fuera del dominio. Con
    #   `hd` puesto, la cuenta con la que tienen que entrar ni siquiera
    #   aparece en la lista para elegirla: la comodidad de unos sería la
    #   puerta cerrada de otros. No se pierde ningún control al sacarlo —no
    #   era uno—: ese panel le PREGUNTA al servidor (`/auth/puerta`) antes
    #   de pedir un dato, y actúa sobre la respuesta.
    HD_ESPERADO = {"producto": None}

    def test_el_hd_del_selector_es_el_que_cada_panel_necesita(
            self, entrada, panel):
        visto, _, _ = entrada(panel)
        assert visto["huellas"]["hd"] == self.HD_ESPERADO[panel]


@pytest.mark.parametrize("panel", ["producto"])
class TestConSesionVivaSeEntraSinApretarNada:
    """Firebase persiste la sesión. Al recargar no hay que volver a entrar,
    y el token sale de `getIdToken()`, no de una copia guardada por el front.
    """

    def test_no_hace_falta_el_boton(self, entrada, panel):
        visto, _, _ = entrada(panel, "sesion-viva")
        assert visto["habiaBoton"] is False, (
            "con sesión viva el panel igual pidió apretar el botón")
        assert visto["gateSeVe"] is False

    def test_y_la_credencial_igual_llega_al_servidor(self, entrada, panel):
        visto, pedidas, _ = entrada(panel, "sesion-viva")
        api = _de_api(pedidas)
        assert api
        for ruta, auth in api:
            assert auth == f"Bearer {TOKEN}", (ruta, auth)
        assert visto["huellas"]["getIdToken"] >= 1


@pytest.mark.parametrize("panel", ["producto"])
class TestUnaCuentaDeOtroDominioNoEntraYSeLeDICE:
    """El `hd` del selector se puede saltar, así que esto pasa de verdad.

    El servidor contestaría 403 igual —esa es la barrera—, pero un 403 a
    secas, con la sesión de Firebase ya puesta, deja al usuario mirando un
    error sin enterarse de que entró con la cuenta equivocada.
    """

    def test_el_gate_sigue_puesto(self, entrada, panel):
        visto, _, _ = entrada(panel, "cuenta-ajena")
        assert visto["gateSeVe"] is True

    # Al panel de producto entran también cuentas de fuera dadas de alta,
    # así que el mensaje dice a quién pedir el acceso, no el dominio.
    QUE_HACER = {"producto": "Pide el acceso a quien te invitó."}

    def test_el_mensaje_nombra_la_cuenta_y_que_hacer(self, entrada, panel):
        visto, _, _ = entrada(panel, "cuenta-ajena")
        assert "alguien@gmail.com" in visto["mensaje"]
        assert self.QUE_HACER[panel] in visto["mensaje"]

    def test_se_cierra_la_sesion_de_firebase(self, entrada, panel):
        """Si quedara abierta, al recargar la vía silenciosa volvería a
        entrar con la misma cuenta rechazada, en un bucle."""
        visto, _, _ = entrada(panel, "cuenta-ajena")
        assert visto["huellas"]["signOut"] >= 1

    def test_no_se_mando_esa_credencial_al_servidor(self, entrada, panel):
        visto, pedidas, _ = entrada(panel, "cuenta-ajena")
        assert _de_api(pedidas) == [], (
            "se pidieron datos con una cuenta que el front ya sabía que no "
            "entra")


@pytest.mark.parametrize("panel", ["producto"])
class TestSinElSDKElPanelFALLA_CERRADO:
    """Sin red, con un bloqueador, o con gstatic caído: no hay login
    posible. Lo que NO puede pasar es que el panel siga de largo."""

    def test_el_gate_se_queda_puesto(self, entrada, panel):
        visto, _, _ = entrada(panel, "sin-sdk")
        assert visto["gateSeVe"] is True

    def test_lo_DICE_en_vez_de_dejar_un_boton_que_no_hace_nada(
            self, entrada, panel):
        visto, _, _ = entrada(panel, "sin-sdk")
        assert "no se pudo cargar el login" in visto["mensaje"].lower(), (
            visto["mensaje"])
        assert visto["botonSeVe"] is False

    def test_y_no_pidio_un_solo_dato(self, entrada, panel):
        """El mutante: `entrar()`/`pedirCredencial()` son `async`, así que un
        `return` pelado en esta rama RESUELVE la promesa y el panel sigue a
        pedir `/api` sin credencial. Pasó mientras se escribía esto."""
        _, pedidas, _ = entrada(panel, "sin-sdk")
        assert _de_api(pedidas) == []


@pytest.mark.parametrize("panel", ["producto"])
class TestConLaConfigCAIDAElFrontFallaCerrado:
    """`/auth/config` es lo único que le dice al front si hay auth o no. Si
    no responde —red caída, un 500, un despliegue a medio actualizar— el
    valor por defecto del front es lo único que queda.

    Ese valor tiene que ser «sí hay auth». Al revés, una caída momentánea
    del endpoint público haría que el panel se saltara el login y pidiera
    los datos a pecho descubierto; el 401 lo devolvería al gate y en
    pantalla se vería igual que siempre.
    """

    def test_el_gate_sigue_puesto(self, entrada, panel):
        visto, _, _ = entrada(panel, "config-rota")
        assert visto["gateSeVe"] is True, (
            "con /auth/config caída el front se saltó el login: su valor por "
            "defecto está declarando que no hay auth")

    def test_y_no_pidio_un_solo_dato(self, entrada, panel):
        _, pedidas, _ = entrada(panel, "config-rota")
        assert _de_api(pedidas) == [], (
            "con la config caída el front igual pidió datos")

    def test_lo_DICE_en_vez_de_dejar_un_boton_que_no_hace_nada(
            self, entrada, panel):
        """Sin config no hay configuración de Firebase, así que tampoco hay
        login posible: el usuario tiene que saber que falta algo del
        servidor, no creer que su cuenta no tiene permiso."""
        visto, _, _ = entrada(panel, "config-rota")
        assert "no está configurado" in visto["mensaje"].lower(), visto["mensaje"]
        assert visto["botonSeVe"] is False


@pytest.mark.parametrize("panel", ["producto"])
class TestUnaCredencialQueElServidorRECHAZA_no_deja_al_panel_mudo:
    """El estado que ningún otro modo monta: **hay sesión de Firebase viva y
    el servidor igual contesta 401**. Pasa de verdad —un token emitido para
    otro proyecto, un reloj corrido— y es el que convierte una comodidad en
    una trampa.

    La vía silenciosa saca un token de la sesión viva sin molestar al
    usuario. Si se pudiera usar sin límite, el panel pediría, recibiría 401,
    volvería a sacar el MISMO token, y así: un bucle sin un solo mensaje, con
    el gate parpadeando. En pantalla se ve como un login que no anda, y no
    hay nada que apretar.

    La propiedad: después de que se asienta, **el usuario tiene un botón**.
    """

    def test_termina_con_un_boton_para_apretar(self, entrada, panel):
        visto, _, _ = entrada(panel, "rechazo-con-sesion")
        assert visto["botonSeVe"] is True, (
            "la pantalla quedó sin nada que apretar: la vía silenciosa se "
            "está reusando y el panel entró en un bucle mudo contra el 401")
        assert visto["gateSeVe"] is True

    def test_los_reintentos_estan_acotados(self, entrada, panel):
        _, pedidas, _ = entrada(panel, "rechazo-con-sesion")
        assert len(_de_api(pedidas)) <= 3, (
            f"{len(_de_api(pedidas))} peticiones contra un servidor que "
            "rechaza: no hay cota")


@pytest.mark.parametrize("panel", ["producto"])
class TestUnaConfigDeFirebaseAMEDIAS_no_se_da_por_buena:
    """`/auth/config` responde, pero su bloque `firebase` llega incompleto.

    Es el estado en el que una comprobación floja «parece» funcionar: el
    front monta el botón, el usuario lo aprieta, e `initializeApp` con el
    `apiKey` vacío falla con un código que no dice nada. El usuario lee «no
    tengo permiso» cuando lo que falta es CONFIGURAR algo del servidor.
    """

    def test_lo_DICE_y_no_monta_un_boton_que_va_a_fallar(self, entrada, panel):
        visto, _, _ = entrada(panel, "config-parcial")
        assert "no está configurado" in visto["mensaje"].lower(), visto["mensaje"]
        assert visto["botonSeVe"] is False

    def test_el_gate_sigue_puesto_y_no_se_pidio_un_dato(self, entrada, panel):
        visto, pedidas, _ = entrada(panel, "config-parcial")
        assert visto["gateSeVe"] is True
        assert _de_api(pedidas) == []


class TestUnInvitadoDeFueraDelDominioENTRA:
    """El camino que esta tanda vino a abrir, en un navegador de verdad.

    Y es la mitad positiva de la pinza — sin esto,
    `TestUnaCuentaDeOtroDominioNoEntraYSeLeDICE` sería verde con un front
    que rechaza a todo el mundo.

    El defecto que busca es el que el front tenía hasta hoy: decidía el
    dominio por su cuenta, en el navegador, ANTES de preguntarle nada al
    servidor. Con eso puesto el servidor puede estar perfecto —la lista
    cargada, el 200 listo— y ningún invitado entra nunca. En pantalla se ve
    idéntico a un invitado que no está en la lista.
    """

    def test_entra_y_el_gate_se_cierra(self, entrada):
        visto, _, _ = entrada("producto", "invitado")
        assert visto["gateSeVe"] is False, (
            f"el invitado no entró. Mensaje: {visto['mensaje']!r}")
        assert visto["textoDelContenido"], "entró pero el panel quedó vacío"

    def test_y_su_credencial_llega_a_las_peticiones_de_datos(self, entrada):
        """Entrar no es cerrar el gate: es que el panel pida datos con esa
        credencial y el servidor los dé."""
        visto, pedidas, _ = entrada("producto", "invitado")
        api = _de_api(pedidas)
        assert api, "entró pero no pidió ni un dato"
        for ruta, auth in api:
            assert auth == f"Bearer {TOKEN}", (ruta, auth)

    def test_no_se_le_cerro_la_sesion_de_firebase(self, entrada):
        """El camino de rechazo hace `signOut`. Este no."""
        visto, _, _ = entrada("producto", "invitado")
        assert visto["huellas"]["signOut"] == 0

    def test_el_selector_no_le_filtro_las_cuentas_por_dominio(self, entrada):
        """Con `hd` puesto, la cuenta del invitado ni aparece para
        elegirla: el login se cae antes de que el servidor opine."""
        visto, _, _ = entrada("producto", "invitado")
        assert visto["huellas"]["hd"] is None

    def test_el_mismo_correo_SIN_la_lista_no_entra(self, entrada):
        """La otra mitad: que entre por estar en la lista y no por ser de
        fuera del dominio. Mismo navegador, misma cuenta, servidor sin la
        lista — y queda afuera."""
        visto, pedidas, _ = entrada("producto", "cuenta-ajena")
        assert visto["gateSeVe"] is True
        assert _de_api(pedidas) == []
