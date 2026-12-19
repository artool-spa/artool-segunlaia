"""Ninguna prueba deja un navegador vivo.

El hueco: el `timeout` de `subprocess.run` mata a node con SIGKILL, el
handler de cierre del arnés no corre y Chrome (hijo de node) queda huérfano.
Estas pruebas lanzan un arnés con Chrome real, lo cortan a mitad de camino de
cada manera posible y comprueban que no queda ningún proceso con el perfil de
la prueba.
"""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests.api import navegador
from tests.api.navegador import (
    PREFIJO_PERFIL, VARIABLE_SESION, chrome, correr, matar_con_perfil, procesos_con_perfil,
)

ARNES = Path(__file__).parent / "navegador_arnes_prueba.mjs"
NODE = shutil.which("node")
CHROME = chrome()

necesita_chrome = pytest.mark.skipif(NODE is None or CHROME is None, reason="falta node o Chrome")


@pytest.fixture
def sesion(monkeypatch):
    """Una sesión propia de la prueba: el prefijo no se cruza con el de pytest."""
    s = f"prueba{os.getpid()}x{time.monotonic_ns()}"
    monkeypatch.setenv(VARIABLE_SESION, s)
    yield s
    matar_con_perfil(s)  # red de seguridad: una falla no deja Chrome vivo
    navegador.borrar_perfiles(s)


def _quedan(s: str, hasta: float = 5.0):
    """Procesos que siguen vivos tras darles hasta `hasta` segundos para caer."""
    t0 = time.monotonic()
    while time.monotonic() - t0 < hasta:
        if not procesos_con_perfil(s):
            return []
        time.sleep(0.1)
    return procesos_con_perfil(s)


def _lanzar_a_mano(s: str, *extra):
    """Arnés vivo y con Chrome ya arriba; devuelve el Popen de node."""
    p = subprocess.Popen([NODE, str(ARNES), CHROME, *extra], stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, start_new_session=True,
                         env={**os.environ, VARIABLE_SESION: s})
    linea = p.stdout.readline()
    if not linea.startswith("LISTO"):
        os.killpg(p.pid, signal.SIGKILL)
        pytest.fail(f"el arnés no arrancó: {linea!r} {p.communicate()[1]}")
    return p


@necesita_chrome
def test_control_subprocess_run_con_timeout_deja_chrome_huerfano(sesion):
    """Control: con el patrón de antes (subprocess.run + spawn directo) Chrome
    sobrevive al SIGKILL de node. Si esto dejara de pasar, el hueco que cierran
    las demás pruebas ya no existiría."""
    with pytest.raises(subprocess.TimeoutExpired):
        subprocess.run([NODE, str(ARNES), CHROME, "antiguo"], capture_output=True,
                       text=True, timeout=15, env={**os.environ, VARIABLE_SESION: sesion})
    assert _quedan(sesion, 1.0), "con el patrón antiguo Chrome debía quedar huérfano"


@necesita_chrome
def test_timeout_de_correr_no_deja_chrome(sesion):
    with pytest.raises(subprocess.TimeoutExpired):
        correr([NODE, str(ARNES), CHROME], capture_output=True, text=True, timeout=15,
               env={**os.environ, VARIABLE_SESION: sesion})
    assert _quedan(sesion) == []


@necesita_chrome
def test_timeout_de_correr_cae_aunque_el_arnes_no_use_el_helper(sesion):
    """Un arnés escrito a la antigua (spawn directo) también cae: muere el grupo entero."""
    with pytest.raises(subprocess.TimeoutExpired):
        correr([NODE, str(ARNES), CHROME, "antiguo"], capture_output=True, text=True,
               timeout=15, env={**os.environ, VARIABLE_SESION: sesion})
    assert _quedan(sesion) == []


@necesita_chrome
@pytest.mark.parametrize("senal", [signal.SIGTERM, signal.SIGINT])
def test_senal_a_node_cierra_chrome_y_borra_el_perfil(sesion, senal):
    """Lado JS: node se interrumpe y su helper mata a Chrome por su cuenta."""
    p = _lanzar_a_mano(sesion)
    try:
        perfiles = [cmd.split("--user-data-dir=", 1)[1].split(" --", 1)[0]
                    for _, cmd in procesos_con_perfil(sesion)]
        assert perfiles
        p.send_signal(senal)
        p.wait(timeout=10)
        assert _quedan(sesion) == []
        assert not any(Path(d).exists() for d in perfiles)
    finally:
        if p.poll() is None:
            os.killpg(p.pid, signal.SIGKILL)
        p.communicate()


