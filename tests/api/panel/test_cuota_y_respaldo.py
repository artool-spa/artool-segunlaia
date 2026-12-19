"""Lo que queda de una auditoría del panel.

1. Un 429 del balanceador (Cloud Armor) se dice en llano en el front.
2. `/api/respuesta/{id}` valida el id contra el conjunto de la corrida SIN
   consultar: un id inventado es 404 y no cuesta nada.
3. Si BigQuery no responde al refrescar una entrada vencida de la caché
   principal, se sirve la vencida (el pin no cambió) y se avisa en el log.
"""
from __future__ import annotations

import logging
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel import cache as C
from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import BigQueryPanelStore, PanelStoreEstatico
from tests.api.panel import datos_grupos as G
from tests.api.panel import test_ficha_c22 as FC
from tests.api.panel.altas_falsas import resolutor_del_equipo_y_altas

APP_JS = Path(__file__).resolve().parents[3] / "segunlaia/api/panel/static/app.js"
TEXTO = "Cuota de tráfico alcanzada desde tu IP. Intenta de nuevo en un minuto."


# ── 1 · 429 en el front ──────────────────────────────────────────────────


def _js() -> str:
    return APP_JS.read_text(encoding="utf-8")


def test_el_texto_de_cuota_es_el_pedido() -> None:
    assert f'const TEXTO_CUOTA = "{TEXTO}";' in _js()


def test_pedir_trata_el_429_antes_que_el_401() -> None:
    """Un 429 no se arregla volviendo a entrar: si cayera en la rama del 401
    mandaría al login a quien solo tiene que esperar."""
    js = _js()
    cuerpo = js[js.index("async function pedir(url)"):]
    cuerpo = cuerpo[:cuerpo.index("\n}\n")]
    i429 = cuerpo.index("r.status === 429")
    assert i429 < cuerpo.index("r.status === 401") < cuerpo.index("r.status === 403")
    assert "throw errorDeCuota()" in cuerpo[i429:i429 + 80]


def test_la_carga_inicial_muestra_el_texto_y_no_el_login() -> None:
    js = _js()
    arranque = js[js.index("async function arrancar()"):]
    arranque = arranque[:arranque.index("\n}\n")]
    assert "rc.status === 429" in arranque
    assert arranque.index("rc.status === 429") < arranque.index("await entrar()")
    carga = js[js.index("async function cargarElPanel()"):]
    carga = carga[:carga.index("\n}\n")]
    assert 'e.codigo === "cuota" ? TEXTO_CUOTA' in carga


def test_el_envio_de_opinion_dice_la_cuota() -> None:
    js = _js()
    i = js.index('const r = await pedirCrudo("/api/feedback"')
    assert "if (r.status === 429) return malo(TEXTO_CUOTA);" in js[i:i + 500]


# ── 2 · El id de respuesta se valida sin consultar ───────────────────────


class _Contado(PanelStoreEstatico):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.consultas = {"respuesta_por_id": 0, "ids_de_respuestas": 0}

    def respuesta_por_id(self, *a, **k):
        self.consultas["respuesta_por_id"] += 1
        return super().respuesta_por_id(*a, **k)

    def ids_de_respuestas(self):
        self.consultas["ids_de_respuestas"] += 1
        return super().ids_de_respuestas()


def _cliente(store):
    app = create_panel_app(store, logos=CatalogoLogos(), token_verifier=FC._verificador_falso,
                           jerarquia=G.jerarquia(), resolutor=resolutor_del_equipo_y_altas([]))
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    return c


def test_un_id_inventado_es_404_sin_consultar_la_respuesta() -> None:
    s = _Contado(FC._datos_respuesta())
    c = _cliente(s)
    for i in range(50):
        assert c.get(f"/api/respuesta/{i:064x}").status_code == 404
    assert s.consultas["respuesta_por_id"] == 0
    assert s.consultas["ids_de_respuestas"] == 1, "el conjunto se lee una vez"


def test_un_id_que_existe_se_sigue_sirviendo() -> None:
    s = _Contado(FC._datos_respuesta())
    r = _cliente(s).get(f"/api/respuesta/{FC.RID_MARCA}")
    assert r.status_code == 200 and s.consultas["respuesta_por_id"] == 1


def test_el_conjunto_vence_con_el_universo() -> None:
    from segunlaia.api.panel.app import UniversoDelPanel

    t = {"ahora": 0.0}
    s = _Contado(FC._datos_respuesta())
    u = UniversoDelPanel(s, segundos=60, reloj=lambda: t["ahora"])
    assert u.tiene_respuesta(FC.RID_MARCA) and not u.tiene_respuesta("f" * 64)
    t["ahora"] += 59
    u.tiene_respuesta(FC.RID_MARCA)
    assert s.consultas["ids_de_respuestas"] == 1
    t["ahora"] += 2
    u.tiene_respuesta(FC.RID_MARCA)
    assert s.consultas["ids_de_respuestas"] == 2


class _ClienteSQL:
    def __init__(self):
        self.sql = []

    def query(self, sql, job_config=None):  # noqa: ANN001
        self.sql.append((sql, job_config))
        return [{"response_id": "a" * 64}]


