"""La caché en memoria del store (`cache.PanelStoreEnCache`).

Las cifras que el panel muestra no cambian: solo cuándo se consultan. Cada
test nombra una propiedad que la portada y la ficha necesitan.
"""
from __future__ import annotations

import threading

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel import cache as C
from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.panel.datos_panel import DATOS, _verificador_falso


class Reloj:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


class Falso:
    """Un store que cuenta cuántas veces se le pregunta."""

    categorias_listadas = ("a", "b")
    extractor_version = "xc1"
    categorias_publicadas = None

    def __init__(self, run_id: str = "r1") -> None:
        self.huella = {"run_id": run_id, "matcher_version": "m1",
                       "escenario_pesos": "D", "formula_version": "f1",
                       "confianza_umbral": "sin_margen",
                       "supresiones_version": None}
        self.llamadas: list[tuple] = []
        self.falla = False
        self.espera: threading.Event | None = None

    def ranking(self, category_id=None):
        self.llamadas.append(("ranking", category_id))
        if self.espera is not None:
            self.espera.wait(5)
        if self.falla:
            raise RuntimeError("BQ caído")
        return [{"brand_id": "x", "run": self.huella["run_id"]}]

    def categorias(self):
        self.llamadas.append(("categorias",))
        return [{"category_id": "a"}]

    def validar_escenario(self):
        self.llamadas.append(("validar_escenario",))
        return {"ok": True}

    def validar_invariante_de_menciones(self):
        self.llamadas.append(("validar_invariante_de_menciones",))
        return {"veredicto": "ok"}

    def respuesta_por_id(self, rid, marca=None):
        self.llamadas.append(("respuesta_por_id", rid))
        return {"id": rid}


def _con(store, **k):
    reloj = Reloj()
    return C.PanelStoreEnCache(store, reloj=reloj, **k), reloj


def test_la_segunda_pregunta_igual_no_consulta():
    f = Falso()
    c, _ = _con(f)
    assert c.ranking() == c.ranking()
    assert c.categorias() == c.categorias()
    assert f.llamadas == [("ranking", None), ("categorias",)]


def test_los_argumentos_distinguen_las_entradas():
    f = Falso()
    c, _ = _con(f)
    c.ranking()
    c.ranking("a")
    c.ranking("b")
    assert len(f.llamadas) == 3


def test_expira_por_ttl():
    f = Falso()
    c, reloj = _con(f, segundos=300)
    c.ranking()
    reloj.t = 299.9
    c.ranking()
    assert len(f.llamadas) == 1
    reloj.t = 300.1
    c.ranking()
    assert len(f.llamadas) == 2


def test_la_clave_cambia_con_el_pin_de_la_medicion():
    a, b = Falso("r1"), Falso("r2")
    ca, _ = _con(a)
    cb = C.PanelStoreEnCache(b, reloj=Reloj())
    assert ca.ranking()[0]["run"] == "r1" and cb.ranking()[0]["run"] == "r2"
    # El MISMO envoltorio con el pin movido no sirve lo guardado del pin viejo.
    a.huella["run_id"] = "r9"
    assert ca.ranking()[0]["run"] == "r9"
    assert len(a.llamadas) == 2


@pytest.mark.parametrize("campo,valor", [
    ("matcher_version", "m2"), ("escenario_pesos", "E"),
    ("formula_version", "f2"), ("confianza_umbral", "90"),
    ("supresiones_version", "s1")])
def test_cada_parte_del_pin_cambia_la_clave(campo, valor):
    f = Falso()
    c, _ = _con(f)
    c.ranking()
    f.huella[campo] = valor
    c.ranking()
    assert len(f.llamadas) == 2, campo


def test_el_extractor_y_la_lista_tambien_cambian_la_clave():
    f = Falso()
    c, _ = _con(f)
    c.ranking()
    f.extractor_version = "xc2"
    c.ranking()
    f.categorias_publicadas = ("y",)
    c.ranking()
    assert len(f.llamadas) == 3


def test_un_error_no_se_guarda():
    f = Falso()
    c, _ = _con(f)
    f.falla = True
    with pytest.raises(RuntimeError):
        c.ranking()
    f.falla = False
    assert c.ranking()
    assert len(f.llamadas) == 2 and c.tamano == 1


