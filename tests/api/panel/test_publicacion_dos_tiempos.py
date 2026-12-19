"""«Pasar a producción» en dos tiempos (fase 2), lado del panel interno.

* **Solicitar** crea la solicitud en `seco_pedido` con `accion = publicar`;
  con otra viva, se rechaza (un solo trámite a la vez).
* **Seguir** (`GET /api/rubros/solicitudes/{id}`): solo Administración; la
  vista no lleva detalles técnicos (tablas, huellas de filas).
* **Confirmar** exige `seco_listo`, un plan listo y la huella de ese plan.
* **Descartar** sirve en `seco_pedido` y `seco_listo`.
* **Despublicar** solo un rubro publicado: nace `confirmada` (quién y cuándo),
  sin seco de datos; el promotor solo lo saca de la lista.
* **Confirmar** también exige que los candidatos sigan siendo los de la
  solicitud (si alguien marcó o quitó uno, hay que preparar de nuevo).
* **«Publicado»** sale de la copia que deja el promotor
  (`publicados_en_produccion`); sin ella, la constante.

Sin red: el doble de Firestore del test de la fase 1.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel import candidatos as cand
from segunlaia.api.panel import store as st
from tests.api.panel.test_candidatos_admin import (AHORA, ADMIN, FirestoreFalso, _app, _h,
                                                   _marcas, con_latido, transaccion_falsa)

SOL = cand.COLECCION_SOLICITUDES


def _candidatos(fs, publicados=None):
    lista = cand.ListaDeProduccion(fs, semilla=lambda: st.CATEGORIAS_LISTADAS)
    return cand.Candidatos(fs, semilla=lambda: ("universidades",),
                           publicados=publicados or lista.ids,
                           transaccion=transaccion_falsa, ahora=lambda: AHORA)


@pytest.fixture
def fs():
    return FirestoreFalso(con_latido())


@pytest.fixture
def cli(fs):
    return TestClient(_app(_candidatos(fs)))


def _solicitar(cli, quien="admin"):
    return cli.post("/api/rubros/solicitudes-de-publicacion", headers=_h(quien))


def _unica(fs):
    (sid, d), = fs.datos[SOL].items()
    return sid, d


def _seco_listo(fs, sid, listo=True, huella="h1"):
    fs.datos[SOL][sid].update(estado="seco_listo", plan={
        "listo": listo, "huella": huella, "resumen": {"respuestas": 3},
        "cortes": [] if listo else [{"codigo": "sobran", "texto": "Producción tiene datos de más.",
                                     "detalle": {"tablas": {"menciones": 2}}}],
        "avisos": [], "tablas": {"menciones": {"faltan": 3}}},
        pasos=[{"paso": "seco", "estado": "ok", "en": AHORA,
                "detalle": {"huella": "h1", "resumen": {"respuestas": 3}}}])


# ── Solicitar ────────────────────────────────────────────────────────────

def test_solicitar_crea_seco_pedido(cli, fs) -> None:
    r = _solicitar(cli)
    assert r.status_code == 200, r.text
    assert r.json()["mensaje"] == cand.MSG_SOLICITUD_REGISTRADA
    sid, d = _unica(fs)
    assert (d["estado"], d["accion"], d["rubros"], d["solicitado_por"]) == (
        "seco_pedido", "publicar", ["universidades"], ADMIN)
    assert r.json()["solicitud"]["id"] == sid


def test_un_solo_tramite_a_la_vez(cli, fs) -> None:
    assert _solicitar(cli).status_code == 200
    r = _solicitar(cli)
    assert r.status_code == 422 and r.json()["error"]["message"] == cand.MSG_EN_CURSO
    assert len(fs.datos[SOL]) == 1
    for terminado in ("publicada", "detenida", "fallida", "descartada", "despublicada"):
        next(iter(fs.datos[SOL].values()))["estado"] = terminado
        assert cand.Candidatos.viva(_candidatos(fs)) is None, terminado


def test_la_publicacion_trae_la_solicitud_viva_solo_a_administracion(cli, fs) -> None:
    assert _solicitar(cli).status_code == 200
    sid, _ = _unica(fs)
    a = cli.get("/api/rubros/publicacion", headers=_h("admin")).json()
    assert a["solicitud_viva"]["id"] == sid and a["solicitud_viva"]["estado"] == "seco_pedido"
    e = cli.get("/api/rubros/publicacion", headers=_h("equipo")).json()
    assert e["solicitud_viva"] is None


# ── Seguir ───────────────────────────────────────────────────────────────

def test_seguir_es_solo_de_administracion_y_no_trae_detalles_tecnicos(cli, fs) -> None:
    _solicitar(cli)
    sid, _ = _unica(fs)
    _seco_listo(fs, sid, listo=False)
    assert cli.get(f"/api/rubros/solicitudes/{sid}", headers=_h("equipo")).status_code == 403
    v = cli.get(f"/api/rubros/solicitudes/{sid}", headers=_h("admin")).json()
    assert v["estado"] == "seco_listo" and v["plan"]["listo"] is False
    assert v["plan"]["cortes"] == ["Producción tiene datos de más."]
    assert v["plan"]["resumen"] == {"respuestas": 3}
    assert "tablas" not in v["plan"] and "menciones" not in str(v)
    assert v["pasos"] == [{"paso": "seco", "estado": "ok", "en": AHORA, "texto": None}]
    assert cli.get("/api/rubros/solicitudes/nada", headers=_h("admin")).status_code == 404


# ── Confirmar ────────────────────────────────────────────────────────────

def test_confirmar_con_la_huella_del_plan(cli, fs) -> None:
    _solicitar(cli)
    sid, _ = _unica(fs)
    _seco_listo(fs, sid)
    r = cli.post(f"/api/rubros/solicitudes/{sid}/confirmar", json={"huella": "h1"},
                 headers=_h("admin"))
    assert r.status_code == 200, r.text
    d = fs.datos[SOL][sid]
    assert (d["estado"], d["huella_confirmada"], d["confirmada_por"], d["confirmada_en"]) == (
        "confirmada", "h1", ADMIN, AHORA)


@pytest.mark.parametrize("cuerpo,mensaje", [
    ({"huella": "otra"}, cand.MSG_CAMBIO),
    ({"huella": ""}, cand.MSG_CAMBIO),
])
def test_confirmar_otra_huella_no_confirma(cli, fs, cuerpo, mensaje) -> None:
    _solicitar(cli)
    sid, _ = _unica(fs)
    _seco_listo(fs, sid)
    r = cli.post(f"/api/rubros/solicitudes/{sid}/confirmar", json=cuerpo, headers=_h("admin"))
    assert r.status_code == 422 and r.json()["error"]["message"] == mensaje
    assert fs.datos[SOL][sid]["estado"] == "seco_listo"


def test_no_se_confirma_un_plan_con_cortes_ni_antes_de_la_revision(cli, fs) -> None:
    _solicitar(cli)
    sid, _ = _unica(fs)
    r = cli.post(f"/api/rubros/solicitudes/{sid}/confirmar", json={"huella": "h1"},
                 headers=_h("admin"))
    assert r.status_code == 422 and r.json()["error"]["message"] == cand.MSG_NO_SE_PUEDE_CONFIRMAR
    _seco_listo(fs, sid, listo=False)
    r = cli.post(f"/api/rubros/solicitudes/{sid}/confirmar", json={"huella": "h1"},
                 headers=_h("admin"))
    assert r.status_code == 422 and fs.datos[SOL][sid]["estado"] == "seco_listo"


def test_confirmar_es_solo_de_administracion(cli, fs) -> None:
    _solicitar(cli)
    sid, _ = _unica(fs)
    _seco_listo(fs, sid)
    r = cli.post(f"/api/rubros/solicitudes/{sid}/confirmar", json={"huella": "h1"},
                 headers=_h("equipo"))
    assert r.status_code == 403 and fs.datos[SOL][sid]["estado"] == "seco_listo"


def test_confirmar_sin_huella_es_un_cuerpo_invalido(cli, fs) -> None:
    _solicitar(cli)
    sid, _ = _unica(fs)
    r = cli.post(f"/api/rubros/solicitudes/{sid}/confirmar", json={}, headers=_h("admin"))
    assert r.status_code == 422 and r.json()["error"]["message"] == cand.MSG_CUERPO


# ── Descartar ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("estado,puede", [("seco_pedido", True), ("seco_listo", True),
                                          ("confirmada", True), ("seco_en_curso", False),
                                          ("en_curso", False), ("publicada", False),
                                          ("descartada", False)])
def test_descartar(cli, fs, estado, puede) -> None:
    _solicitar(cli)
    sid, _ = _unica(fs)
    fs.datos[SOL][sid]["estado"] = estado
    r = cli.post(f"/api/rubros/solicitudes/{sid}/descartar", headers=_h("admin"))
    assert (r.status_code == 200) is puede, r.text
    assert fs.datos[SOL][sid]["estado"] == ("descartada" if puede else estado)


def test_descartar_es_solo_de_administracion(cli, fs) -> None:
    _solicitar(cli)
    sid, _ = _unica(fs)
    assert cli.post(f"/api/rubros/solicitudes/{sid}/descartar", headers=_h("equipo")).status_code == 403


# ── Quitar de producción ─────────────────────────────────────────────────

def test_quitar_un_rubro_publicado(cli, fs) -> None:
    publicado = st.CATEGORIAS_LISTADAS[0]
    r = cli.post(f"/api/rubros/despublicaciones/{publicado}", headers=_h("admin"))
    assert r.status_code == 200, r.text
    _, d = _unica(fs)
    assert (d["accion"], d["rubros"], d["estado"]) == ("despublicar", [publicado], "confirmada")
    assert (d["solicitado_por"], d["confirmada_por"], d["confirmada_en"]) == (ADMIN, ADMIN, AHORA)
    assert r.json()["mensaje"] == cand.MSG_DESPUBLICACION_REGISTRADA


def test_no_se_quita_lo_que_no_esta_publicado_ni_con_otro_tramite(cli, fs) -> None:
    r = cli.post("/api/rubros/despublicaciones/universidades", headers=_h("admin"))
    assert r.status_code == 422 and r.json()["error"]["message"] == cand.MSG_NO_PUBLICADO
    _solicitar(cli)
    r = cli.post(f"/api/rubros/despublicaciones/{st.CATEGORIAS_LISTADAS[0]}", headers=_h("admin"))
    assert r.status_code == 422 and r.json()["error"]["message"] == cand.MSG_EN_CURSO


def test_quitar_es_solo_de_administracion(cli, fs) -> None:
    r = cli.post(f"/api/rubros/despublicaciones/{st.CATEGORIAS_LISTADAS[0]}", headers=_h("equipo"))
    assert r.status_code == 403 and SOL not in fs.datos


# ── «Publicado» sale de la copia del promotor ────────────────────────────

def test_publicado_sale_de_la_copia_que_deja_el_promotor(fs) -> None:
    fs.datos = con_latido({cand.COLECCION: {cand.DOC_PUBLICADOS: {"ids": ["universidades"], "version": 9}}})
    cli = TestClient(_app(_candidatos(fs)))
    marcas = _marcas(cli)
    assert marcas["universidades"] == "publicado"
    assert all(marcas[c] is None for c in marcas if c != "universidades")


def test_sin_copia_publicado_es_la_constante(cli) -> None:
    marcas = _marcas(cli)
    for c, m in marcas.items():
        assert (m == "publicado") is (c in st.CATEGORIAS_LISTADAS) or m == "candidato"


def test_lista_de_produccion_con_firestore_caido_usa_la_copia_y_luego_la_constante() -> None:
    fs = FirestoreFalso({cand.COLECCION: {cand.DOC_PUBLICADOS: {"ids": ["gas"]}}})
    t = [0.0]
    lista = cand.ListaDeProduccion(fs, semilla=lambda: ("banca",), reloj=lambda: t[0])
    assert lista.ids() == ("gas",)
    fs.caido = True
    t[0] = cand.SEGUNDOS_DE_CACHE + 1
    assert lista.ids() == ("gas",)                       # la copia anterior
    caida = cand.ListaDeProduccion(fs, semilla=lambda: ("banca",))
    assert caida.ids() == ("banca",)                     # sin copia: la constante




def test_del_entorno_lee_la_copia_del_promotor() -> None:
    """El arranque real (`del_entorno`) conecta «publicado» a la copia."""
    fs = FirestoreFalso({cand.COLECCION: {cand.DOC_PUBLICADOS: {"ids": ["gas", "universidades"]}}})
    c = cand.del_entorno(fs)
    assert c.publicados() == ("gas", "universidades")
    assert cand.del_entorno(FirestoreFalso()).publicados() == tuple(sorted(st.CATEGORIAS_LISTADAS))


def test_si_cambiaron_los_candidatos_no_se_confirma(fs) -> None:
    c = _candidatos(fs)
    cli = TestClient(_app(c))
    _solicitar(cli)
    sid, _ = _unica(fs)
    _seco_listo(fs, sid)
    c.cambiar("administradoras-de-inversion", True, ADMIN)    # un candidato más
    r = cli.post(f"/api/rubros/solicitudes/{sid}/confirmar", json={"huella": "h1"},
                 headers=_h("admin"))
    assert r.status_code == 422 and r.json()["error"]["message"] == cand.MSG_CAMBIO
    assert fs.datos[SOL][sid]["estado"] == "seco_listo"


# ── El promotor tiene que estar activo (latido) ──────────────────────────

def test_sin_latido_no_se_crean_solicitudes() -> None:
    fs = FirestoreFalso()
    cli = TestClient(_app(_candidatos(fs)))
    assert cli.get("/api/rubros/publicacion", headers=_h("admin")).json()["promotor_activo"] is False
    r = _solicitar(cli)
    assert r.status_code == 422 and r.json()["error"]["message"] == cand.MSG_NO_DISPONIBLE
    r = cli.post(f"/api/rubros/despublicaciones/{st.CATEGORIAS_LISTADAS[0]}", headers=_h("admin"))
    assert r.status_code == 422 and r.json()["error"]["message"] == cand.MSG_NO_DISPONIBLE
    assert SOL not in fs.datos


@pytest.mark.parametrize("minutos,activo", [(0, True), (11, True), (13, False), (-1, False)])
def test_el_latido_vale_doce_minutos(minutos, activo) -> None:
    import datetime as dt
    t0 = dt.datetime(2026, 12, 4, 12, 0, tzinfo=dt.timezone.utc)
    fs = FirestoreFalso({cand.COLECCION_PUBLICACION: {cand.DOC_LATIDO: {"en": t0.isoformat()}}})
    c = cand.Candidatos(fs, semilla=lambda: (), publicados=lambda: (),
                        reloj_utc=lambda: t0 + dt.timedelta(minutes=minutos))
    assert c.promotor_activo() is activo


def test_latido_ilegible_o_firestore_caido_no_es_activo() -> None:
    fs = FirestoreFalso({cand.COLECCION_PUBLICACION: {cand.DOC_LATIDO: {"en": "ayer"}}})
    assert cand.Candidatos(fs, semilla=lambda: (), publicados=lambda: ()).promotor_activo() is False
    fs = FirestoreFalso(con_latido())
    fs.caido = True
    assert cand.Candidatos(fs, semilla=lambda: (), publicados=lambda: ()).promotor_activo() is False


def test_promotor_activo_solo_para_administracion(cli) -> None:
    assert cli.get("/api/rubros/publicacion", headers=_h("admin")).json()["promotor_activo"] is True
    assert cli.get("/api/rubros/publicacion", headers=_h("equipo")).json()["promotor_activo"] is False
    assert cli.get("/api/rubros/publicacion", headers=_h("admin")).json()["tope_espera_segundos"] == 1200


# ── Carrera: descartar contra el promotor que la toma ────────────────────

def test_descartar_una_despublicacion_que_nadie_tomo(cli, fs) -> None:
    cli.post(f"/api/rubros/despublicaciones/{st.CATEGORIAS_LISTADAS[0]}", headers=_h("admin"))
    sid, d = _unica(fs)
    assert d["estado"] == "confirmada"
    r = cli.post(f"/api/rubros/solicitudes/{sid}/descartar", headers=_h("admin"))
    assert r.status_code == 200 and fs.datos[SOL][sid]["estado"] == "descartada"


def test_si_el_promotor_la_toma_dentro_de_la_transaccion_el_descarte_pierde(fs) -> None:
    """La transacción del descarte lee la solicitud; si el promotor la tomó
    (confirmada → en_curso) antes de que el descarte confirme, el descarte
    vuelve a leer (reintento de Firestore) y ya no la encuentra descartable.
    El doble simula ese reintento: la primera lectura ve `confirmada`, la
    escritura del promotor llega, y la segunda vuelta ve `en_curso`."""
    c = _candidatos(fs)
    sid = c.despublicar(st.CATEGORIAS_LISTADAS[0], ADMIN)["id"]

    def transaccion_con_carrera(cliente, fn):
        class Tx:
            def set(self, ref, datos):
                # Antes de confirmar el descarte, el promotor la tomó: Firestore
                # aborta y reintenta la función con lo nuevo.
                fs.datos[SOL][sid]["estado"] = "en_curso"
                raise _Reintentar()
        try:
            return fn(Tx())
        except _Reintentar:
            return transaccion_falsa(cliente, fn)

    c._transaccion = transaccion_con_carrera
    with pytest.raises(cand.NoSePuedeConfirmar):
        c.descartar(sid, ADMIN)
    assert fs.datos[SOL][sid]["estado"] == "en_curso"


class _Reintentar(Exception):
    pass
