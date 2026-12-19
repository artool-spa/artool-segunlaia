"""Guardia de los tests que tocan servicios reales.

Un test que usa BigQuery, Firestore, GCS, Cloud Run o la red lleva
`@pytest.mark.servicio_real` (o `pytestmark` a nivel de módulo) y queda fuera
de la corrida por defecto (`addopts` en `pyproject.toml`). Esta guardia
mantiene hermético lo que NO lleva la marca: durante cada test sin marca,
pedir credenciales de Google (`google.auth.default`) o conectar a una
dirección que no sea de la máquina local falla como falla sin credenciales ni
red (`DefaultCredentialsError`, `ConnectionRefusedError`), tengan o no el
entorno de quien corre. Además la guardia anota el intento, y si el test
terminó **saltado** (el patrón de los tests vivos: «sin credenciales, se
salta») lo convierte en fallo: quitar la marca de un test vivo se ve en rojo,
con o sin credenciales locales. Un test sin marca que degrada con gracia
(p. ej. el panel que arranca sin Firestore) sigue pasando.
"""
from __future__ import annotations

import ipaddress
import os
import socket

import pytest

# La configuración de acceso es obligatoria en el código (sin valor por
# omisión; ver `segunlaia/api/auth.py`). Los tests corren con los mismos
# valores que declaran los manifiestos de despliegue; los tests de la
# configuración borran estas variables a propósito.
os.environ.setdefault("DOMINIO_PERMITIDO", "ejemplo.org")
os.environ.setdefault("ADMIN_DE_ARRANQUE", "administrador@ejemplo.org")
os.environ.setdefault("CORREO_DE_CONTACTO", "contacto@ejemplo.org")
os.environ.setdefault("CORREO_DE_PRIVACIDAD", "privacidad@ejemplo.org")
# Los scripts del pipeline no tienen proyecto ni dataset por omisión (ver
# `scripts/_destino.py`): fallan al importarse sin estas variables. Los tests
# las declaran con los valores que sus aserciones ya suponen (los del proyecto
# anterior; no se abre ningún cliente real: ver la guardia más abajo). Los
# tests de `_destino` y de las guardias las borran a propósito.
os.environ.setdefault("BQ_PROJECT", "mi-proyecto")
os.environ.setdefault("BQ_DATASET", "segunlaia")

import os

# El código no trae proyecto ni claves por omisión: los tests corren contra
# valores ficticios, sin credenciales ni red.
for _clave, _valor in {
    "GCP_PROJECT": "mi-proyecto",
    "BQ_PROJECT": "mi-proyecto",
    "FIREBASE_API_KEY": "clave-web-de-prueba",
    "FIREBASE_MESSAGING_SENDER_ID": "000000000000",
    "FIREBASE_APP_ID": "1:000000000000:web:0000000000000000000000",
}.items():
    os.environ[_clave] = _valor

