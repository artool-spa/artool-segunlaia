"""El login de los dos paneles: Firebase Auth, y el `audience` validado.

**Qué se prueba y por qué.** El verificador anterior era
`verify_oauth2_token(token, request)` **sin `audience`**. Firma válida y
vigencia bastaban: un ID token de Google emitido para CUALQUIER otra
aplicación entraba. No era una comprobación olvidada en un `if`, era una
comprobación que el llamado no hacía.

`verify_firebase_token(..., audience=proyecto)` la hace por construcción. Y
eso es una propiedad de la librería, no una creencia: acá se firma un token
de verdad con una llave generada en el test y se comprueba que **el mismo
token** entra con su `audience` y rebota con otro. Si Google cambiara ese
comportamiento, este archivo se pone rojo.

**Sin red.** Los certificados de Google se sustituyen por la llave pública
del test (`_fetch_certs`); todo lo demás —parseo, firma, `exp`, `aud`— es el
código real de `google-auth`.
"""
from __future__ import annotations

import time

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from google.auth import crypt, jwt
from google.oauth2 import id_token as google_id_token

from segunlaia.api.auth import make_require_user
from segunlaia.api.errors import ApiError
from segunlaia.api.firebase import (
    PROVEEDOR_EXIGIDO,
    PROYECTO_POR_DEFECTO,
    make_firebase_token_verifier,
    proveedor_de_entrada,
    proyecto,
    web_config,
)

PROYECTO = "mi-proyecto"
KID = "kid-de-prueba"

# Centinela de la fixture `firmar`: un claim con este valor NO VIAJA en el
# token. Existe porque «ausente» y «vacío» son dos casos distintos y el que
# importa es el AUSENTE —ver `TestSeExigeHaberEntradoConGoogle`—, y porque
# `firmar(firebase=None)` probaría otra cosa: un claim presente y nulo.
QUITAR = object()

# Modificado (seguridad, 2026-11-23): los tests que sustituyen
# `verify_firebase_token` pasaban «lo-que-sea» o «x» como token. Ahora el
# verificador rechaza sin red lo que no tiene forma de ID token
# (`exigir_forma_de_jwt`), así que pasan uno con la forma y nada más.
TOKEN_CON_FORMA = "eyJhbGciOiJSUzI1NiIsImtpZCI6ImsifQ.e30.c2lu"


@pytest.fixture(scope="module")
def llaves():
    """Una llave RSA del test. Se genera una vez: cuesta décimas de segundo."""
    k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    privada = k.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption()).decode()
    publica = k.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    return privada, publica


@pytest.fixture
def firmar(llaves, monkeypatch):
    """Firma un ID token como lo haría Firebase, y hace que `google-auth`
    acepte la llave del test en vez de salir a buscar las de Google."""
    privada, publica = llaves
    monkeypatch.setattr(
        google_id_token, "_fetch_certs", lambda request, url: {KID: publica})
    firmante = crypt.RSASigner.from_string(privada, key_id=KID)

    def hacer(**cambios) -> str:
        ahora = int(time.time())
        carga = {
            "iss": f"https://securetoken.google.com/{PROYECTO}",
            "aud": PROYECTO,
            "sub": "uid-de-prueba",
            "auth_time": ahora,
            "iat": ahora,
            "exp": ahora + 3600,
            "email": "miembro-1@ejemplo.org",
            "email_verified": True,
            # El bloque que Firebase pone en TODO ID token que emite, y de
            # donde sale el proveedor con el que se entró. Va en la carga
            # por defecto porque el token por defecto de esta fixture es el
            # token de alguien que entró bien; los tests que miran el
            # proveedor lo pisan con `firmar(firebase=...)`.
            "firebase": {"sign_in_provider": PROVEEDOR_EXIGIDO,
                         "identities": {"email": ["miembro-1@ejemplo.org"]}},
        }
        carga.update(cambios)
        return jwt.encode(
            firmante,
            {k: v for k, v in carga.items() if v is not QUITAR}).decode()

    return hacer


