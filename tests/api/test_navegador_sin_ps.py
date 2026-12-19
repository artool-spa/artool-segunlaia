"""La guardia de navegadores en un entorno que no deja listar procesos.

Un sandbox sin `ps` no debe hacer fallar una corrida que no lanzó ningún
navegador. Si la corrida SÍ lanzó un arnés, no hay cómo comprobar que no
quedó Chrome vivo y la corrida falla igual que con un huérfano.
Estas pruebas no lanzan ningún navegador.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from tests.api import navegador
from tests.api.navegador import VARIABLE_SESION

CONFTEST = Path(__file__).resolve().parents[1] / "conftest.py"


@pytest.fixture
def sesion(monkeypatch):
    s = f"sinps{os.getpid()}x{time.monotonic_ns()}"
    monkeypatch.setenv(VARIABLE_SESION, s)
    yield s
    navegador.marca_de_lanzamiento(s).unlink(missing_ok=True)


@pytest.fixture
def sin_ps(monkeypatch, tmp_path):
    """Ni /proc ni `ps`: lo que ve un sandbox sin permiso de procesos."""
    monkeypatch.setattr(navegador, "_PROC", tmp_path / "sin-proc")

    def negado(args, **kw):
        if args and args[0] == "ps":
            raise PermissionError(1, "Operation not permitted", "ps")
        return subprocess.run(args, **kw)

    monkeypatch.setattr(navegador.subprocess, "run", negado)


def test_sin_ps_el_listado_dice_que_no_esta_disponible(sin_ps):
    with pytest.raises(navegador.ListadoNoDisponible):
        navegador._ps()


def test_ps_que_termina_con_error_tambien_es_listado_no_disponible(monkeypatch, tmp_path):
    monkeypatch.setattr(navegador, "_PROC", tmp_path / "sin-proc")

    def falla(args, **kw):
        raise subprocess.CalledProcessError(1, args, "", "ps: operation not permitted")

    monkeypatch.setattr(navegador.subprocess, "run", falla)
    with pytest.raises(navegador.ListadoNoDisponible):
        navegador._ps()


def test_sin_ps_y_sin_arnes_lanzado_no_hay_huerfanos(sesion, sin_ps):
    assert navegador.huerfanos_de_la_sesion(sesion) == []


def test_sin_ps_y_con_arnes_lanzado_no_se_da_por_limpia(sesion, sin_ps):
    navegador.marca_de_lanzamiento(sesion).touch()
    with pytest.raises(navegador.SinComprobarTrasLanzar):
        navegador.huerfanos_de_la_sesion(sesion)


def test_correr_deja_la_marca_y_borrar_perfiles_la_quita(sesion):
    marca = navegador.marca_de_lanzamiento(sesion)
    assert not marca.exists()
    navegador.correr([sys.executable, "-c", "pass"], timeout=30)
    assert marca.exists()
    navegador.borrar_perfiles(sesion)
    assert not marca.exists()


def test_con_ps_la_guardia_sigue_listando(sesion):
    """Donde `ps` (o /proc) funciona, se lista y se mata como siempre: la
    marca no cambia nada."""
    dormir = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)",
                               f"--user-data-dir=/tmp/{navegador.PREFIJO_PERFIL}{sesion}-x"])
    try:
        time.sleep(0.5)
        assert [p for p, _ in navegador.huerfanos_de_la_sesion(sesion)] == [dormir.pid]
        assert dormir.wait(timeout=5) != 0
    finally:
        dormir.kill()
        dormir.wait()


def _conftest(request):
    for p in request.config.pluginmanager.get_plugins():
        if Path(getattr(p, "__file__", "") or "").resolve() == CONFTEST:
            return p
    raise AssertionError("no se halló tests/conftest.py entre los plugins")


def _cierre(request, sesion, monkeypatch):
    lineas = []
    sesion_falsa = NS(config=NS(pluginmanager=NS(get_plugin=lambda n: NS(
        write_line=lambda m, **k: lineas.append(m)))), exitstatus=0)
    monkeypatch.setenv("SEGUNLAIA_NAV_SESION", sesion)
    _conftest(request).pytest_sessionfinish(sesion_falsa, 0)
    return sesion_falsa.exitstatus, lineas


def test_cierre_de_sesion_sin_ps_y_sin_navegador_no_falla(request, sesion, sin_ps, monkeypatch):
    estado, lineas = _cierre(request, sesion, monkeypatch)
    assert estado == 0 and lineas == []


def test_cierre_de_sesion_sin_ps_tras_lanzar_un_arnes_falla(request, sesion, sin_ps, monkeypatch):
    navegador.marca_de_lanzamiento(sesion).touch()
    estado, lineas = _cierre(request, sesion, monkeypatch)
    assert estado == pytest.ExitCode.TESTS_FAILED
    assert lineas and "NO SE PUDO COMPROBAR" in lineas[0]