@necesita_chrome
def test_sigkill_a_node_a_mitad_de_camino_cae_con_el_grupo(sesion):
    """Node muere sin avisar (SIGKILL): Chrome queda huérfano hasta que el
    lanzador mata el grupo, que es lo que hace `correr`."""
    p = _lanzar_a_mano(sesion)
    try:
        os.kill(p.pid, signal.SIGKILL)
        p.wait(timeout=10)
        assert _quedan(sesion, 1.0), "Chrome debía sobrevivir al SIGKILL de node"
        os.killpg(p.pid, signal.SIGKILL)
        assert _quedan(sesion) == []
    finally:
        p.communicate()


@necesita_chrome
def test_interrupcion_dentro_de_correr_mata_el_grupo(sesion, monkeypatch):
    """Ctrl-C o excepción de xdist mientras `correr` espera: el grupo cae y la excepción sale."""
    original = subprocess.Popen.communicate

    def interrumpe(self, *a, **k):
        if self.args[0] != NODE:  # el `ps` de la guardia usa el mismo communicate
            return original(self, *a, **k)
        t0 = time.monotonic()
        while time.monotonic() - t0 < 20 and not procesos_con_perfil(sesion):
            time.sleep(0.1)  # deja que Chrome arranque y entonces interrumpe
        monkeypatch.setattr(subprocess.Popen, "communicate", original)
        raise KeyboardInterrupt

    monkeypatch.setattr(subprocess.Popen, "communicate", interrumpe)
    with pytest.raises(KeyboardInterrupt):
        correr([NODE, str(ARNES), CHROME], capture_output=True, text=True,
               env={**os.environ, VARIABLE_SESION: sesion})
    assert _quedan(sesion) == []


#: Un «Chrome» de mentira con lo que hace el de verdad al morir: un hijo con el mismo
#: `--user-data-dir` sobrevive al principal unos instantes y vuelve a crear la carpeta del
#: perfil. En el CI lo hacían el gpu-process y el network service: el zygote los lanza justo
#: después del SIGKILL al principal y el perfil reaparecía después de `rmSync`. Como los hijos
#: de Chrome en Linux (setproctitle), el hijo reescribe su línea de comandos en UN solo
#: argumento con espacios (`$0` de perl hace lo mismo): quien lo busque argumento por argumento
#: no lo encuentra.
CHROME_CON_HIJO_TARDIO = r'''
import os, subprocess, sys, time
HIJO = r"""
my $p = $ENV{PERFIL_FALSO};
$0 = "chrome --type=gpu-process --user-data-dir=$p --no-sandbox";
open(my $f, ">", "$p/hijo_listo"); close($f);
my $padre = getppid();
select(undef, undef, undef, 0.02) while getppid() == $padre;
select(undef, undef, undef, 0.3);
mkdir $p; mkdir "$p/Default";
select(undef, undef, undef, 0.3);
"""
perfil = next(a for a in sys.argv if a.startswith("--user-data-dir=")).split("=", 1)[1]
subprocess.Popen(["perl", "-e", HIJO], env={**os.environ, "PERFIL_FALSO": perfil})
# El principal NO publica el puerto hasta que el hijo ya reescribió su línea de comandos y lo
# avisó: antes esperaba 0,3 s fijos, y en un runner cargado perl todavía no había arrancado
# cuando el test miraba (veía solo al principal: «debía haber principal e hijo»).
limite = time.time() + 60
while not os.path.exists(os.path.join(perfil, "hijo_listo")) and time.time() < limite:
    time.sleep(0.02)
with open(os.path.join(perfil, "DevToolsActivePort"), "w") as f:
    f.write("1\n/x\n")
time.sleep(120)
'''