def test_la_consulta_del_conjunto_es_una_columna_con_el_predicado_de_la_respuesta() -> None:
    cli = _ClienteSQL()
    assert BigQueryPanelStore(cli).ids_de_respuestas() == frozenset({"a" * 64})
    (sql, cfg), = cli.sql
    plano = " ".join(sql.split())
    assert "SELECT DISTINCT response_id FROM" in plano
    assert "run_id = @run_id AND status = 'ok'" in plano
    assert cfg.maximum_bytes_billed  # el tope de toda consulta


# ── 3 · Respaldo vencido si BigQuery no responde ─────────────────────────


class _Caido:
    huella = {"run_id": "x"}

    def __init__(self):
        self.caido = False
        self.llamadas = 0

    def ranking(self, *a, **k):
        self.llamadas += 1
        if self.caido:
            raise RuntimeError("BigQuery: 403 quota exceeded")
        return [{"brand_id": "a", "vuelta": self.llamadas}]

    def respuesta_por_id(self, rid, marca=None):
        if self.caido:
            raise RuntimeError("BigQuery: 503")
        return {"response_id": rid}


def test_si_el_refresco_falla_se_sirve_la_entrada_vencida(caplog) -> None:
    t = {"ahora": 0.0}
    s = _Caido()
    c = C.PanelStoreEnCache(s, segundos=300, reloj=lambda: t["ahora"])
    assert c.ranking()[0]["vuelta"] == 1
    t["ahora"] += 301
    s.caido = True
    with caplog.at_level(logging.WARNING, logger=C.__name__):
        assert c.ranking()[0]["vuelta"] == 1
    assert any("vencida" in m for m in caplog.messages), caplog.messages


def test_el_respaldo_no_martilla_bigquery_pero_reintenta() -> None:
    t = {"ahora": 0.0}
    s = _Caido()
    c = C.PanelStoreEnCache(s, segundos=300, reloj=lambda: t["ahora"])
    c.ranking()
    t["ahora"] += 301
    s.caido = True
    c.ranking()
    antes = s.llamadas
    for _ in range(10):
        c.ranking()
    assert s.llamadas == antes, "mientras dura el reintento no se vuelve a consultar"
    t["ahora"] += C.SEGUNDOS_DE_REINTENTO + 1
    s.caido = False
    assert c.ranking()[0]["vuelta"] == s.llamadas


def test_sin_entrada_vencida_el_error_se_propaga() -> None:
    s = _Caido()
    s.caido = True
    with pytest.raises(RuntimeError):
        C.PanelStoreEnCache(s).ranking()


def test_la_bolsa_por_url_no_sirve_vencidas() -> None:
    """El respaldo es de la bolsa principal (grilla, fichas); lo que se pide
    por URL no lo necesita y no debe crecer por eso."""
    t = {"ahora": 0.0}
    s = _Caido()
    c = C.PanelStoreEnCache(s, segundos=300, reloj=lambda: t["ahora"])
    c.respuesta_por_id("a" * 64)
    t["ahora"] += 301
    s.caido = True
    with pytest.raises(RuntimeError):
        c.respuesta_por_id("a" * 64)


# ── 4 · El universo se recarga sin frenar a los lectores (auditoría #492) ─


class _Lento:
    """Un store cuya recarga se puede frenar y hacer fallar a voluntad."""

    def __init__(self):
        import threading
        self.suelta = threading.Event()
        self.adentro = threading.Event()
        self.frenar = False
        self.fallar = False
        self.ids = frozenset({"a" * 64})
        self.marcas = [{"brand_id": "a", "category_id": "c"}]
        self.cargas = {"ids": 0, "ranking": 0}

    def _quizas(self):
        if self.frenar:
            self.adentro.set()
            self.suelta.wait(5)
        if self.fallar:
            raise RuntimeError("BigQuery: 503")

    def ids_de_respuestas(self):
        self.cargas["ids"] += 1
        self._quizas()
        return self.ids

    def ranking(self, *a, **k):
        self.cargas["ranking"] += 1
        self._quizas()
        return self.marcas


def _universo(store, t):
    from segunlaia.api.panel.app import UniversoDelPanel
    return UniversoDelPanel(store, reloj=lambda: t["ahora"])


@pytest.mark.parametrize("pregunta", ["tiene_respuesta", "tiene_marca"])
def test_un_lector_no_espera_mientras_otro_hilo_recarga(pregunta) -> None:
    import threading
    import time as _t

    from segunlaia.api.panel import app as A

    s, t = _Lento(), {"ahora": 0.0}
    u = _universo(s, t)
    arg = "a" * 64 if pregunta == "tiene_respuesta" else "a"
    assert getattr(u, pregunta)(arg)                    # carga inicial
    t["ahora"] += A.SEGUNDOS_DEL_UNIVERSO + 1           # vencido
    s.frenar = True
    recarga = threading.Thread(target=getattr(u, pregunta), args=(arg,))
    recarga.start()
    try:
        assert s.adentro.wait(2), "la recarga no empezó"
        inicio = _t.monotonic()
        # Mientras el otro hilo está adentro de BigQuery: el conjunto
        # anterior, al instante, y para las tres preguntas.
        assert getattr(u, pregunta)(arg)
        if pregunta == "tiene_marca":
            assert u.tiene_categoria("c") is True
        assert _t.monotonic() - inicio < 0.5, "el lector esperó a la recarga"
    finally:
        s.suelta.set()
        recarga.join(5)