#: Tests que en el árbol público no aplican (leen archivos que no se publican).
_NO_APLICAN = {'tests/api/panel/test_fondo_fijado.py::test_falabella_va_al_claro_aunque_la_medida_lo_mande_al_oscuro': 'lee '
                                                                                                         'assets/logos/, '
                                                                                                         'que '
                                                                                                         'no '
                                                                                                         'se '
                                                                                                         'publica',
 'tests/api/panel/test_logos_dos_versiones.py::test_la_tabla_coincide_con_volver_a_medir_los_archivos_con_version_oscura': 'lee '
                                                                                                                           'assets/logos/, '
                                                                                                                           'que '
                                                                                                                           'no '
                                                                                                                           'se '
                                                                                                                           'publica',
 'tests/api/panel/test_logos_dos_versiones.py::test_toda_marca_con_imagen_resuelve_una_version_oscura_declarada': 'lee '
                                                                                                                  'assets/logos/, '
                                                                                                                  'que '
                                                                                                                  'no '
                                                                                                                  'se '
                                                                                                                  'publica',
 'tests/api/panel/test_tema_pintado.py::TestLosLogosConPapelFijado::test_el_papel_de_cada_clase_de_tile': 'pinta '
                                                                                                          'los '
                                                                                                          'logos '
                                                                                                          'de '
                                                                                                          'assets/logos/, '
                                                                                                          'que '
                                                                                                          'no '
                                                                                                          'se '
                                                                                                          'publica',
 'tests/api/panel/test_tema_pintado.py::TestLosLogosConPapelFijado::test_el_provisorio_conserva_sus_dos_senales_en_los_dos_temas': 'pinta '
                                                                                                                                   'los '
                                                                                                                                   'logos '
                                                                                                                                   'de '
                                                                                                                                   'assets/logos/, '
                                                                                                                                   'que '
                                                                                                                                   'no '
                                                                                                                                   'se '
                                                                                                                                   'publica',
 'tests/api/panel/test_tema_pintado.py::TestLosLogosConPapelFijado::test_ningun_logo_con_imagen_queda_en_blanco': 'pinta '
                                                                                                                  'los '
                                                                                                                  'logos '
                                                                                                                  'de '
                                                                                                                  'assets/logos/, '
                                                                                                                  'que '
                                                                                                                  'no '
                                                                                                                  'se '
                                                                                                                  'publica',
 'tests/api/panel/test_tinta_de_logo.py::TestElPngSeDecodificaSinPIL::test_los_activos_reales_son_512x256': 'lee '
                                                                                                            'assets/logos/, '
                                                                                                            'que '
                                                                                                            'no '
                                                                                                            'se '
                                                                                                            'publica',
 'tests/api/panel/test_tinta_de_logo.py::TestElVeredictoSaleDeUnUmbralQueSeMueveEnUnaLinea::test_los_testigos_caen_donde_corresponde': 'lee '
                                                                                                                                       'assets/logos/, '
                                                                                                                                       'que '
                                                                                                                                       'no '
                                                                                                                                       'se '
                                                                                                                                       'publica',
 'tests/api/panel/test_tinta_de_logo.py::TestLaMedidaDiceCuantaTintaSeLeeSobreCadaPapel::test_el_blanco_sobre_papel_claro_no_se_lee': 'lee '
                                                                                                                                      'assets/logos/, '
                                                                                                                                      'que '
                                                                                                                                      'no '
                                                                                                                                      'se '
                                                                                                                                      'publica',
 'tests/api/panel/test_tinta_de_logo.py::TestLaMedidaDiceCuantaTintaSeLeeSobreCadaPapel::test_la_tinta_oscura_se_lee_sobre_papel_claro': 'lee '
                                                                                                                                         'assets/logos/, '
                                                                                                                                         'que '
                                                                                                                                         'no '
                                                                                                                                         'se '
                                                                                                                                         'publica',
 'tests/api/panel/test_tinta_de_logo.py::TestLaTablaEsReproducibleYCubreElUniverso::test_la_tabla_coincide_con_volver_a_medir_el_archivo': 'lee '
                                                                                                                                           'assets/logos/, '
                                                                                                                                           'que '
                                                                                                                                           'no '
                                                                                                                                           'se '
                                                                                                                                           'publica',
 'tests/test_brand_logos.py::test_michelob_ultra_tiene_su_id_y_su_logo': 'lee assets/logos/, que '
                                                                         'no se publica',
 'tests/test_brand_logos.py::test_resueltos_tienen_archivo_existente_y_es_png_valido': 'lee '
                                                                                       'assets/logos/, '
                                                                                       'que no se '
                                                                                       'publica',
 'tests/test_marcas_rubros_medidos.py::test_cada_marca_nueva_tiene_su_monograma': 'exige el '
                                                                                  'archivo de cada '
                                                                                  'logo en '
                                                                                  'assets/logos/, '
                                                                                  'que no se '
                                                                                  'publica',
 'tests/test_marcas_universo_10_rubros.py::test_cada_marca_nueva_tiene_su_monograma': 'exige el '
                                                                                      'archivo de '
                                                                                      'cada logo '
                                                                                      'en '
                                                                                      'assets/logos/, '
                                                                                      'que no se '
                                                                                      'publica'}


