"""Los candidatos a publicar, editables por Administración desde la grilla del
panel interno, y la solicitud de pasarlos a producción (`candidatos.py`).

* **Quién:** solo una cuenta del dominio, verificada, con el rol `admin`. Las
  demás reciben 403 aunque llamen a la ruta a mano, y no se escribe nada.
* **Qué:** un rubro publicado no puede ser candidato; un rubro que no existe
  es 404. El cambio queda en Firestore con quién y cuándo, y en el historial.
* **Persistencia:** otra instancia sobre el mismo Firestore lee lo guardado.
  Sin documento, la lista es la constante del código (la siembra). Si
  Firestore no responde, la lectura sirve la copia o la constante y la
  escritura falla y lo dice.
* **Solicitud:** registra los candidatos vigentes, quién, cuándo y
  `seco_pedido` (el promotor calcula qué se copiaría); sin candidatos, se rechaza.

Ningún test toca Firestore real: el doble de abajo guarda en un dict.
"""
from __future__ import annotations

import copy
import itertools

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel import candidatos as cand
from segunlaia.api.panel import store as st
from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.panel import datos_ficha as F

AHORA = "2026-12-03T12:00:00+00:00"
ADMIN = "jefa@ejemplo.org"
EQUIPO = "colega@ejemplo.org"
FUERA = "socio@otra.cl"
CUENTAS = {
    "admin": {"email": ADMIN, "email_verified": True},
    "equipo": {"email": EQUIPO, "email_verified": True},
    "admin-sin-verificar": {"email": ADMIN, "email_verified": False},
    "fuera-con-admin": {"email": FUERA, "email_verified": True},
}
ROLES = {ADMIN: frozenset({"admin"}), FUERA: frozenset({"admin", "panel"})}


def _h(quien: str) -> dict:
    return {"Authorization": f"Bearer {quien}"}


# ── El doble de Firestore ────────────────────────────────────────────────

class _Snap:
    def __init__(self, datos):
        self._d = datos

    @property
    def exists(self):
        return self._d is not None

    def to_dict(self):
        return copy.deepcopy(self._d)


class _Doc:
    def __init__(self, fs, col, doc_id):
        self._fs, self._col, self.id = fs, col, doc_id

    def get(self, transaction=None):
        if self._fs.caido:
            raise ConnectionError("sin red")
        return _Snap(self._fs.datos.get(self._col, {}).get(self.id))

    def set(self, datos):
        self._fs.datos.setdefault(self._col, {})[self.id] = copy.deepcopy(datos)


class _Col:
    def __init__(self, fs, nombre):
        self._fs, self._n = fs, nombre

    def document(self, doc_id=None):
        return _Doc(self._fs, self._n, doc_id or f"auto{next(self._fs.ids):03d}")

    def where(self, campo, op, valor):
        assert op == "in"
        return _Consulta(self._fs, self._n, campo, valor)


class _Consulta:
    def __init__(self, fs, col, campo, valores):
        self._fs, self._col, self._campo, self._valores = fs, col, campo, valores

    def stream(self):
        if self._fs.caido:
            raise ConnectionError("sin red")
        for doc_id, d in sorted(self._fs.datos.get(self._col, {}).items()):
            if d.get(self._campo) in self._valores:
                s = _Snap(d)
                s.id = doc_id
                yield s


class FirestoreFalso:
    def __init__(self, datos=None):
        self.datos = datos or {}
        self.caido = False
        self.ids = itertools.count(1)

    def collection(self, nombre):
        return _Col(self, nombre)


class _Tx:
    def __init__(self):
        self.pendientes = []

    def set(self, ref, datos):
        self.pendientes.append((ref, copy.deepcopy(datos)))


def transaccion_falsa(cliente, fn):
    """Todas las escrituras al final, o ninguna si `fn` lanza."""
    if cliente.caido:
        raise ConnectionError("sin red")
    tx = _Tx()
    resultado = fn(tx)
    for ref, datos in tx.pendientes:
        ref.set(datos)
    return resultado


class Resolutor:
    def roles_de(self, correo):
        return ROLES.get(correo, frozenset())


def _candidatos(fs, **kw):
    return cand.Candidatos(fs, semilla=lambda: st.CATEGORIAS_CANDIDATAS,
                           publicados=lambda: st.CATEGORIAS_LISTADAS,
                           transaccion=transaccion_falsa, ahora=lambda: AHORA, **kw)


def _app(candidatos, *, interno=True):
    return create_panel_app(
        PanelStoreEstatico(F.datos()), logos=CatalogoLogos(),
        token_verifier=lambda t: CUENTAS[t], resolutor=Resolutor(),
        jerarquia=F.jerarquia(), oficiales=F.Oficiales(),
        store_confiabilidad=PanelStoreEstatico(F.datos_de_confiabilidad()),
        store_recomendacion=PanelStoreEstatico(F.datos_de_recomendacion()),
        portada_publica=False, modo_interno=interno, candidatos=candidatos)