@pytest.mark.parametrize("pregunta", ["tiene_respuesta", "tiene_marca"])
def test_una_sola_recarga_a_la_vez(pregunta) -> None:
    import threading

    from segunlaia.api.panel import app as A

    s, t = _Lento(), {"ahora": 0.0}
    u = _universo(s, t)
    arg = "a" * 64 if pregunta == "tiene_respuesta" else "a"
    getattr(u, pregunta)(arg)
    clave = "ids" if pregunta == "tiene_respuesta" else "ranking"
    antes = s.cargas[clave]
    t["ahora"] += A.SEGUNDOS_DEL_UNIVERSO + 1
    s.frenar = True
    hilos = [threading.Thread(target=getattr(u, pregunta), args=(arg,)) for _ in range(8)]
    for h in hilos:
        h.start()
    try:
        assert s.adentro.wait(2)
    finally:
        s.suelta.set()
        for h in hilos:
            h.join(5)
    assert s.cargas[clave] - antes == 1


@pytest.mark.parametrize("pregunta", ["tiene_respuesta", "tiene_marca"])
def test_si_bigquery_falla_se_mantiene_el_conjunto_anterior(pregunta, caplog) -> None:
    from segunlaia.api.panel import app as A

    s, t = _Lento(), {"ahora": 0.0}
    u = _universo(s, t)
    arg = "a" * 64 if pregunta == "tiene_respuesta" else "a"
    clave = "ids" if pregunta == "tiene_respuesta" else "ranking"
    assert getattr(u, pregunta)(arg)
    t["ahora"] += A.SEGUNDOS_DEL_UNIVERSO + 1
    s.fallar = True
    with caplog.at_level(logging.WARNING):
        assert getattr(u, pregunta)(arg)              # el anterior, sin error
    assert any("anterior" in m for m in caplog.messages), caplog.messages
    cargas = s.cargas[clave]
    t["ahora"] += A.SEGUNDOS_DE_REINTENTO_DEL_UNIVERSO - 1
    getattr(u, pregunta)(arg)
    assert s.cargas[clave] == cargas, "reintentó antes de tiempo"
    t["ahora"] += 2
    s.fallar = False
    getattr(u, pregunta)(arg)
    assert s.cargas[clave] == cargas + 1


def test_sin_conjunto_anterior_el_fallo_se_propaga() -> None:
    s, t = _Lento(), {"ahora": 0.0}
    s.fallar = True
    with pytest.raises(RuntimeError):
        _universo(s, t).tiene_respuesta("a" * 64)


def test_la_vigencia_es_de_cinco_minutos_o_mas() -> None:
    from segunlaia.api.panel import app as A
    from segunlaia.api.panel import cache as C2

    assert A.SEGUNDOS_DEL_UNIVERSO >= 300
    assert "ids_de_respuestas" not in C2.METODOS_EN_CACHE + C2.METODOS_POR_URL


def test_el_indice_vence_en_un_minuto_y_los_ids_en_cinco() -> None:
    """Una marca o categoría nueva no puede verse en la grilla y dar 404 al
    abrirla por más de un minuto; los ids de respuesta cambian solo con el
    pin y valen cinco."""
    from segunlaia.api.panel import app as A

    s, t = _Lento(), {"ahora": 0.0}
    u = _universo(s, t)
    u.tiene_marca("a")
    u.tiene_respuesta("a" * 64)
    t["ahora"] += A.SEGUNDOS_DEL_INDICE + 1
    u.tiene_marca("a")
    u.tiene_respuesta("a" * 64)
    assert s.cargas == {"ranking": 2, "ids": 1}
    assert A.SEGUNDOS_DEL_INDICE <= 60 and A.SEGUNDOS_DEL_UNIVERSO >= 300


def test_una_baseexception_no_deja_la_recarga_pegada() -> None:
    """Si la carga sale por una BaseException (un KeyboardInterrupt, un
    cierre del proceso), la bandera de «recargando» igual baja: si no, nadie
    volvería a recargar nunca."""
    from segunlaia.api.panel.app import _Recargable

    t = {"ahora": 0.0}
    estado = {"vez": 0}

    def cargar():
        estado["vez"] += 1
        if estado["vez"] == 2:
            raise KeyboardInterrupt()
        return frozenset({estado["vez"]})

    r = _Recargable(cargar, nombre="x", segundos=10, reloj=lambda: t["ahora"])
    assert r.valor() == {1}
    t["ahora"] += 11
    with pytest.raises(KeyboardInterrupt):
        r.valor()
    assert r.valor() == {3}, "la recarga quedó pegada"
