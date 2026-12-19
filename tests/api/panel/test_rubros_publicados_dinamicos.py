"""La lista de rubros publicados se edita sin desplegar (`publicados.py`).

Qué se exige:

* **`ListaPublicada`**: sin documento, la constante con versión 0; con
  documento, sus ids en el orden de la grilla y su versión; una copia de
  `SEGUNDOS_DE_CACHE`; si Firestore falla, la copia anterior y, sin copia, la
  constante; lo que dice el documento manda aunque la versión no suba; un id
  sin nombre se publica igual (con aviso).
* **El store** lee la lista en cada uso (las dos propiedades y la versión).
* **La caché** renueva todo cuando cambia la versión, sin vaciar nada.
* **La app** no fija la lista al construirse: publicar o despublicar cambia el
  selector, las fichas y los 404 sin rehacer la app.
"""
from __future__ import annotations

import logging

from fastapi.testclient import TestClient

from segunlaia.api.panel import cache as cache_mod
from segunlaia.api.panel import publicados as pub
from segunlaia.api.panel import store as st
from segunlaia.api.panel import vocabulario
from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.origenes import OficialesEnCache
from segunlaia.api.panel.store import BigQueryPanelStore, PanelStoreEstatico
from tests.api.panel.datos_panel import _fila, _verificador_falso
from tests.api.panel.test_rubro_no_publicado import _respuesta

RID_UNI = "d" * 64
NOMBRES = {"banca": "Banca", "gas": "Gas", "aerolineas": "Aerolíneas",
           "universidades": "Universidades"}


def _nombre(c):
    return NOMBRES.get(c, c)


class Reloj:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class Documento:
    """El `cargar` de la lista: lo que hay en Firestore, o una falla."""

    def __init__(self, datos=None):
        self.datos = datos
        self.falla = None
        self.lecturas = 0

    def __call__(self):
        self.lecturas += 1
        if self.falla:
            raise self.falla
        return None if self.datos is None else dict(self.datos)


def _lista(doc, reloj=None, semilla=("gas", "banca")):
    return pub.ListaPublicada(doc, semilla=lambda: semilla, nombre=_nombre,
                              reloj=reloj or Reloj())


# ── 1 · ListaPublicada ────────────────────────────────────────────────────


def test_sin_documento_es_la_constante_con_version_cero():
    assert _lista(Documento()).vigente() == pub.Publicacion(("banca", "gas"), 0)


def test_con_documento_sus_ids_en_el_orden_de_la_grilla():
    doc = Documento({"ids": ["gas", "aerolineas", "banca", "gas", "", 3], "version": 7})
    assert _lista(doc).vigente() == pub.Publicacion(("aerolineas", "banca", "gas"), 7)


def test_la_copia_dura_su_plazo():
    doc, reloj = Documento({"ids": ["gas"], "version": 1}), Reloj()
    lista = _lista(doc, reloj)
    lista.vigente()
    doc.datos = {"ids": ["gas", "universidades"], "version": 2}
    reloj.t = pub.SEGUNDOS_DE_CACHE - 1
    assert lista.vigente().version == 1 and doc.lecturas == 1
    reloj.t = pub.SEGUNDOS_DE_CACHE + 1
    assert lista.vigente() == pub.Publicacion(("gas", "universidades"), 2)


def test_si_firestore_falla_sigue_con_la_copia_y_reintenta_pasado_el_plazo():
    doc, reloj = Documento({"ids": ["universidades"], "version": 3}), Reloj()
    lista = _lista(doc, reloj)
    lista.vigente()
    doc.falla = RuntimeError("sin red")
    reloj.t = pub.SEGUNDOS_DE_CACHE + 1
    assert lista.vigente().ids == ("universidades",)
    reloj.t += 1
    lista.vigente()
    assert doc.lecturas == 2          # no golpea a Firestore en cada petición


def test_sin_copia_y_sin_firestore_es_la_constante():
    doc = Documento()
    doc.falla = RuntimeError("sin red")
    assert _lista(doc).vigente() == pub.Publicacion(("banca", "gas"), 0)