#: Una siembra no vacía y fuera de lo publicado: con la constante real vacía
#: (desde que se publicó ecommerce) «la lista es la constante» no distingue
#: entre la siembra y una lista vacía.
SIEMBRA = ("automotriz", "banca")


@pytest.fixture(autouse=True)
def siembra(monkeypatch):
    monkeypatch.setattr(st, "CATEGORIAS_CANDIDATAS", SIEMBRA)


def test_la_siembra_de_los_tests_no_esta_vacia_tras_quitar_lo_publicado() -> None:
    assert set(st.CATEGORIAS_CANDIDATAS) - set(st.CATEGORIAS_LISTADAS) == {"automotriz"}


def con_latido(datos=None) -> dict:
    """Un latido del promotor de recién (sin él no se crean solicitudes)."""
    import datetime as dt
    ahora = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    return {**(datos or {}),
            cand.COLECCION_PUBLICACION: {cand.DOC_LATIDO: {"en": ahora, "ejecucion": "prueba"}}}


def escrito(datos: dict) -> dict:
    """Lo que la pantalla escribió: todo menos el latido sembrado."""
    return {k: v for k, v in datos.items() if k != cand.COLECCION_PUBLICACION}


@pytest.fixture
def fs():
    return FirestoreFalso(con_latido())


@pytest.fixture
def cli(fs):
    return TestClient(_app(_candidatos(fs)))


def _marcas(cli) -> dict:
    r = cli.get("/api/categorias/orden", headers=_h("equipo"))
    assert r.status_code == 200, r.text
    return {c["category_id"]: c.get("publicacion") for c in r.json()["categorias"]}


def _marcar(cli, cid, candidato=True, quien="admin"):
    return cli.post(f"/api/rubros/candidatos/{cid}", json={"candidato": candidato},
                    headers=_h(quien))


# ── Administración marca y quita ─────────────────────────────────────────

def test_admin_marca_un_candidato_y_la_grilla_lo_muestra(cli, fs) -> None:
    assert _marcas(cli)["universidades"] is None
    r = _marcar(cli, "universidades")
    assert r.status_code == 200, r.text
    assert r.json()["publicacion"] == "candidato"
    assert "universidades" in r.json()["candidatos"]
    assert _marcas(cli)["universidades"] == "candidato"
    doc = fs.datos[cand.COLECCION][cand.DOC_VIGENTES]
    assert "universidades" in doc["ids"]
    assert (doc["actualizado_por"], doc["actualizado_en"]) == (ADMIN, AHORA)
    # La siembra no se pierde: el documento parte de la constante.
    assert set(st.CATEGORIAS_CANDIDATAS) - set(st.CATEGORIAS_LISTADAS) <= set(doc["ids"])
    assert "banca" not in doc["ids"], "un publicado de la siembra no se guarda como candidato"
    historial = list(fs.datos[cand.COLECCION_HISTORIAL].values())
    assert historial == [{"category_id": "universidades", "candidato": True,
                          "por": ADMIN, "en": AHORA}]


def test_admin_quita_un_candidato(cli, fs) -> None:
    assert _marcar(cli, "universidades").status_code == 200
    r = _marcar(cli, "universidades", candidato=False)
    assert r.status_code == 200, r.text
    assert r.json()["publicacion"] is None
    assert _marcas(cli)["universidades"] is None
    assert "universidades" not in fs.datos[cand.COLECCION][cand.DOC_VIGENTES]["ids"]
    assert [h["candidato"] for h in fs.datos[cand.COLECCION_HISTORIAL].values()] == [True, False]


def test_un_cambio_que_no_cambia_nada_no_va_al_historial(cli, fs) -> None:
    assert _marcar(cli, "universidades", candidato=False).status_code == 200
    assert cand.COLECCION_HISTORIAL not in fs.datos


def test_admin_ve_que_puede_editar_y_el_equipo_no(cli) -> None:
    a = cli.get("/api/rubros/publicacion", headers=_h("admin")).json()
    e = cli.get("/api/rubros/publicacion", headers=_h("equipo")).json()
    assert (a["puede_editar"], e["puede_editar"]) == (True, False)
    assert a["candidatos"] == e["candidatos"] == sorted(
        set(st.CATEGORIAS_CANDIDATAS) - set(st.CATEGORIAS_LISTADAS))


# ── Quien no es de Administración: 403 y nada escrito ────────────────────

