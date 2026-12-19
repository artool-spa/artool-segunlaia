"""Tests del watchdog (hallazgo real: cuelgue de 68 min sin morir ni
avisar, ver docstring de segunlaia/watchdog.py). Timeouts e intervalos
cortos (milisegundos) para que la suite corra rápido sin perder realismo
— es la MISMA lógica de threading, solo con umbrales chicos."""
import threading
import time

from segunlaia.watchdog import Watchdog


class TestWatchdog:
    def test_no_dispara_si_hay_heartbeats_seguidos(self):
        fired = threading.Event()
        wd = Watchdog(timeout_s=0.08, check_interval_s=0.01,
                     on_timeout=lambda *a: fired.set())
        wd.start()
        try:
            for _ in range(10):
                time.sleep(0.02)
                wd.heartbeat("sigo vivo")
            assert not fired.is_set()
        finally:
            wd.stop()

    def test_dispara_si_no_hay_heartbeat_a_tiempo(self):
        fired = threading.Event()
        calls = []
        wd = Watchdog(timeout_s=0.05, check_interval_s=0.01,
                     on_timeout=lambda elapsed, ctx: (calls.append((elapsed, ctx)), fired.set()))
        wd.start()
        try:
            wd.heartbeat("procesando unidad X")
            assert fired.wait(timeout=2.0), "el watchdog nunca disparó"
        finally:
            wd.stop()
        assert len(calls) == 1
        elapsed, ctx = calls[0]
        assert elapsed >= 0.05
        assert ctx == "procesando unidad X"

    def test_dispara_una_sola_vez(self):
        calls = []
        wd = Watchdog(timeout_s=0.02, check_interval_s=0.01,
                     on_timeout=lambda *a: calls.append(a))
        wd.start()
        time.sleep(0.3)  # varias vueltas del chequeo, de sobra para disparar
        wd.stop()
        assert len(calls) == 1  # nunca más de una vez, aunque el hilo siga vivo un rato

    def test_stop_antes_del_timeout_evita_el_disparo(self):
        fired = threading.Event()
        wd = Watchdog(timeout_s=0.05, check_interval_s=0.01,
                     on_timeout=lambda *a: fired.set())
        wd.start()
        wd.stop()  # se detiene ANTES de que pase el timeout
        time.sleep(0.15)
        assert not fired.is_set()

    def test_contexto_vacio_por_defecto_si_nunca_se_llamo_heartbeat_con_texto(self):
        calls = []
        wd = Watchdog(timeout_s=0.02, check_interval_s=0.01,
                     on_timeout=lambda elapsed, ctx: calls.append(ctx))
        wd.start()
        time.sleep(0.15)
        wd.stop()
        assert calls == [""]

    def test_default_on_timeout_termina_el_proceso(self, monkeypatch):
        """Sin monkeypatchear os._exit, este test mataría el runner de
        tests — se verifica que el default LLAMA a os._exit(1), sin
        dejar que de verdad ocurra."""
        killed = []
        monkeypatch.setattr("os._exit", lambda code: killed.append(code))
        wd = Watchdog(timeout_s=0.02, check_interval_s=0.01)  # on_timeout default
        wd.start()
        time.sleep(0.15)
        wd.stop()
        assert killed == [1]
