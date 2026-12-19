"""El navegador con que los tests MIRAN la pantalla.

Primero `chrome-headless-shell` (el de Playwright o el de Puppeteer): es un
binario sin interfaz y no se registra como app. El Chrome de
`/Applications` en `--headless=new` sí lo hace en macOS: cada corrida de la
suite hacía saltar un ícono en el Dock. Ese queda solo como último recurso.

`SEGUNLAIA_CHROME=/ruta/al/binario` fuerza uno.
"""

from __future__ import annotations

import functools
import os
import re
import shutil
from pathlib import Path

_HOME = Path.home()

# Los patrones de las cachés de Playwright y Puppeteer, de la versión más
# nueva a la más vieja dentro de cada una.
_SHELLS = (
    (_HOME / "Library/Caches/ms-playwright", "chromium_headless_shell-*/chrome-headless-shell-*/chrome-headless-shell"),
    (_HOME / ".cache/ms-playwright", "chromium_headless_shell-*/chrome-headless-shell-*/chrome-headless-shell"),
    (_HOME / ".cache/puppeteer", "chrome-headless-shell/*/chrome-headless-shell-*/chrome-headless-shell"),
)

_CHROMES = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
)


def chrome() -> str | None:
    forzado = os.environ.get("SEGUNLAIA_CHROME")
    if forzado:
        return forzado if Path(forzado).exists() else None
    for raiz, patron in _SHELLS:
        hallados = sorted(raiz.glob(patron), reverse=True)
        if hallados:
            return str(hallados[0])
    for c in _CHROMES:
        if Path(c).exists():
            return c
    return shutil.which("google-chrome") or shutil.which("chromium")


_IMPORTA_DE_AQUI = re.compile(r"^from tests\.api\.navegador import (\([^)]*\)|[^\n]*)", re.M)


@functools.cache
def archivo_de_navegador(ruta: Path) -> bool:
    """El archivo de tests lanza Chrome: importa `chrome` de este módulo.

    Todo arnés de navegador busca el binario con `chrome()` de aquí (con o sin alias); es la
    marca que ya vigila `test_navegador_se_cierra.py`. Se lee el texto y no el módulo
    importado porque quien reparte los tests (el proceso que manda en xdist) no los importa.
    """
    try:
        texto = Path(ruta).read_text(encoding="utf-8")
    except OSError:
        return False
    return any(re.search(r"\bchrome\b", m.group(1)) for m in _IMPORTA_DE_AQUI.finditer(texto))


# ── Que ninguna prueba deje un navegador vivo ───────────────────────────
#
# Los arneses `.mjs` lanzan Chrome como hijo de node (`tests/navegador.mjs`
# lo cierra en `finally` y ante señales). El hueco es el SIGKILL: cuando el
# `timeout` de `subprocess.run` mata a node, ningún handler corre y Chrome
# queda huérfano (ppid 1). Por eso todo arnés se lanza con `correr`, que le da
# su propio grupo de procesos y lo mata ENTERO —node, Chrome y sus hijos— si
# hay timeout, excepción o interrupción. Al terminar bien también barre el
# grupo: nada de lo que el arnés lanzó sobrevive a la llamada.
import signal
import subprocess

# Los perfiles de Chrome de las pruebas: `<tmp>/segunlaia-chrome-<sesión>-…`
# (lo crea `perfilTemporal` en `tests/navegador.mjs`; mismo prefijo en ambos).
PREFIJO_PERFIL = "segunlaia-chrome-"
VARIABLE_SESION = "SEGUNLAIA_NAV_SESION"