@pytest.mark.parametrize("quien", ["equipo", "admin-sin-verificar", "fuera-con-admin"])
def test_quien_no_es_admin_recibe_403_y_no_se_escribe(fs, quien) -> None:
    cli = TestClient(_app(_candidatos(fs)))
    r = _marcar(cli, "universidades", quien=quien)
    s = cli.post("/api/rubros/solicitudes-de-publicacion", headers=_h(quien))
    # La cuenta sin verificar o de fuera ni siquiera entra al panel interno.
    esperado = 403
    assert (r.status_code, s.status_code) == (esperado, esperado), (r.text, s.text)
    assert escrito(fs.datos) == {}


def test_sin_resolutor_nadie_es_admin(fs) -> None:
    assert cand.es_admin(None, CUENTAS["admin"], lambda _c: True) is False


# ── Lo que no se puede ───────────────────────────────────────────────────

def test_un_rubro_publicado_no_puede_ser_candidato(cli, fs) -> None:
    assert "banca" in st.CATEGORIAS_LISTADAS
    r = _marcar(cli, "banca")
    assert r.status_code == 422
    assert r.json()["error"]["message"] == cand.MSG_PUBLICADO
    assert _marcas(cli)["banca"] == "publicado"
    assert escrito(fs.datos) == {}


def test_el_almacen_tampoco_deja_marcar_un_publicado(fs) -> None:
    with pytest.raises(cand.RubroPublicado):
        _candidatos(fs).cambiar("banca", True, ADMIN)
    assert escrito(fs.datos) == {}


def test_un_publicado_guardado_como_candidato_no_sale_como_candidato(fs) -> None:
    fs.datos = {cand.COLECCION: {cand.DOC_VIGENTES: {"ids": ["banca", "universidades"]}}}
    assert _candidatos(fs).vigentes() == ("universidades",)


def test_un_rubro_que_no_existe_es_404(cli, fs) -> None:
    assert _marcar(cli, "no-existe").status_code == 404
    assert escrito(fs.datos) == {}


@pytest.mark.parametrize("cuerpo", [None, {}, {"candidato": "si"}, {"candidato": 1}, []])
def test_un_cuerpo_mal_formado_es_422(cli, fs, cuerpo) -> None:
    r = cli.post("/api/rubros/candidatos/universidades", json=cuerpo, headers=_h("admin"))
    assert r.status_code == 422
    assert escrito(fs.datos) == {}


def test_fuera_del_panel_interno_las_rutas_no_existen(fs) -> None:
    cli = TestClient(_app(_candidatos(fs), interno=False))
    assert cli.get("/api/rubros/publicacion", headers=_h("admin")).status_code == 404
    assert _marcar(cli, "universidades").status_code in (404, 405)
    assert escrito(fs.datos) == {}


# ── Persistencia, siembra y respaldo ─────────────────────────────────────

def test_otra_instancia_lee_lo_guardado(cli, fs) -> None:
    assert _marcar(cli, "universidades").status_code == 200
    otra = _candidatos(fs)
    assert "universidades" in otra.vigentes()
    assert _marcas(TestClient(_app(otra)))["universidades"] == "candidato"


def test_sin_documento_la_lista_es_la_constante(fs) -> None:
    assert _candidatos(fs).vigentes() == tuple(sorted(
        set(st.CATEGORIAS_CANDIDATAS) - set(st.CATEGORIAS_LISTADAS)))


def test_la_siembra_se_lee_en_cada_uso(fs, monkeypatch) -> None:
    c = _candidatos(fs, segundos=0)
    monkeypatch.setattr(st, "CATEGORIAS_CANDIDATAS", ("universidades",))
    assert c.vigentes() == ("universidades",)


def test_si_firestore_no_responde_se_usa_la_constante(fs, monkeypatch) -> None:
    # Con la siembra vacía (desde que ecommerce se publicó) este test no
    # distinguiría «la constante» de «nada»: se fija una no vacía.
    monkeypatch.setattr(st, "CATEGORIAS_CANDIDATAS", ("universidades",))
    fs.caido = True
    cli = TestClient(_app(_candidatos(fs)))
    assert cli.get("/api/rubros/publicacion", headers=_h("admin")).json()["candidatos"] == sorted(
        set(st.CATEGORIAS_CANDIDATAS) - set(st.CATEGORIAS_LISTADAS))


def test_si_firestore_deja_de_responder_se_usa_la_copia(fs) -> None:
    reloj = [0.0]
    c = _candidatos(fs, reloj=lambda: reloj[0], segundos=30)
    c.cambiar("universidades", True, ADMIN)
    fs.caido = True
    reloj[0] = 100.0
    assert "universidades" in c.vigentes()