class TestElAudienceSeValidaPorConstruccion:
    """El agujero que este cambio vino a cerrar, probado con un token real."""

    def test_el_token_de_ESTE_proyecto_entra(self, firmar):
        claims = make_firebase_token_verifier(PROYECTO)(firmar())
        assert claims["email"] == "miembro-1@ejemplo.org"

    def test_el_token_de_OTRA_aplicacion_rebota(self, firmar):
        """El mismo token, firmado por el mismo emisor, con la misma
        vigencia: lo único distinto es para qué aplicación se emitió."""
        token = firmar(aud="otra-app", iss="https://securetoken.google.com/otra-app")
        with pytest.raises(Exception):
            make_firebase_token_verifier(PROYECTO)(token)

    def test_el_control_positivo_del_agujero_viejo(self, firmar):
        """**Este test documenta el defecto, no una preferencia.**

        Sin `audience` el token de otra aplicación PASA. Si alguien
        «simplificara» el verificador quitando el argumento, el test de
        arriba se pondría rojo; este explica por qué.
        """
        # Con `iss` coherente con el `aud` ajeno: `google-auth` >= 2.6x ya
        # exige `iss == securetoken.google.com/<aud>` y un token ajeno con
        # el `iss` de ESTE proyecto lo rechazaría esa capa, no la ausencia
        # de `audience` (que es lo que este test documenta).
        ajeno = firmar(aud="otra-app", iss="https://securetoken.google.com/otra-app")
        assert google_id_token.verify_firebase_token(ajeno, None)["email"]
        with pytest.raises(Exception):
            google_id_token.verify_firebase_token(ajeno, None, audience=PROYECTO)

    def test_sin_proyecto_NO_se_construye_un_verificador(self):
        """`audience=None` no valida nada. Que el verificador se niegue a
        existir es mejor que un verificador que deja pasar todo: se levanta
        al construir la app, no en la primera petición."""
        with pytest.raises(ValueError, match="cualquier otra aplicación"):
            make_firebase_token_verifier("")

    def test_el_audience_que_se_pasa_es_el_proyecto(self, monkeypatch):
        """Mira el ARGUMENTO, no solo el resultado. Un verificador que
        validara contra un proyecto distinto del que usa el navegador
        fallaría igual, pero por otro motivo y sin dejar rastro."""
        visto = {}

        def espia(token, request, audience=None, **kw):
            visto["audience"] = audience
            return {"iss": f"https://securetoken.google.com/{PROYECTO}",
                    "email": "miembro-1@ejemplo.org", "email_verified": True,
                    "firebase": {"sign_in_provider": PROVEEDOR_EXIGIDO}}

        monkeypatch.setattr(google_id_token, "verify_firebase_token", espia)
        make_firebase_token_verifier(PROYECTO)(TOKEN_CON_FORMA)
        assert visto["audience"] == PROYECTO
        assert visto["audience"] == web_config()["projectId"], (
            "el servidor valida contra un proyecto y el navegador entra con "
            "otro: nadie podría entrar, y el mensaje no lo diría")