def test_el_documento_manda_aunque_la_version_no_suba():
    """Despublicar a mano en la consola, sin tocar la versión, también vale."""
    doc, reloj = Documento({"ids": ["gas", "banca"], "version": 5}), Reloj()
    lista = _lista(doc, reloj)
    lista.vigente()
    doc.datos = {"ids": ["banca"], "version": 5}
    reloj.t = pub.SEGUNDOS_DE_CACHE + 1
    assert lista.vigente().ids == ("banca",)


def test_un_id_sin_nombre_se_publica_igual_con_aviso(caplog):
    with caplog.at_level(logging.WARNING):
        p = _lista(Documento({"ids": ["gas", "rubro-nuevo"], "version": 1})).vigente()
    assert p.ids == ("gas", "rubro-nuevo")
    assert "rubro-nuevo" in caplog.text


def test_leer_de_firestore():
    class Snap:
        def __init__(self, d):
            self.exists, self._d = d is not None, d

        def to_dict(self):
            return self._d

    class Cli:
        def __init__(self, d):
            self.d, self.pedido = d, None

        def collection(self, c):
            self.pedido = c
            return self

        def document(self, d):
            self.pedido += "/" + d
            return self

        def get(self):
            return Snap(self.d)

    cli = Cli({"ids": ["gas"], "version": 1})
    assert pub.leer_de_firestore(cli)() == {"ids": ["gas"], "version": 1}
    assert cli.pedido == "segunlaia_rubros_publicados/vigentes"
    assert pub.leer_de_firestore(Cli(None))() is None


# ── 2 · El store ──────────────────────────────────────────────────────────


class ListaMovible:
    def __init__(self, ids, version=1):
        self.p = pub.Publicacion(tuple(ids), version)

    def vigente(self):
        return self.p

    def publicar(self, ids, version):
        self.p = pub.Publicacion(tuple(ids), version)


def test_el_store_lee_la_lista_en_cada_uso():
    lista = ListaMovible(["banca"])
    s = BigQueryPanelStore(object(), confianza_umbral="sin_margen", lista=lista)
    assert s.categorias_listadas == ("banca",) and s.publicacion_version == 1
    lista.publicar(["banca", "alimentos"], 2)
    assert s.categorias_listadas == ("banca", "alimentos")
    assert set(s.categorias_publicadas) == {"banca", "alimentos"}
    assert "UNNEST(@categorias_publicadas)" in s._solo_publicadas
    assert s.publicacion_version == 2


def test_sin_lista_el_store_es_el_de_siempre():
    s = BigQueryPanelStore(object(), confianza_umbral="sin_margen")
    assert s.categorias_listadas == st.CATEGORIAS_LISTADAS and s.publicacion_version == 0
    assert BigQueryPanelStore(object(), categorias_listadas=None).categorias_publicadas is None


# ── 3 · La caché ──────────────────────────────────────────────────────────


def test_una_publicacion_renueva_la_cache_sin_vaciarla():
    lista = ListaMovible(["banca"])

    class Contador(PanelStoreEstatico):
        llamadas = 0

        def ranking(self, *a, **k):
            Contador.llamadas += 1
            return []

    c = cache_mod.PanelStoreEnCache(Contador({}, lista=lista), segundos=3600)
    c.ranking()
    c.ranking()
    assert Contador.llamadas == 1
    lista.publicar(["banca"], 2)          # misma lista, otra versión
    c.ranking()
    assert Contador.llamadas == 2
    lista.publicar(["banca", "gas"], 3)
    c.ranking()
    assert Contador.llamadas == 3


# ── 4 · La app no fija la lista ───────────────────────────────────────────


def _cliente(lista):
    filas = [
        _fila("b1", "Banco Uno", "banca", 70.0, 70.0, 100.0, 1, 2),
        _fila("mix", "Marca Mixta", "banca", 40.0, 40.0, 100.0, 2, 2),
        _fila("u1", "Universidad Uno", "universidades", 60.0, 60.0, 100.0, 1, 2),
        _fila("mix", "Marca Mixta", "universidades", 20.0, 20.0, 100.0, 2, 2),
    ]
    respuestas = {RID_UNI: _respuesta(RID_UNI, "category", "universidades", None,
                                      "Universidad Uno")}
    store = PanelStoreEstatico({"puntajes": filas, "respuesta_por_id": respuestas},
                               lista=lista)
    app = create_panel_app(store, logos=CatalogoLogos(), token_verifier=_verificador_falso,
                           oficiales=OficialesEnCache(lambda: []))
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    return c