def _matar_grupo(pgid: int) -> None:
    try:
        os.killpg(pgid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass  # ya no queda nadie en el grupo


def correr(args, *, timeout=None, input=None, capture_output=False, text=None,
           check=False, **kw) -> subprocess.CompletedProcess:
    """`subprocess.run` que no deja procesos vivos detrás.

    Misma firma de uso que `subprocess.run` para lo que los arneses necesitan.
    """
    if kw.get("start_new_session") is False:
        raise ValueError("correr() siempre usa su propio grupo de procesos")
    kw["start_new_session"] = True
    if capture_output:
        kw["stdout"] = subprocess.PIPE
        kw["stderr"] = subprocess.PIPE
    _registrar_lanzamiento()  # antes del Popen: un arnés a medio lanzar también cuenta
    proc = subprocess.Popen(args, text=text, **kw)
    pgid = proc.pid  # start_new_session: node es el líder de su grupo
    try:
        try:
            salida, error = proc.communicate(input=input, timeout=timeout)
        except subprocess.TimeoutExpired as e:
            _matar_grupo(pgid)
            proc.communicate()
            raise subprocess.TimeoutExpired(e.cmd, timeout) from None
        except BaseException:  # Ctrl-C, SystemExit, excepción de xdist…
            _matar_grupo(pgid)
            proc.wait()
            raise
        resultado = subprocess.CompletedProcess(args, proc.returncode, salida, error)
        if check:
            resultado.check_returncode()
        return resultado
    finally:
        _matar_grupo(pgid)  # lo que node dejó vivo al salir, también


_PROC = Path("/proc")


class ListadoNoDisponible(RuntimeError):
    """El entorno no deja listar procesos (un sandbox sin `ps`)."""


class SinComprobarTrasLanzar(RuntimeError):
    """No se pueden listar procesos y la sesión SÍ lanzó un arnés de navegador:
    no hay cómo saber si quedó Chrome vivo."""


def marca_de_lanzamiento(sesion: str) -> Path:
    """Archivo que deja `correr` la primera vez que la sesión lanza un arnés."""
    import tempfile

    return Path(tempfile.gettempdir()) / f"segunlaia-nav-lanzo-{sesion}"


def _registrar_lanzamiento() -> None:
    sesion = os.environ.get(VARIABLE_SESION)
    if sesion:
        marca_de_lanzamiento(sesion).touch()


def huerfanos_de_la_sesion(sesion: str) -> list[tuple[int, str]]:
    """Mata y devuelve los procesos vivos con el perfil de la sesión.

    Si el entorno no deja listar procesos: sin arnés lanzado en la sesión no
    pudo quedar ningún navegador y se devuelve `[]`; con arnés lanzado, se
    levanta `SinComprobarTrasLanzar` (la sesión no puede darse por limpia).
    """
    try:
        return matar_con_perfil(sesion)
    except ListadoNoDisponible as e:
        if marca_de_lanzamiento(sesion).exists():
            raise SinComprobarTrasLanzar(str(e)) from e
        return []


def _ps() -> list[tuple[int, str]]:
    """(pid, línea de comandos completa) de todos los procesos.

    En Linux se lee /proc/<pid>/cmdline: exacto y sin tope de ancho. Con
    `ps` a secas, procps recorta la línea al ancho de la terminal (80 columnas
    sin tty) y el `--user-data-dir=` largo de un perfil temporal queda fuera.
    En macOS no hay /proc: `ps -ww` (sin tope de ancho).
    """
    if (_PROC / "self/cmdline").exists():
        filas = []
        for d in _PROC.iterdir():
            if not d.name.isdigit():
                continue
            try:
                crudo = (d / "cmdline").read_bytes()
            except OSError:
                continue  # el proceso terminó entre el listado y la lectura
            cmd = crudo.replace(b"\0", b" ").decode(errors="replace").strip()
            if cmd:
                filas.append((int(d.name), cmd))
        return filas
    try:
        salida = subprocess.run(["ps", "-axww", "-o", "pid=,command="], capture_output=True,
                                text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError) as e:
        raise ListadoNoDisponible(f"no se pudo listar los procesos con `ps`: {e}") from e
    filas = []
    for linea in salida.splitlines():
        pid, _, cmd = linea.strip().partition(" ")
        if pid.isdigit():
            filas.append((int(pid), cmd))
    return filas


def procesos_con_perfil(sesion: str) -> list[tuple[int, str]]:
    """Procesos vivos cuyo `--user-data-dir` es un perfil de ESTA sesión.

    Se reconoce por el argumento exacto `--user-data-dir=<…>/segunlaia-chrome-<sesión>-`,
    nunca por «chrome» ni «headless»: el navegador de una persona no coincide.
    """
    marca = f"/{PREFIJO_PERFIL}{sesion}-"
    propio = os.getpid()
    hallados = []
    for pid, cmd in _ps():
        if pid == propio or "--user-data-dir=" not in cmd:
            continue
        dir_ = cmd.split("--user-data-dir=", 1)[1]
        if marca in dir_.split(" --", 1)[0]:
            hallados.append((pid, cmd))
    return hallados


def matar_con_perfil(sesion: str) -> list[tuple[int, str]]:
    """Mata los procesos de `procesos_con_perfil` y devuelve los que halló.

    Cada PID se vuelve a verificar contra el prefijo justo antes de la señal
    (el PID pudo reciclarse desde que se listó).
    """
    hallados = procesos_con_perfil(sesion)
    vigentes = {pid for pid, _ in procesos_con_perfil(sesion)}
    for pid, _ in hallados:
        if pid in vigentes:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    return hallados


def borrar_perfiles(sesion: str) -> None:
    """Borra los perfiles de la sesión que node no alcanzó a borrar (SIGKILL)."""
    import tempfile

    for d in Path(tempfile.gettempdir()).glob(f"{PREFIJO_PERFIL}{sesion}-*"):
        shutil.rmtree(d, ignore_errors=True)
    marca_de_lanzamiento(sesion).unlink(missing_ok=True)