class TestElEmisorTambienSeComprueba:
    """Los certificados de `securetoken@system` firman los tokens de TODOS
    los proyectos de Firebase, así que la firma sola no distingue proyectos.
    Hoy el `audience` ya alcanza; el `iss` es la segunda vuelta de llave."""

    # Dos capas rechazan un `iss` ajeno: `google-auth` >= 2.6x (compara
    # `iss` con el `aud` del token, y lanza `InvalidValue`, que es un
    # `ValueError`) y la nuestra (`iss` contra el proyecto). Con un token
    # real solo se puede afirmar que ALGUNA rebota; que la nuestra rebota
    # por sí sola lo afirman los dos tests con `verify_firebase_token`
    # sustituido, que valen para cualquier versión de la librería.

    def test_un_emisor_que_no_es_el_del_proyecto_rebota(self, firmar):
        token = firmar(iss="https://securetoken.google.com/otro-proyecto")
        with pytest.raises(ValueError):
            make_firebase_token_verifier(PROYECTO)(token)

    def test_sin_iss_tambien_rebota(self, firmar):
        with pytest.raises(ValueError):
            make_firebase_token_verifier(PROYECTO)(firmar(iss=""))
        with pytest.raises(ValueError):
            make_firebase_token_verifier(PROYECTO)(firmar(iss=QUITAR))

    @pytest.mark.parametrize("iss", [
        "https://securetoken.google.com/otro-proyecto", "", None])
    def test_nuestra_capa_rechaza_el_emisor_aunque_la_libreria_lo_deje_pasar(
            self, monkeypatch, iss):
        """La librería sustituida devuelve claims con `iss` ajeno o sin él,
        con todo lo demás correcto: solo puede rebotar nuestro chequeo."""
        claims = {"email": "miembro-1@ejemplo.org", "email_verified": True,
                  "firebase": {"sign_in_provider": PROVEEDOR_EXIGIDO}}
        if iss is not None:
            claims["iss"] = iss
        monkeypatch.setattr(google_id_token, "verify_firebase_token",
                            lambda token, request, audience=None, **kw: claims)
        with pytest.raises(ValueError, match="emitió"):
            make_firebase_token_verifier(PROYECTO)(TOKEN_CON_FORMA)

    def test_el_emisor_correcto_pasa_por_nuestra_capa(self, monkeypatch):
        claims = {"iss": f"https://securetoken.google.com/{PROYECTO}",
                  "email": "miembro-1@ejemplo.org", "email_verified": True,
                  "firebase": {"sign_in_provider": PROVEEDOR_EXIGIDO}}
        monkeypatch.setattr(google_id_token, "verify_firebase_token",
                            lambda token, request, audience=None, **kw: claims)
        assert make_firebase_token_verifier(PROYECTO)(TOKEN_CON_FORMA) is claims


