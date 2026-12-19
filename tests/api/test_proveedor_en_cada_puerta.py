"""El proveedor de inicio de sesión mirado desde la puerta de cada app, no desde el verificador.

`tests/api/test_firebase_auth.py` prueba la regla donde vive: dentro de
`make_firebase_token_verifier` (`segunlaia/api/firebase.py`). Eso deja una
pregunta abierta que ese archivo no puede contestar: **si la puerta de cada
app pasa de verdad por ahí.** Cada una construye su verificador en su propia
factory, y cualquiera podría cambiar a `google_token_verifier` —el de
`segunlaia/api/auth.py`, que no mira ni el `audience` ni el emisor ni el
proveedor— sin que ni un test del verificador se pusiera rojo.

Por eso acá se monta la app entera de cada una con `token_verifier=None`,
que es el camino de PRODUCCIÓN, y se le pide un dato real con un token.

**El nombre del archivo no cuenta puertas.** Se llamaba
`test_proveedor_en_los_dos_paneles.py` y las puertas pasaron a ser tres
—entró el back-office, que es la única que firma decisiones a nombre de una
persona—. Un nombre con un número adentro envejece en silencio: el archivo
sigue verde, sigue probando dos, y el que lo lee cuenta tres sin abrirlo.
`cada puerta` es lo que este archivo afirma y lo que va a seguir afirmando
cuando aparezca la cuarta.

**Qué es real y qué es doble.** Doble: la criptografía —se sustituye
`verify_firebase_token`, que es lo que saldría a buscar los certificados de
Google— y, en el back-office, el resolutor de roles, que no tiene nada que
ver con el proveedor y solo está para que la ruta protegida pueda contestar
200. Real: las tres factories, `make_firebase_token_verifier`, la regla del
proveedor, `make_require_user`, el router protegido y el código HTTP que
sale. La regla que se afirma acá no está sustituida: se ejecuta.

**La pinza.** El positivo (un token con `google.com` entra y devuelve datos)
y los dos negativos se necesitan mutuamente. Sin el positivo, una puerta que
rebotara TODO —porque dejó de verificar con Firebase, por ejemplo— daría
verde en los negativos.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from google.oauth2 import id_token as google_id_token

from segunlaia.api.firebase import PROVEEDOR_EXIGIDO, proyecto

# Centinela: el bloque `firebase` NO VIAJA en los claims. Es el caso que
# importa —ausente, no vacío— y por eso tiene un nombre y no un `None`.
SIN_EL_BLOQUE = object()

DEL_EQUIPO = "miembro-1@ejemplo.org"


def _app_producto():
    """El panel público, sin resolutor de roles (solo dominio)."""
    from segunlaia.api.panel.app import create_panel_app
    from segunlaia.api.panel.logos import CatalogoLogos
    from segunlaia.api.panel.store import PanelStoreEstatico
    from tests.api.panel.datos_panel import DATOS

    return create_panel_app(
        PanelStoreEstatico(DATOS), logos=CatalogoLogos(), servir_front=False)


# Una ruta protegida de cada app. No se eligen por lo que devuelven sino
# porque están detrás de `require_user`: lo que se mira es el código.
PUERTAS = {
    "producto": (_app_producto, "/api/grilla"),
}


@pytest.fixture
def pedir(monkeypatch):
    """Pide una ruta protegida de una puerta con unos claims dados.

    Sustituye SOLO `verify_firebase_token`. Todo lo que viene después
    —emisor, proveedor, dominio, el 401/403— es el código real.
    """
    def hacer(puerta: str, firebase=PROVEEDOR_EXIGIDO):
        claims = {
            "iss": f"https://securetoken.google.com/{proyecto()}",
            "aud": proyecto(),
            "sub": "uid-de-prueba",
            "email": DEL_EQUIPO,
            "email_verified": True,
        }
        if firebase is not SIN_EL_BLOQUE:
            claims["firebase"] = {"sign_in_provider": firebase}

        monkeypatch.setattr(
            google_id_token, "verify_firebase_token",
            lambda token, request, audience=None, **kw: dict(claims))

        construir, ruta = PUERTAS[puerta]
        cli = TestClient(construir(), raise_server_exceptions=False)
        # Modificado (seguridad, 2026-11-23): un token con forma de ID token;
        # «el-token» hoy se rechaza antes de llegar a la librería.
        return cli.get(ruta, headers={
            "Authorization": "Bearer eyJhbGciOiJSUzI1NiIsImtpZCI6ImsifQ.e30.c2lu"})

    return hacer


@pytest.mark.parametrize("puerta", sorted(PUERTAS))
class TestCadaPuertaExigeHaberEntradoConGoogle:

    def test_entrado_con_google_entra(self, pedir, puerta):
        """La mitad positiva de la pinza: la puerta deja pasar al que
        corresponde, así que los dos negativos de abajo hablan del
        proveedor y no de que la app esté rebotando todo."""
        assert pedir(puerta).status_code == 200

    def test_entrado_con_CONTRASENA_no_entra(self, pedir, puerta):
        """El mutante, a través de la app entera. La cuenta es la misma
        —`miembro-1@ejemplo.org`, verificada, del dominio— y el token es para este
        proyecto y de este emisor: lo único distinto es con qué se entró."""
        assert pedir(puerta, firebase="password").status_code == 401

    def test_sin_el_claim_tampoco_entra(self, pedir, puerta):
        """El claim ausente, no vacío. Que rebote no alcanza: que rebote
        **por diseño** se fija en `tests/api/test_firebase_auth.py`, donde
        se mira que la ausencia tenga su propio mensaje."""
        assert pedir(puerta, firebase=SIN_EL_BLOQUE).status_code == 401

    def test_el_rechazo_es_401_y_no_403(self, pedir, puerta):
        """401 y 403 no son intercambiables para el front: el 401 limpia el
        token y vuelve a mostrar el gate —que ofrece un solo login, el de
        Google— y el 403 no se reintenta. Como el arreglo de este caso es
        volver a entrar, el código tiene que ser el que provoca el
        reintento.

        En el back-office el 403 además ya significa otra cosa —«tu cuenta
        no tiene el rol»—, que es exactamente el diagnóstico equivocado:
        mandaría a pedirle un rol a alguien a quien no le falta ninguno."""
        for malo in ("password", "phone", "anonymous", SIN_EL_BLOQUE):
            r = pedir(puerta, firebase=malo)
            assert r.status_code == 401, (malo, r.status_code, r.text)

    def test_el_cuerpo_del_401_no_dice_nada_del_proveedor(self, pedir, puerta):
        """El mensaje no es un oráculo de la configuración del proyecto:
        no distingue «viene otro proveedor» de «no viene el claim», ni
        nombra cuáles están habilitados. Misma disciplina que el 403 de
        `ACCESO_RESTRINGIDO` en `auth.py`, que no revela que existan altas
        de cuentas de fuera ni quién las tiene."""
        cuerpos = {pedir(puerta, firebase=f).text
                   for f in ("password", SIN_EL_BLOQUE)}
        assert len(cuerpos) == 1, cuerpos
        unico = cuerpos.pop().lower()
        for soplo in ("google", "provider", "proveedor", "password",
                      "sign_in", "firebase", "contraseña"):
            assert soplo not in unico, (soplo, unico)


def test_no_queda_ninguna_app_con_login_fuera_de_esta_lista():
    """La lista de arriba tiene que ser TODAS las puertas, y eso es lo que
    este archivo no puede afirmar solo mirándose.

    `segunlaia/api/` tiene cuatro frentes con factory; el cuarto —`api/app.py`,
    la API del harvester— no monta login de Firebase. Si mañana lo montara, o
    si apareciera un quinto, este test se pone rojo y obliga a decidir: entra a
    `PUERTAS`, o se escribe acá por qué no.

    Mutante: agregar una app con `make_firebase_token_verifier()` y olvidarse
    de sumarla arriba. Los cinco casos de la clase seguirían verdes para las
    tres que sí están.
    """
    import pathlib

    raiz = pathlib.Path(__file__).resolve().parents[2] / "segunlaia/api"
    con_firebase = {
        p.relative_to(raiz).as_posix()
        for p in raiz.rglob("app.py")
        if "make_firebase_token_verifier(" in p.read_text()
    }
    assert con_firebase == {"panel/app.py"}, (
        "cambió el conjunto de apps que construyen el verificador de "
        f"Firebase: {sorted(con_firebase)}. Cada una es una puerta y tiene "
        "que estar en `PUERTAS`, o hay que escribir acá por qué no.")
    # Y que estén CONTADAS: sin esta línea, sacar `backoffice` de `PUERTAS`
    # deja este test verde —el conjunto de arriba lo saca del disco, no de
    # la lista— y la clase de más arriba, también: pasaría a probar dos
    # puertas en vez de tres sin un solo rojo.
    assert len(PUERTAS) == len(con_firebase), (
        f"{len(con_firebase)} apps construyen el verificador de Firebase y "
        f"`PUERTAS` nombra {len(PUERTAS)}: {sorted(PUERTAS)}")