def test_la_copia_vence(fs) -> None:
    reloj = [0.0]
    c = _candidatos(fs, reloj=lambda: reloj[0], segundos=30)
    assert "universidades" not in c.vigentes()
    _candidatos(fs).cambiar("universidades", True, ADMIN)    # otra instancia
    reloj[0] = 29.0
    assert "universidades" not in c.vigentes()
    reloj[0] = 31.0
    assert "universidades" in c.vigentes()


def test_si_firestore_no_responde_al_escribir_se_dice_y_no_cambia_nada(fs) -> None:
    cli = TestClient(_app(_candidatos(fs)))
    fs.caido = True
    r = _marcar(cli, "universidades")
    assert r.status_code == 500
    assert r.json()["error"]["message"] == cand.MSG_NO_SE_GUARDO
    fs.caido = False
    assert _marcas(cli)["universidades"] is None


def test_sin_almacen_se_lee_la_constante_y_no_se_puede_escribir() -> None:
    cli = TestClient(_app(None))
    d = cli.get("/api/rubros/publicacion", headers=_h("admin")).json()
    assert d["candidatos"] == sorted(set(st.CATEGORIAS_CANDIDATAS) - set(st.CATEGORIAS_LISTADAS))
    assert _marcar(cli, "universidades").status_code == 500
    assert cli.post("/api/rubros/solicitudes-de-publicacion",
                    headers=_h("admin")).status_code == 500


# ── La solicitud de publicación ──────────────────────────────────────────

def test_admin_registra_una_solicitud_con_los_candidatos(cli, fs) -> None:
    assert _marcar(cli, "universidades").status_code == 200
    r = cli.post("/api/rubros/solicitudes-de-publicacion", headers=_h("admin"))
    assert r.status_code == 200, r.text
    assert r.json()["mensaje"] == cand.MSG_SOLICITUD_REGISTRADA
    sol = r.json()["solicitud"]
    esperados = sorted({*st.CATEGORIAS_CANDIDATAS, "universidades"} - set(st.CATEGORIAS_LISTADAS))
    assert sol["rubros"] == esperados
    assert (sol["solicitado_por"], sol["solicitado_en"], sol["estado"]) == (ADMIN, AHORA, "seco_pedido")
    guardada = fs.datos[cand.COLECCION_SOLICITUDES][sol["id"]]
    assert guardada["rubros"] == esperados and guardada["estado"] == "seco_pedido" and guardada["accion"] == "publicar"
    assert guardada["solicitado_por"] == ADMIN
    assert guardada["publicados_al_solicitar"] == sorted(st.CATEGORIAS_LISTADAS)
    ultima = cli.get("/api/rubros/publicacion", headers=_h("equipo")).json()["ultima_solicitud"]
    assert ultima["id"] == sol["id"]
    # Pedir el paso a producción no cambia los candidatos.
    assert _marcas(cli)["universidades"] == "candidato"


def test_sin_candidatos_no_hay_solicitud(fs, monkeypatch) -> None:
    monkeypatch.setattr(st, "CATEGORIAS_CANDIDATAS", ())
    cli = TestClient(_app(_candidatos(fs)))
    r = cli.post("/api/rubros/solicitudes-de-publicacion", headers=_h("admin"))
    assert r.status_code == 422
    assert r.json()["error"]["message"] == cand.MSG_SIN_CANDIDATOS
    assert cand.COLECCION_SOLICITUDES not in fs.datos


def test_del_entorno_sin_cliente_no_hay_almacen_y_con_cliente_siembra_del_codigo(monkeypatch) -> None:
    assert cand.del_entorno(None) is None
    monkeypatch.setattr(st, "CATEGORIAS_CANDIDATAS", ("universidades", "banca"))
    assert cand.del_entorno(FirestoreFalso()).vigentes() == ("universidades",)


def test_es_admin_exige_cuenta_del_dominio_verificada_aunque_tenga_el_rol() -> None:
    # Segunda capa: en el panel interno `require_user` ya deja fuera a estas
    # cuentas; `es_admin` no depende de eso.
    from segunlaia.api.panel.app import es_de_la_organizacion

    assert cand.es_admin(Resolutor(), CUENTAS["admin"], es_de_la_organizacion) is True
    assert cand.es_admin(Resolutor(), CUENTAS["fuera-con-admin"], es_de_la_organizacion) is False
    assert cand.es_admin(Resolutor(), CUENTAS["admin-sin-verificar"], es_de_la_organizacion) is False
    assert cand.es_admin(Resolutor(), CUENTAS["equipo"], es_de_la_organizacion) is False


def test_sin_almacen_un_publicado_tambien_se_rechaza_por_publicado() -> None:
    # La ruta lo rechaza antes de llegar al almacén: el mensaje es el de
    # publicado, no el de «no se pudo guardar».
    r = _marcar(TestClient(_app(None)), "banca")
    assert r.status_code == 422
    assert r.json()["error"]["message"] == cand.MSG_PUBLICADO