class TestSeExigeHaberEntradoConGoogle:
    """`firebase.sign_in_provider == "google.com"`.

    Hasta acá la puerta comparaba el SUFIJO del correo: entraba quien
    presentara un token con `email_verified` y un correo `@ejemplo.org`. Eso
    alcanzaba, pero por un motivo que no estaba comprobado en ninguna parte:
    medido sobre el proyecto `mi-proyecto`, el único proveedor
    habilitado es `google.com` —sin email/password, sin teléfono, sin
    anónimo, sin blocking functions—. Es **configuración de consola**: se
    desarma desde una pantalla, sin tocar el repo ni esta suite, y sin que
    nada se ponga rojo. Habilitar email/password convertiría «tener la
    cuenta de Google de la empresa» en «haber registrado una contraseña
    contra una dirección `@ejemplo.org`», que no es la misma propiedad.

    El claim ya viaja en el token que `make_firebase_token_verifier`
    verifica hoy, así que comprobarlo no agrega dependencias, ni una llamada
    de red, ni latencia: convierte en comprobación lo que era una suposición
    sobre la consola.
    """

    def test_un_token_entrado_con_google_entra(self, firmar):
        """El positivo. Sin él los dos negativos de abajo seguirían verdes
        aunque el verificador rebotara TODO, que es la otra forma de romper
        esto."""
        assert make_firebase_token_verifier(PROYECTO)(firmar())["email"]

    def test_un_token_entrado_con_CONTRASENA_rebota(self, firmar):
        """**El mutante.** Mismo emisor, mismo `audience`, misma vigencia,
        el mismo `miembro-1@ejemplo.org` y `email_verified: True`: lo único distinto
        es cómo se acuñó la credencial. Es exactamente el token que
        existiría el día en que alguien habilitara email/password en la
        consola, y es el que entraba antes de exigir el proveedor. Si se le quita el
        chequeo a `verificar`, este test se pone rojo."""
        token = firmar(firebase={"sign_in_provider": "password"})
        with pytest.raises(ValueError, match="no se obtuvo entrando con"):
            make_firebase_token_verifier(PROYECTO)(token)

    def test_un_token_SIN_el_claim_tampoco_entra(self, firmar):
        """**El control que importa más que el mutante.** El claim AUSENTE
        —no vacío: ausente— tiene que rebotar por diseño.

        Escrito en línea, `claims.get("firebase", {}).get("sign_in_provider")
        != "google.com"` rebota este token, y se parece mucho a una
        comprobación. Pero ese `!=` también da verdadero con un typo en el
        nombre del claim, y también lo daría el día en que Firebase anidara
        el dato en otra parte: el mismo resultado que acá significa «entró
        con otra cosa» significaría allá «no estoy mirando nada». Un rebote
        que no distingue esos dos casos es un rebote que funciona de
        casualidad.

        Por eso la ausencia es un caso nombrado, con su propio mensaje — y
        es el mensaje lo que fija este test, no solo el rebote. Si mañana el
        chequeo volviera a ser un `.get()` en línea, el token seguiría
        rebotando, el test del mutante seguiría verde, y lo único que se
        perdería es justo lo que se afirma acá abajo.
        """
        with pytest.raises(ValueError, match="no declara"):
            make_firebase_token_verifier(PROYECTO)(firmar(firebase=QUITAR))
        with pytest.raises(ValueError) as otro:
            make_firebase_token_verifier(PROYECTO)(
                firmar(firebase={"sign_in_provider": "password"}))
        assert "no declara" not in str(otro.value), (
            "el claim ausente y el proveedor distinto salen con el mismo "
            "mensaje: el verificador no los está distinguiendo, y entonces "
            "el rebote del ausente no es una decisión")

    @pytest.mark.parametrize("bloque", [
        {},                            # el bloque, pero sin el campo
        {"sign_in_provider": ""},      # el campo, pero vacío
        {"sign_in_provider": None},    # el campo, pero nulo
        {"sign_in_provider": 7},       # el campo, pero no es un string
        "google.com",                  # el bloque no es un objeto…
        ["google.com"],                # …y el valor correcto está adentro
    ])
    def test_lo_que_no_dice_con_que_proveedor_se_entro_vale_None(self, bloque):
        """Los dos últimos casos son el punto: traen el string correcto en
        alguna parte y aun así la respuesta es «no se sabe». Un chequeo
        escrito como una búsqueda de texto los aceptaría."""
        assert proveedor_de_entrada({"firebase": bloque}) is None

    def test_y_sin_el_bloque_firebase_tambien_vale_None(self):
        assert proveedor_de_entrada({}) is None

    def test_el_unico_valor_que_pasa_es_el_de_google(self):
        assert proveedor_de_entrada(
            {"firebase": {"sign_in_provider": "google.com"}}) == "google.com"
        assert PROVEEDOR_EXIGIDO == "google.com", (
            "es el valor que Firebase pone en el claim tras un login con "
            "Google: cambiar esta constante cambia quién entra")

    def test_la_falla_es_401_y_no_403(self, firmar):
        """Un 403 —«tu cuenta no entra»— le diría algo falso: la misma
        persona, con el mismo correo y la misma casilla `email_verified`,
        puede presentar un token con `google.com` un segundo después. Lo que
        no sirve es la credencial, no el usuario; el arreglo es volver a
        entrar, y el reintento que el 401 provoca cae en un gate que ofrece
        un solo login (`GoogleAuthProvider` + `signInWithPopup`, en
        `segunlaia/api/panel/static/app.js`). O sea que el reintento es
        precisamente el que arregla el problema."""
        require = make_require_user(make_firebase_token_verifier(PROYECTO))
        for token in (firmar(firebase={"sign_in_provider": "password"}),
                      firmar(firebase=QUITAR)):
            with pytest.raises(ApiError) as e:
                require(f"Bearer {token}")
            assert e.value.status_code == 401

    def test_y_el_401_no_dice_NADA_del_proveedor(self, firmar):
        """**El mensaje no es un oráculo.** `make_require_user` no propaga
        el texto de la excepción del verificador: traduce CUALQUIER falla al
        mismo «ID token inválido o expirado». La puerta contesta igual ante
        un `audience` ajeno, un emisor equivocado, un proveedor distinto y
        un claim ausente, así que nadie puede usarla para averiguar qué
        proveedores tiene habilitados el proyecto, ni para distinguir «no
        viene el claim» de «viene otro».

        Es la misma disciplina del 403 de `ACCESO_RESTRINGIDO` en
        `auth.py`, que no revela que exista una lista ni quién está en ella.
        """
        require = make_require_user(make_firebase_token_verifier(PROYECTO))
        mensajes = set()
        for token in (firmar(firebase={"sign_in_provider": "password"}),
                      firmar(firebase=QUITAR),
                      firmar(aud="otra-app"),
                      firmar(iss="https://securetoken.google.com/otro")):
            with pytest.raises(ApiError) as e:
                require(f"Bearer {token}")
            mensajes.add(e.value.message)
        assert len(mensajes) == 1, (
            f"la puerta contesta distinto según por qué falló el token: "
            f"{mensajes}. Eso la convierte en un oráculo de la "
            "configuración del proyecto.")
        unico = mensajes.pop()
        for soplo in ("google", "provider", "proveedor", "password",
                      "sign_in", "firebase", "contraseña"):
            assert soplo not in unico.lower(), (unico, soplo)