def test_publicar_y_despublicar_sin_rehacer_la_app():
    lista = ListaMovible(["banca"])
    c = _cliente(lista)
    ids = lambda: [x["category_id"] for x in c.get("/api/categorias").json()["categorias"]]  # noqa: E731
    assert ids() == ["banca"]
    assert c.get("/api/marca/u1").status_code == 404
    assert c.get("/api/categoria/universidades").status_code == 404

    lista.publicar(["universidades", "banca"], 2)
    assert set(ids()) == {"banca", "universidades"}
    assert c.get("/api/marca/u1").status_code == 200

    lista.publicar(["banca"], 3)
    assert ids() == ["banca"]
    assert c.get("/api/marca/u1").status_code == 404


def test_una_respuesta_de_rubro_sigue_a_la_lista_vigente():
    lista = ListaMovible(["banca"])
    c = _cliente(lista)
    assert c.get(f"/api/respuesta/{RID_UNI}").status_code == 404
    lista.publicar(["banca", "universidades"], 2)
    assert c.get(f"/api/respuesta/{RID_UNI}").status_code == 200


def test_la_grilla_sale_en_el_orden_de_la_lista():
    lista = ListaMovible(pub.en_orden_de_la_grilla(["universidades", "banca"],
                                                   vocabulario.nombre_de_categoria))
    c = _cliente(lista)
    ids = [x["category_id"] for x in c.get("/api/categorias").json()["categorias"]]
    assert ids == list(lista.vigente().ids)


def test_en_varias_categorias_mira_la_lista_vigente():
    """Una marca de dos rubros pasa a estar «en varias» cuando se publica el
    segundo, sin rehacer la app."""
    lista = ListaMovible(["banca"])
    c = _cliente(lista)

    def mix_en_banca():
        banca = next(t for t in c.get("/api/grilla").json()["categorias"]
                     if t["category_id"] == "banca")
        return next(m for m in banca["lista"] if m["brand_id"] == "mix")

    assert "en_varias_categorias" not in mix_en_banca()
    lista.publicar(["banca", "universidades"], 2)
    assert mix_en_banca().get("en_varias_categorias") is True


# ── 5 · El arranque ───────────────────────────────────────────────────────


def test_sin_firestore_no_hay_lista_y_los_stores_usan_la_constante():
    from segunlaia.api.panel import __main__ as main_mod

    assert main_mod.lista_del_entorno(None) is None


def test_con_firestore_la_lista_parte_de_la_constante():
    from segunlaia.api.panel import __main__ as main_mod

    class SinDocumento:
        def collection(self, c):
            return self

        def document(self, d):
            return self

        def get(self):
            class S:
                exists = False
            return S()

    lista = main_mod.lista_del_entorno(SinDocumento())
    p = lista.vigente()
    assert set(p.ids) == set(st.CATEGORIAS_LISTADAS) and p.version == 0
    assert list(p.ids) == list(st.CATEGORIAS_LISTADAS)   # mismo orden de grilla


def test_las_tres_dimensiones_comparten_la_lista():
    """`_stores` pasa la MISMA lista a visibilidad, confiabilidad y
    recomendación: una publicación no puede verse en una sola."""
    import inspect

    from segunlaia.api.panel import __main__ as main_mod

    fuente = inspect.getsource(main_mod._stores)
    assert fuente.count("lista=lista") == 3


def test_solo_los_stores_del_sitio_publico_leen_la_lista():
    """Los hosts con login sirven todas las categorías: la lista editable
    gobierna solo a la aplicación pública."""
    import inspect

    from segunlaia.api.panel import __main__ as main_mod

    fuente = inspect.getsource(main_mod.construir)
    assert fuente.count("lista_del_entorno(") == 1
    assert "internos = _stores(cli, pin, None)" in fuente
    publicos = fuente[fuente.index("publicos = _stores("):fuente.index("internos = ")]
    assert "lista=lista)" in publicos
