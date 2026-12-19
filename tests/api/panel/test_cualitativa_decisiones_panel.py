"""El panel aplica las decisiones del administrador sobre la zona cualitativa
(C23, C22 §4): lo oculto no viaja a nadie, la atribución marcada reemplaza a
la calculada, solo una cuenta de la organización recibe el aviso de ítems ocultos, y
si no se pueden leer las decisiones la zona no se sirve (falla cerrado).

Sin Firestore: un lector en memoria detrás de `DecisionesEnCache`."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel import cualitativa as Q
from segunlaia.api.panel import decisiones_cualitativa as D
from segunlaia.api.panel.app import TEXTO_CUALITATIVA_NO_DISPONIBLE, create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from segunlaia.cualitativa import consolidar as C
from tests.api.panel import datos_grupos as G
from tests.api.panel import test_cualitativa_ruta as R
from tests.api.panel.altas_falsas import resolutor_del_equipo_y_altas
from tests.api.panel.datos_panel import _verificador_falso

SOLIDEZ = "atributo|solidez||+"
CMF = "episodio|CMF|2025|"
QUEJA = "queja|atencion||"
INVITADO = "cliente@ejemplo.com"


def _items(decisiones: dict) -> dict:
    return {C.llave_de_fila(f): {"fila_id": f, **d} for f, d in decisiones.items()}


class Lector:
    def __init__(self, por_doc=None, falla=False):
        self.por_doc = por_doc or {}
        self.falla = falla
        self.pedidos = []

    def __call__(self, doc_id):
        self.pedidos.append(doc_id)
        if self.falla:
            raise RuntimeError("Firestore no contesta")
        return self.por_doc.get(doc_id)


DOC = C.id_de_documento(R.RUN, R.V, "a")


def _cliente(decisiones=None, verificador=_verificador_falso, lector=None):
    lector = lector if lector is not None else Lector({DOC: _items(decisiones or {})})
    app = create_panel_app(
        PanelStoreEstatico(R._datos()), logos=CatalogoLogos(), token_verifier=verificador,
        jerarquia=G.jerarquia(), resolutor=resolutor_del_equipo_y_altas((INVITADO,)),
        decisiones_cualitativa=D.DecisionesEnCache(lector))
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    return c, lector


def _ids(j):
    out = set()
    for k in ("atributos_y_defectos",):
        out |= {x["fila_id"] for x in j["publica"][k]}
    for k in ("episodios", "quejas"):
        out |= {x["fila_id"] for x in (j.get("privada") or {}).get(k, [])}
    return out


# ── la ruta ──────────────────────────────────────────────────────────────

def test_sin_decisiones_todo_viaja_y_no_hay_aviso():
    c, lector = _cliente()
    j = c.get("/api/marca/a/cualitativa").json()
    assert {SOLIDEZ, CMF, QUEJA} <= _ids(j)
    assert j["ocultos"] == {}
    assert lector.pedidos == [DOC]


def test_lo_oculto_no_viaja_y_artool_recibe_el_aviso_por_seccion():
    c, _ = _cliente({SOLIDEZ: {"oculto": True}, QUEJA: {"oculto": True}})
    j = c.get("/api/marca/a/cualitativa").json()
    assert SOLIDEZ not in _ids(j) and QUEJA not in _ids(j)
    assert "solidez" not in str(j["publica"]["atributos_y_defectos"])
    assert j["ocultos"] == {
        "atributos_y_defectos": {"n": 1, "texto": "1 ítem de esta sección está oculto."},
        "quejas": {"n": 1, "texto": "1 ítem de esta sección está oculto."}}


def test_un_invitado_no_recibe_lo_oculto_ni_el_aviso():
    c, _ = _cliente({SOLIDEZ: {"oculto": True}}, verificador=R._verificador_invitado)
    j = c.get("/api/marca/a/cualitativa").json()
    assert "ocultos" not in j and "privada" not in j
    assert SOLIDEZ not in _ids(j)
    assert "oculto" not in str(j)


def test_la_atribucion_marcada_llega_al_episodio():
    c, _ = _cliente({CMF: {"atribucion_marcada": "no_corresponde"}})
    (ep,) = c.get("/api/marca/a/cualitativa").json()["privada"]["episodios"]
    assert (ep["atribucion"], ep["atribucion_marcada"]) == ("no_corresponde", True)


def test_las_decisiones_se_piden_con_el_pin_de_las_filas():
    c, lector = _cliente()
    c.get("/api/marca/a/cualitativa")
    assert lector.pedidos == [C.id_de_documento(R.RUN, R.V, "a")]


def test_sin_extraccion_no_se_piden_decisiones():
    lector = Lector()
    app = create_panel_app(
        PanelStoreEstatico(R._datos(respuestas=[], items=[])), logos=CatalogoLogos(),
        token_verifier=_verificador_falso, jerarquia=G.jerarquia(),
        resolutor=resolutor_del_equipo_y_altas(()), decisiones_cualitativa=D.DecisionesEnCache(lector))
    c = TestClient(app)
    r = c.get("/api/marca/a/cualitativa", headers={"Authorization": "Bearer token-de-prueba"})
    assert r.status_code == 200 and r.json() is None
    assert lector.pedidos == []


def test_si_no_se_pueden_leer_las_decisiones_la_zona_no_se_sirve():
    c, _ = _cliente(lector=Lector(falla=True))
    r = c.get("/api/marca/a/cualitativa")
    assert r.status_code == 500
    assert r.json()["error"]["message"] == TEXTO_CUALITATIVA_NO_DISPONIBLE
    assert "solidez" not in r.text and "Firestore" not in r.text


def test_un_panel_desplegado_sin_firestore_no_sirve_la_zona():
    from segunlaia.api.panel import __main__ as M
    dec = M.decisiones_del_entorno(None, local=False)
    with pytest.raises(D.LecturaDeDecisionesFallida):
        dec.de(R.RUN, R.V, "a")
    assert M.decisiones_del_entorno(None, local=True) is None
    assert isinstance(M.decisiones_del_entorno(object(), local=False), D.DecisionesEnCache)


def test_el_arranque_lee_las_decisiones_del_firestore_del_proyecto(monkeypatch):
    from google.cloud import bigquery, firestore

    from segunlaia.api.panel import __main__ as M

    class Snap:
        exists = True

        def to_dict(self):
            return {"items": _items({SOLIDEZ: {"oculto": True}})}

    class Fs:
        def __init__(self):
            self.pedidos = []

        def collection(self, nombre):
            fs = self

            class Col:
                def document(self, doc_id):
                    fs.pedidos.append((nombre, doc_id))
                    return type("Ref", (), {"get": lambda _s: Snap()})()

                def stream(self):
                    return []
            return Col()

    fs = Fs()
    monkeypatch.setattr(bigquery, "Client", lambda project=None: object())
    monkeypatch.setattr(firestore, "Client", lambda project=None: fs)
    capturado = {}
    monkeypatch.setattr(M, "create_panel_app", lambda store, **kw: capturado.update(kw))
    M.construir(token_verifier=_verificador_falso)
    dec = capturado["decisiones_cualitativa"]
    assert dec.de("run", "ver", "a") == {SOLIDEZ: {"oculto": True, "atribucion_marcada": None}}
    assert fs.pedidos == [(C.COLECCION_DECISIONES, "run~ver~a")]


# ── la caché ─────────────────────────────────────────────────────────────

class Reloj:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_la_cache_dura_lo_declarado_por_documento():
    reloj, lector = Reloj(), Lector({"r~v~a": _items({SOLIDEZ: {"oculto": True}})})
    dec = D.DecisionesEnCache(lector, segundos=60, reloj=reloj)
    dec.de("r", "v", "a")
    reloj.t = 59
    dec.de("r", "v", "a")
    assert lector.pedidos == ["r~v~a"]
    dec.de("r", "v", "b")
    assert lector.pedidos == ["r~v~a", "r~v~b"]
    reloj.t = 60
    dec.de("r", "v", "a")
    assert lector.pedidos == ["r~v~a", "r~v~b", "r~v~a"]
    assert D.SEGUNDOS_DE_CACHE == 60


def test_si_falla_con_copia_se_sirve_la_copia_y_sin_copia_se_falla():
    reloj, lector = Reloj(), Lector({"r~v~a": _items({SOLIDEZ: {"oculto": True}})})
    dec = D.DecisionesEnCache(lector, segundos=60, reloj=reloj)
    assert dec.de("r", "v", "a")[SOLIDEZ]["oculto"] is True
    lector.falla = True
    reloj.t = 120
    assert dec.de("r", "v", "a")[SOLIDEZ]["oculto"] is True
    with pytest.raises(D.LecturaDeDecisionesFallida):
        dec.de("r", "v", "otra")


def test_un_documento_que_no_existe_es_sin_decisiones():
    dec = D.DecisionesEnCache(Lector({}))
    assert dec.de("r", "v", "a") == {}


def test_leer_de_firestore_pide_el_documento_por_id():
    pedidos = []

    class Snap:
        def __init__(self, existe):
            self.exists = existe

        def to_dict(self):
            return {"items": {"k": {"fila_id": SOLIDEZ, "oculto": True}}}

    class Cliente:
        def collection(self, nombre):
            class Col:
                def document(self, doc_id):
                    pedidos.append((nombre, doc_id))
                    return type("R", (), {"get": lambda _s: Snap(doc_id == "si")})()
            return Col()

    leer = D.leer_de_firestore(Cliente())
    assert leer("si") == {"k": {"fila_id": SOLIDEZ, "oculto": True}}
    assert leer("no") is None
    assert pedidos == [(C.COLECCION_DECISIONES, "si"), (C.COLECCION_DECISIONES, "no")]


# ── la función de pantalla ───────────────────────────────────────────────

def test_lo_oculto_sale_antes_del_umbral_y_su_lugar_lo_toma_el_siguiente():
    """Cuatro defectos, ninguno sobre el umbral: la columna muestra tres. Si
    se oculta uno de los tres, entra el cuarto."""
    resps = [R._r(f"r{k}", "chatgpt", "2.2") for k in range(10)]
    temas = ["precio", "atencion", "calidad", "digital"]
    items = [R._i(f"r{k}", "chatgpt", "2.2", "atributo", tema=t, signo="-")
             for k, t in enumerate(temas)]
    items.append(R._i("r9", "chatgpt", "2.2", "atributo", tema="precio", signo="-", orden=1))
    sin = Q.ficha_para_pantalla(resps, items, (), True)
    vistos = [a["tema"] for a in sin["publica"]["atributos_y_defectos"]]
    assert len(vistos) == 3 and "precio" in vistos
    falta = (set(temas) - set(vistos)).pop()
    con = Q.ficha_para_pantalla(resps, items, (), True, {"atributo|precio||-": {"oculto": True}})
    vistos2 = [a["tema"] for a in con["publica"]["atributos_y_defectos"]]
    assert "precio" not in vistos2 and falta in vistos2 and len(vistos2) == 3


def test_el_texto_del_aviso_dice_cuantos():
    assert Q.texto_de_ocultos(1) == "1 ítem de esta sección está oculto."
    assert Q.texto_de_ocultos(3) == "3 ítems de esta sección están ocultos."


def test_el_aviso_de_la_descripcion_usa_su_seccion():
    resps = [R._r("d1", "chatgpt", "2.1")]
    items = [R._i("d1", "chatgpt", "2.1", "descripcion", campo="que_es", clave="Banco")]
    j = Q.ficha_para_pantalla(resps, items, (), True,
                              {"descripcion|base|que_es|banco": {"oculto": True}})
    assert j["publica"]["como_te_describen"]["base"]["que_es"] == []
    assert j["ocultos"] == {"como_te_describen": {
        "n": 1, "texto": "1 ítem de esta sección está oculto."}}