class TestLoQueSIGUE_decidiendo_el_dominio:
    """El `audience` dice de qué aplicación es el token. **Quién puede
    entrar lo sigue decidiendo `make_require_user`**, y con el código que
    corresponde: 401 «entrá de nuevo» contra 403 «tu cuenta no entra». El
    front los trata distinto —el 401 se reintenta, el 403 no— así que
    confundirlos deja al usuario en un bucle mostrando el mismo error.
    """

    def _require(self, firmar):
        return make_require_user(make_firebase_token_verifier(PROYECTO))

    def test_una_cuenta_del_dominio_entra(self, firmar):
        claims = self._require(firmar)(f"Bearer {firmar()}")
        assert claims["email"] == "miembro-1@ejemplo.org"

    def test_una_cuenta_de_otro_dominio_es_403_y_no_401(self, firmar):
        token = firmar(email="alguien@gmail.com")
        with pytest.raises(ApiError) as e:
            self._require(firmar)(f"Bearer {token}")
        assert e.value.status_code == 403

    def test_un_correo_sin_verificar_es_403(self, firmar):
        with pytest.raises(ApiError) as e:
            self._require(firmar)(f"Bearer {firmar(email_verified=False)}")
        assert e.value.status_code == 403

    def test_un_token_de_otra_app_es_401_y_no_403(self, firmar):
        """Es una credencial que no vale, no una cuenta que no entra."""
        token = firmar(aud="otra-app")
        with pytest.raises(ApiError) as e:
            self._require(firmar)(f"Bearer {token}")
        assert e.value.status_code == 401

    def test_un_token_vencido_es_401(self, firmar):
        ahora = int(time.time())
        token = firmar(iat=ahora - 7200, exp=ahora - 3600)
        with pytest.raises(ApiError) as e:
            self._require(firmar)(f"Bearer {token}")
        assert e.value.status_code == 401

    def test_sin_header_es_401(self, firmar):
        with pytest.raises(ApiError) as e:
            self._require(firmar)(None)
        assert e.value.status_code == 401