def test_una_sola_consulta_en_vuelo_con_muchos_hilos():
    f = Falso()
    f.espera = threading.Event()
    c, _ = _con(f)
    resultados, errores = [], []

    def pedir():
        try:
            resultados.append(c.ranking())
        except Exception as e:  # noqa: BLE001
            errores.append(e)

    hilos = [threading.Thread(target=pedir) for _ in range(20)]
    for h in hilos:
        h.start()
    # Todos llegaron a la caché y uno solo a la consulta.
    for _ in range(200):
        if len(f.llamadas) == 1:
            break
        threading.Event().wait(0.01)
    f.espera.set()
    for h in hilos:
        h.join(5)
    assert not errores and len(resultados) == 20
    assert len(f.llamadas) == 1


def test_si_la_consulta_en_vuelo_falla_todos_los_que_esperaban_lo_saben_y_nada_se_guarda():
    f = Falso()
    f.espera = threading.Event()
    f.falla = True
    c, _ = _con(f)
    errores = []

    def pedir():
        try:
            c.ranking()
        except RuntimeError as e:
            errores.append(e)

    hilos = [threading.Thread(target=pedir) for _ in range(5)]
    for h in hilos:
        h.start()
    threading.Event().wait(0.2)
    f.espera.set()
    for h in hilos:
        h.join(5)
    assert len(errores) == 5 and c.tamano == 0


def test_el_tope_de_entradas_saca_la_menos_usada():
    f = Falso()
    c, _ = _con(f, entradas_maximas=2)
    c.ranking("a")
    c.ranking("b")
    c.ranking("a")          # «a» queda como la más reciente
    c.ranking("c")          # sale «b»
    assert c.tamano == 2
    n = len(f.llamadas)
    c.ranking("a")
    assert len(f.llamadas) == n
    c.ranking("b")
    assert len(f.llamadas) == n + 1


def test_se_entrega_una_copia_no_lo_guardado():
    f = Falso()
    c, _ = _con(f)
    c.ranking()[0]["brand_id"] = "alterado"
    assert c.ranking()[0]["brand_id"] == "x"


def test_con_cero_segundos_no_hay_cache():
    f = Falso()
    c, _ = _con(f, segundos=0)
    c.ranking()
    c.ranking()
    assert len(f.llamadas) == 2 and c.tamano == 0


def test_la_validacion_de_la_cabecera_tambien_se_guarda():
    f = Falso()
    c, _ = _con(f)
    for _ in range(3):
        c.validar_escenario()
        c.validar_invariante_de_menciones()
    assert f.llamadas == [("validar_escenario",),
                          ("validar_invariante_de_menciones",)]


def test_lo_que_no_se_guarda_y_los_atributos_pasan_al_store():
    # Modificado (seguridad, 2026-11-24, modo público): el detalle de una
    # respuesta ahora SÍ se guarda (con tráfico abierto se repite).
    f = Falso()
    c, _ = _con(f)
    c.respuesta_por_id("r1")
    c.respuesta_por_id("r1")
    assert len(f.llamadas) == 1
    assert c.categorias_listadas == ("a", "b") and c.huella is f.huella


@pytest.mark.parametrize("crudo,esperado", [
    (None, C.SEGUNDOS_DE_CACHE), ("", C.SEGUNDOS_DE_CACHE),
    ("60", 60.0), ("0", 0.0), ("-5", C.SEGUNDOS_DE_CACHE),
    ("mucho", C.SEGUNDOS_DE_CACHE)])
def test_los_segundos_salen_del_entorno(crudo, esperado):
    env = {} if crudo is None else {"PANEL_CACHE_SEGUNDOS": crudo}
    assert C.segundos_del_entorno(env) == esperado


def test_por_defecto_son_300_segundos():
    assert C.SEGUNDOS_DE_CACHE == 300


def test_el_panel_responde_lo_mismo_con_y_sin_cache_y_consulta_menos():
    class Contado(PanelStoreEstatico):
        n = 0

        def ranking(self, *a, **k):
            Contado.n += 1
            return super().ranking(*a, **k)

    def cliente(store):
        app = create_panel_app(
            store, logos=CatalogoLogos(), token_verifier=_verificador_falso,
            servir_front=False)
        return TestClient(app)

    h = {"Authorization": "Bearer token-de-prueba"}
    sin = cliente(Contado(DATOS))
    respuestas = {r: sin.get(r, headers=h) for r in ("/api/grilla", "/api/categorias")}
    assert all(x.status_code == 200 for x in respuestas.values())
    esperado = {r: x.json() for r, x in respuestas.items()}
    Contado.n = 0
    con = cliente(C.PanelStoreEnCache(Contado(DATOS)))
    for _ in range(3):
        for r, cuerpo in esperado.items():
            got = con.get(r, headers=h)
            assert got.status_code == 200 and got.json() == cuerpo
    antes = Contado.n
    assert antes >= 1
    con.get("/api/grilla", headers=h)
    assert Contado.n == antes