def pytest_collection_modifyitems(config, items):
    for item in items:
        motivo = _NO_APLICAN.get(item.nodeid.split("[")[0])
        if motivo:
            item.add_marker(pytest.mark.skip(reason=motivo))


_VIOLACIONES: list[str] = []


def _es_local(direccion) -> bool:
    if not isinstance(direccion, tuple):  # AF_UNIX y similares
        return True
    host = direccion[0]
    if isinstance(host, bytes):
        host = host.decode()
    if host in ("localhost", ""):
        return True
    try:
        ip = ipaddress.ip_address(host.split("%")[0])
    except ValueError:
        return False
    return ip.is_loopback or ip.is_unspecified


def _prohibir(que: str, excepcion: Exception):
    _VIOLACIONES.append(que)
    raise excepcion


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_protocol(item, nextitem):
    """Envuelve setup + call + teardown del test, así también los fixtures
    de módulo o sesión que se construyen en su setup quedan vigilados."""
    if item.get_closest_marker("servicio_real"):
        yield
        return
    import google.auth

    _VIOLACIONES.clear()
    original_default = google.auth.default
    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex

    def default(*a, **k):
        from google.auth.exceptions import DefaultCredentialsError
        _prohibir("google.auth.default (credenciales de Google Cloud)",
                  DefaultCredentialsError(
                      "sin credenciales: el test no lleva servicio_real"))

    def connect(self, direccion):
        if not _es_local(direccion):
            _prohibir(f"conexión de red a {direccion!r}", ConnectionRefusedError(
                "sin red: el test no lleva servicio_real"))
        return original_connect(self, direccion)

    def connect_ex(self, direccion):
        if not _es_local(direccion):
            _prohibir(f"conexión de red a {direccion!r}", ConnectionRefusedError(
                "sin red: el test no lleva servicio_real"))
        return original_connect_ex(self, direccion)

    google.auth.default = default
    socket.socket.connect = connect
    socket.socket.connect_ex = connect_ex
    try:
        yield
    finally:
        google.auth.default = original_default
        socket.socket.connect = original_connect
        socket.socket.connect_ex = original_connect_ex


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    rep = outcome.get_result()
    if _VIOLACIONES and not item.get_closest_marker("servicio_real"):
        if rep.outcome == "skipped":
            rep.outcome = "failed"
            rep.longrepr = (
                "ServicioRealSinMarca: " + "; ".join(sorted(set(_VIOLACIONES)))
                + " — el test se saltó por eso y no lleva "
                "`@pytest.mark.servicio_real`")


# ── El panel exige el rol `panel` a TODAS las cuentas ────────────────────
#
# Hasta el lanzamiento, ni una cuenta @ejemplo.org entra al panel sin el rol.
# Casi todos los tests del panel hablan de OTRA cosa (la ficha, el
# comparador, el buzón…) y firman con una cuenta @ejemplo.org sin
# preocuparse de roles. Para ellos, `create_panel_app` recibe por defecto un
# resolutor que da el rol a quien pida entrar. Quien pasa `resolutor=`
# —incluido `resolutor=None`, «nadie tiene rol»— conserva exactamente lo que
# pidió: los tests de la puerta (`test_acceso_externos.py`,
# `test_panel_exige_rol.py`) lo hacen siempre.
def _instalar_resolutor_por_defecto_del_panel() -> None:
    import functools

    from segunlaia.api.panel import app as app_mod
    from segunlaia.api.roles import ROL_PANEL

    class TodosConPanel:
        def roles_de(self, _correo):
            return frozenset({ROL_PANEL})

    original = app_mod.create_panel_app

    @functools.wraps(original)
    def con_resolutor(*args, **kw):
        kw.setdefault("resolutor", TodosConPanel())
        return original(*args, **kw)

    app_mod.create_panel_app = con_resolutor


_instalar_resolutor_por_defecto_del_panel()