class TestLaConfigDelNavegadorYLaDelServidorSonUnaSola:
    """Si el `projectId` del navegador y el `audience` del servidor pudieran
    separarse, el login dejaría de funcionar sin que nada lo dijera: el
    usuario entraría bien en Google y el panel contestaría 401."""

    def test_el_projectId_es_el_proyecto_que_valida_el_servidor(self):
        assert web_config()["projectId"] == proyecto() == PROYECTO_POR_DEFECTO

    def test_apuntar_a_otro_proyecto_mueve_LAS_DOS_cosas(self):
        env = {"FIREBASE_PROJECT_ID": "otro-proyecto"}
        assert proyecto(env) == "otro-proyecto"
        cfg = web_config(env)
        assert cfg["projectId"] == "otro-proyecto"
        assert cfg["authDomain"] == "otro-proyecto.firebaseapp.com"

    def test_una_variable_vacia_no_es_una_configuracion(self):
        assert proyecto({"FIREBASE_PROJECT_ID": ""}) == PROYECTO_POR_DEFECTO

    def test_la_config_web_trae_lo_que_initializeApp_necesita(self):
        cfg = web_config()
        assert cfg["apiKey"] and cfg["authDomain"] and cfg["projectId"]
        assert set(cfg) == {"apiKey", "authDomain", "projectId",
                            "messagingSenderId", "appId"}

    def test_fuera_de_projectId_ningun_valor_nombra_el_proyecto(self):
        """`projectId` es el único residual: el SDK lo exige y es el
        `audience` del servidor. `storageBucket` lo nombraba y ningún front
        usa Storage."""
        env = {"FIREBASE_AUTH_DOMINIOS": "segunlaia.mi-dominio.example"}
        cfg = web_config(env, host="segunlaia.mi-dominio.example")
        resto = {k: v for k, v in cfg.items() if k != "projectId"}
        assert "mi-proyecto" not in " ".join(resto.values()).lower(), resto

    def test_el_appId_es_el_de_LA_app_registrada(self):
        """El `appId` se dio mal una vez y nadie lo habría notado.

        Primero llegó el `appId` de una app web creada de prueba y después
        el de la de verdad. El nombre de una app web es una etiqueta de la
        consola y no una URL; quien decide si el login funciona bajo el
        dominio nuevo es la lista de dominios autorizados del proyecto, que no
        vive en el repo. **No participa en la verificación del token**
        —`verify_firebase_token` valida contra el `projectId`— así que un
        `appId` equivocado no abre ningún agujero, pero tampoco se queja:
        ningún test lo miraba y el error habría viajado entero hasta
        producción.

        Se fija el valor exacto a propósito. Es un identificador, no una
        decisión de diseño: si cambia, tiene que cambiarlo alguien que sepa
        de qué app está hablando.
        """
        assert web_config()["appId"] == "1:000000000000:web:0000000000000000000000"

    def test_el_appId_y_el_sender_hablan_del_MISMO_proyecto(self):
        """La invariante detrás del valor fijo, y la que caza de verdad un
        copiar-pegar desde otro proyecto: un `appId` de Firebase es
        `1:<número de proyecto>:web:<hash>`, y ese número es el mismo
        `messagingSenderId`. Dos valores de proyectos distintos pasarían el
        test de arriba solo si alguien actualizó uno y no el otro.
        """
        cfg = web_config()
        partes = cfg["appId"].split(":")
        assert partes[0] == "1" and partes[2] == "web", cfg["appId"]
        assert partes[1] == cfg["messagingSenderId"], (
            f"el appId habla del proyecto {partes[1]} y el messagingSenderId "
            f"del {cfg['messagingSenderId']}: uno de los dos quedó viejo")

    def test_no_hay_ni_un_secreto_en_la_config_web(self):
        """Control explícito, porque «es público por diseño» es justo la
        frase con la que se cuela algo que no lo es. La `apiKey` de Firebase
        identifica al proyecto y no autoriza nada; lo que NO puede aparecer
        es material de servicio."""
        plano = " ".join(str(v) for v in web_config().values()).lower()
        for prohibido in ("private_key", "begin private", "client_secret",
                          "serviceaccount", "-----begin"):
            assert prohibido not in plano, prohibido