@pytest.mark.skipif(NODE is None or shutil.which("perl") is None, reason="falta node o perl")
@pytest.mark.parametrize("senal", [signal.SIGTERM, signal.SIGINT])
def test_el_hijo_huerfano_que_recrea_el_perfil_tambien_cae(sesion, tmp_path, senal):
    """El cierre mata a todo proceso con el perfil, no solo al principal, y el perfil no vuelve."""
    falso = tmp_path / "chrome_falso.py"
    falso.write_text(CHROME_CON_HIJO_TARDIO)
    raiz_js = Path(navegador.__file__).parents[1]
    js = (f"import {{ lanzarChrome, perfilTemporal }} from {(raiz_js / 'navegador.mjs').as_uri()!r};"
          f"import {{ esperarPuerto }} from {(raiz_js / 'arranque_chrome.mjs').as_uri()!r};"
          "const perfil = perfilTemporal('hijo');"
          f"const proc = lanzarChrome({sys.executable!r}, [{str(falso)!r}, `--user-data-dir=${{perfil}}`],"
          " { stdio: ['ignore', 'ignore', 'pipe'] });"
          "await esperarPuerto(perfil, proc);"
          "console.log(`LISTO ${perfil}`);"
          "await new Promise((r) => setTimeout(r, 120000));")
    p = subprocess.Popen([NODE, "--input-type=module", "-e", js], stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, start_new_session=True,
                         env={**os.environ, VARIABLE_SESION: sesion})
    try:
        linea = p.stdout.readline()
        assert linea.startswith("LISTO "), f"el arnés no arrancó: {linea!r}"
        perfil = Path(linea.split(" ", 1)[1].strip())
        assert len(procesos_con_perfil(sesion)) == 2, f"debía haber principal e hijo: {procesos_con_perfil(sesion)}"
        p.send_signal(senal)
        p.wait(timeout=10)
        time.sleep(1.0)  # más que lo que tarda el hijo en volver a crear la carpeta
        assert procesos_con_perfil(sesion) == []
        assert not perfil.exists(), "un hijo de Chrome volvió a crear el perfil después del cierre"
    finally:
        if p.poll() is None:
            os.killpg(p.pid, signal.SIGKILL)
        p.communicate()


@pytest.mark.skipif(NODE is None, reason="falta node")
def test_helper_rechaza_un_perfil_sin_el_prefijo_del_repo():
    js = ("import { lanzarChrome } from %r;"
          "try { lanzarChrome('/bin/echo', ['--user-data-dir=/tmp/otro']); console.log('LANZO'); }"
          "catch (e) { console.log('RECHAZO'); }") % (Path(navegador.__file__).parents[1] / "navegador.mjs").as_uri()
    r = subprocess.run([NODE, "--input-type=module", "-e", js], capture_output=True, text=True, timeout=30)
    assert r.stdout.strip() == "RECHAZO", r.stdout + r.stderr


def test_todo_lo_que_lanza_un_navegador_usa_los_puntos_comunes():
    """Un arnés nuevo que lance Chrome a la antigua rompería la garantía sin
    que ninguna prueba lo notara: se vigila por lectura."""
    import re

    tests = Path(__file__).parents[1]
    sin_helper = [str(p.relative_to(tests)) for p in tests.rglob("*.mjs")
                  if re.search(r"--remote-debugging|\bspawn\(chrome", p.read_text())
                  and "lanzarChrome(" not in p.read_text()
                  and p.name not in {"navegador.mjs", "navegador_arnes_prueba.mjs"}]
    assert sin_helper == [], f"lanzan Chrome sin `lanzarChrome` de tests/navegador.mjs: {sin_helper}"
    sin_correr = [str(p.relative_to(tests)) for p in tests.rglob("*.py")
                  if "from tests.api.navegador import chrome" in p.read_text()
                  and re.search(r"\bsubprocess\.(run|Popen|check_output|call)\(", p.read_text())
                  and p.name != Path(__file__).name]
    assert sin_correr == [], f"lanzan un arnés de navegador sin `correr` de tests/api/navegador.py: {sin_correr}"


def test_guardia_halla_y_mata_solo_el_prefijo_exacto(sesion, tmp_path):
    """La guardia reconoce `--user-data-dir=…/segunlaia-chrome-<sesión>-` y nada más."""
    dormir = "import time; time.sleep(60)"
    propio = tmp_path / f"{PREFIJO_PERFIL}{sesion}-x"
    otra_sesion = tmp_path / f"{PREFIJO_PERFIL}{sesion}OTRA-x"
    de_una_persona = tmp_path / "chrome-de-una-persona"
    ps = [subprocess.Popen([sys.executable, "-c", dormir, f"--user-data-dir={d}"])
          for d in (propio, otra_sesion, de_una_persona)]
    try:
        time.sleep(0.5)
        assert [pid for pid, _ in procesos_con_perfil(sesion)] == [ps[0].pid]
        matar_con_perfil(sesion)
        assert ps[0].wait(timeout=5) == -signal.SIGKILL
        assert ps[1].poll() is None and ps[2].poll() is None
    finally:
        for p in ps:
            p.kill()
            p.wait()