# ── Ningún navegador de las pruebas sobrevive a la sesión ────────────────
#
# Los arneses de navegador lanzan Chrome con un perfil `segunlaia-chrome-<sesión>-…`
# (`tests/navegador.mjs`). La sesión es el PID del proceso de pytest que
# manda; con xdist, los workers heredan la variable. Al terminar la sesión,
# el proceso que manda busca procesos vivos con ESE prefijo exacto: si hay,
# los mata (verificando cada PID contra el prefijo justo antes) y hace
# fallar la corrida informando los PID. No toca nada que no lleve el prefijo
# de su propia sesión: ni el Chrome de una persona ni los de otra corrida.
import os as _os


# ── Un módulo de navegador, un solo worker ───────────────────────────────
#
# El fixture que corre el arnés de un módulo es `scope="module"`: corre una vez
# por WORKER que recibe tests de ese módulo. Con `-n auto` y el reparto `load`,
# los tests de un mismo módulo caían en los dos workers del runner de 2 núcleos
# y el arnés corría dos veces a la vez (dos Chrome con WebGL por software que
# se quitan la CPU entre ellos y a los demás). Este reparto manda cada archivo
# que lanza Chrome entero a un worker; el resto sigue test por test.
#
# No se usa `xdist_group` + `--dist loadgroup`: xdist 3.8 arma el grupo
# reescribiendo `item._nodeid`, y desde pytest 9.2 el id sale de `item._id`;
# el grupo se pierde sin aviso y el módulo vuelve a repartirse.
@pytest.hookimpl(optionalhook=True)
def pytest_xdist_make_scheduler(config, log):
    if config.getvalue("dist") != "load":
        return None  # quien pidió otro reparto con `--dist` lo conserva
    from xdist.scheduler import LoadScopeScheduling

    from tests.api.navegador import archivo_de_navegador

    raiz = config.rootpath

    class UnArnesPorModulo(LoadScopeScheduling):
        def _split_scope(self, nodeid: str) -> str:
            archivo = nodeid.split("::", 1)[0]
            return archivo if archivo_de_navegador(raiz / archivo) else nodeid

    return UnArnesPorModulo(config, log)


def _es_trabajador(config) -> bool:
    return hasattr(config, "workerinput")


def pytest_configure(config):
    if not _es_trabajador(config):
        _os.environ.setdefault("SEGUNLAIA_NAV_SESION", str(_os.getpid()))


def pytest_sessionfinish(session, exitstatus):
    if _es_trabajador(session.config):
        return  # los demás workers pueden seguir con su Chrome en marcha
    from tests.api.navegador import (
        SinComprobarTrasLanzar, borrar_perfiles, huerfanos_de_la_sesion,
    )

    sesion = _os.environ.get("SEGUNLAIA_NAV_SESION")
    if not sesion:
        return
    informe = session.config.pluginmanager.get_plugin("terminalreporter")
    try:
        huerfanos = huerfanos_de_la_sesion(sesion)
    except SinComprobarTrasLanzar as e:
        borrar_perfiles(sesion)
        mensaje = ("NO SE PUDO COMPROBAR QUE NO QUEDARAN NAVEGADORES: la sesión lanzó "
                   f"arneses de navegador y el entorno no deja listar procesos ({e}). "
                   "Correr las pruebas de navegador donde `ps` funcione.")
        if informe is not None:
            informe.write_line(mensaje, red=True)
        else:
            print(mensaje)
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
        return
    borrar_perfiles(sesion)
    if huerfanos:
        detalle = "\n".join(f"  PID {pid}: {cmd[:160]}" for pid, cmd in huerfanos)
        mensaje = ("NAVEGADORES VIVOS AL TERMINAR LA SESION: alguna prueba dejó "
                   f"{len(huerfanos)} proceso(s) con perfil segunlaia-chrome-{sesion}- "
                   f"(ya terminados):\n{detalle}")
        if informe is not None:
            informe.write_line(mensaje, red=True)
        else:
            print(mensaje)
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
