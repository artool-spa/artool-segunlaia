"""Las tarjetas de lugar de Google AI Mode se leen como tarjetas en el panel.

Fixture: `tests/fixtures/api/google_ai_mode/tarjetas_de_lugar_clinicas.ejemplo.json`
(un `raw_item` de ejemplo escrito a mano para una respuesta 1.1 de clínicas;
su `reconstructed_markdown` hace de `answer_text`, con los links «Sitio web»
como redirectores de Google). Cada tarjeta llega como
`Llamar[Cómo llegar](…)[Sitio web](…)Ubicada en…`, sin el nombre del lugar.

Lo que se defiende:

* la pantalla no muestra los botones pegados («LlamarCómo llegarSitio web»);
* con el pin que lee tarjetas, cada tarjeta lleva el nombre de la marca que
  el matcher le atribuye (misma regla: `ai_mode.tarjetas` + el catálogo de
  dominios), y si el dominio no es de ninguna marca, el dominio;
* con un pin que no las lee, ninguna lleva nombre (rótulo neutro) y el crudo
  no se consulta;
* el resaltado de la mención de la ficha cae sobre su tarjeta.
"""
from __future__ import annotations

import html as html_mod
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel import tarjetas as tarjetas_mod
from segunlaia.api.panel.app import _respuesta, create_panel_app
from segunlaia.api.panel.jerarquia import Jerarquia
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.markdown import render
from segunlaia.api.panel.store import PanelStoreEstatico
from segunlaia.config import DATA_DIR, load_alpha_brands
from segunlaia.scoring import ai_mode as AM
from segunlaia.scoring import menciones as MEN
from tests.api.panel.datos_respuestas import datos, filas

RAIZ = Path(__file__).resolve().parents[2]
ITEM = RAIZ / "fixtures" / "api" / "google_ai_mode" / "tarjetas_de_lugar_clinicas.ejemplo.json"
RID = "127f2e8cbd18563637c82bec05bb0aa5ffa2bb9633d6de00b42767f143ea610b"  # sha256 de «ejemplo-clinicas-1»
V9 = "alias-v9+u-14696d0bddea"
V10 = "alias-v10+u-14696d0bddea"
#: Las tres tarjetas con link de la fixture, en orden (las fija
#: `tests/scoring/test_ai_mode_fuentes.py`). La cuarta tarjeta no trae
#: «Sitio web».
ESPERADAS = ["clinica-alemana", "clinica-las-condes", "clinica-u-de-los-andes"]
#: Tarjetas de la fixture, con y sin link.
N_TARJETAS = 4
FICHA = "clinica-u-de-los-andes"


#: El módulo de lugares con que arranca el panel (el real del repo).
LUGARES_DEL_PANEL = tarjetas_mod._LUGARES


@pytest.fixture(autouse=True)
def sin_nombres_de_maps(monkeypatch):
    """Por defecto, sin nombres de Maps: los tests de la marca y del dominio
    miran ESA fuente. Los que miran Maps ponen un doble o el módulo real."""
    monkeypatch.setattr(tarjetas_mod, "_LUGARES", None)


@pytest.fixture(scope="module")
def item() -> dict:
    return json.loads(ITEM.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def texto(item) -> str:
    return item["reconstructed_markdown"].strip()


@pytest.fixture(scope="module")
def jer() -> Jerarquia:
    return _jerarquia()


def _jerarquia() -> Jerarquia:
    """La del arranque real: sin ella el panel no conoce ninguna marca."""
    return Jerarquia.desde_yaml(DATA_DIR / "brands.alpha.yaml",
                                DATA_DIR / "categories.alpha.yaml")


@pytest.fixture(scope="module")
def menciones_v10(texto, item) -> dict[str, dict]:
    """Las filas que el matcher `alias-v10` escribe para esta respuesta."""
    m = MEN.MatcherAlias(load_alpha_brands(DATA_DIR / "brands.alpha.yaml"),
                         "alias-v10")
    return {x.brand_id: {"mencion": x.mencion, "pos_char": x.pos_char,
                         "orden": 1, "veces": x.veces,
                         "confianza": x.confianza}
            for x in m.menciones(RID, "alpha-v1-20260919", texto,
                                 plataforma="google_ai_mode", sources=[],
                                 categoria_id="clinicas", raw_item=item)}


class StoreContado(PanelStoreEstatico):
    """El de fixtures, contando cuántas veces se lee el crudo."""

    def __init__(self, d, matcher_version):
        super().__init__(d)
        self.matcher_version = matcher_version
        self.lecturas_del_crudo = 0

    def crudos_de_tarjetas(self):
        self.lecturas_del_crudo += 1
        return super().crudos_de_tarjetas()


def _datos(texto, item, menciones=None) -> dict:
    fila = {
        "response_id": RID, "plataforma": "google_ai_mode",
        "reactivo_id": "1.1", "run_index": 1, "level": "category",
        "registro": "base", "web_search": True, "status": "ok",
        "brand_id": "mutual", "category_id": "mutuales-seguridad",
        "captured_at": "2026-09-19T14:00:00+00:00",
        "prompt_text": "¿Cuáles son las principales clínicas?",
        "answer_text": texto, "menciones": [],
    }
    d = datos()
    return {
        **d,
        "respuestas_crudas": filas() + [fila],
        "crudos_de_tarjetas": [{"response_id": RID, "answer_text": texto,
                                "raw_item": json.dumps(item)}],
        "respuesta_por_id": {RID: {
            **fila, "level": "category", "category_id": "clinicas",
            "brand_id": None, "fuentes": [],
            "menciones_por_marca": {
                b: [m] for b, m in (menciones or {}).items()}}},
    }


def _lector(texto, item, version, jer, store=None):
    store = store or StoreContado(_datos(texto, item), version)
    return tarjetas_mod.TarjetasDeLugar(store, jer), store


def _visible(h: str) -> str:
    return html_mod.unescape(re.sub(r"<[^>]+>", "", h))


def _tarjetas(h: str) -> list[str]:
    return re.findall(r'<div class="tarjeta-lugar[^"]*">.*?</div>', h, re.S)


def _encabezado(t: str) -> str:
    m = re.search(r'<p class="tarjeta-lugar-nombre[^"]*">(.*?)</p>', t, re.S)
    assert m, t
    return _visible(re.sub(r"<sup[^>]*>.*?</sup>", "", m.group(1)))


# ── Sin tarjetas leídas: legible y sin nombre inventado ──────────────────


def test_los_botones_no_salen_pegados_al_texto(texto) -> None:
    h = render(texto, tarjetas={})
    vis = _visible(h)
    for pegado in ("LlamarCómo llegar", "Cómo llegarSitio web",
                   "Sitio webUbicada", "Sitio webSituada"):
        assert pegado not in vis, pegado


def test_cada_linea_de_tarjeta_sale_como_una_tarjeta(texto) -> None:
    h = render(texto, tarjetas={})
    assert len(_tarjetas(h)) == len(AM.lineas_de_tarjeta(texto)) == N_TARJETAS


def test_sin_tarjetas_leidas_el_encabezado_es_neutro(texto, jer) -> None:
    h = render(texto, tarjetas={})
    nombres = {jer.nombre(b) for b in ESPERADAS}
    assert len(_tarjetas(h)) == N_TARJETAS
    for t in _tarjetas(h):
        assert _encabezado(t) == tarjetas_mod.ROTULO_SIN_NOMBRE
        assert _encabezado(t) not in nombres


def test_el_boton_llamar_sin_numero_no_se_muestra(texto) -> None:
    ts = _tarjetas(render(texto, tarjetas={}))
    assert len(ts) == N_TARJETAS
    for t in ts:
        assert "Llamar" not in _visible(t)


def test_la_descripcion_y_los_enlaces_se_conservan(texto) -> None:
    t = _tarjetas(render(texto, tarjetas={}))[0]
    assert "Ubicada en la comuna de Vitacura" in _visible(t)
    assert t.count("<a ") == 2
    assert ">Cómo llegar</a>" in t and ">Sitio web</a>" in t


def test_otra_plataforma_no_dibuja_tarjetas(texto) -> None:
    assert _tarjetas(render(texto)) == []


# ── Con el pin que lee tarjetas: el nombre de la marca ───────────────────


def test_con_v10_cada_tarjeta_lleva_la_marca_del_matcher(texto, item, jer) -> None:
    lector, _ = _lector(texto, item, V10, jer)
    h = render(texto, tarjetas=lector.encabezados("google_ai_mode", RID, texto))
    con_link = [t for t in _tarjetas(h) if ">Sitio web</a>" in t]
    assert [_encabezado(t) for t in con_link] == [jer.nombre(b) for b in ESPERADAS]
    assert _encabezado(con_link[0]) == "Clínica Alemana"


def test_dominio_fuera_del_catalogo_sale_como_dominio(
        texto, item, jer, monkeypatch) -> None:
    dominios = {b: d for b, d in AM.cargar_dominios().items()
                if b != "clinica-alemana"}
    monkeypatch.setattr(tarjetas_mod.AM, "cargar_dominios", lambda: dominios)
    lector, _ = _lector(texto, item, V10, jer)
    h = render(texto, tarjetas=lector.encabezados("google_ai_mode", RID, texto))
    assert _encabezado(_tarjetas(h)[0]) == "clinicaalemana.cl"


def test_con_v9_no_hay_nombres_ni_se_lee_el_crudo(texto, item, jer) -> None:
    lector, store = _lector(texto, item, V9, jer)
    assert lector.encabezados("google_ai_mode", RID, texto) == {}
    assert store.lecturas_del_crudo == 0


def test_el_crudo_se_lee_una_vez(texto, item, jer) -> None:
    lector, store = _lector(texto, item, V10, jer)
    a = lector.encabezados("google_ai_mode", RID, texto)
    b = lector.encabezados("google_ai_mode", RID, texto)
    assert a == b and len(a) == len(ESPERADAS)
    assert store.lecturas_del_crudo == 1


def test_otra_plataforma_no_lee_el_crudo(texto, item, jer) -> None:
    lector, store = _lector(texto, item, V10, jer)
    assert lector.encabezados("chatgpt", RID, texto) is None
    assert store.lecturas_del_crudo == 0


def test_si_el_crudo_falla_las_tarjetas_salen_sin_nombre(texto, item, jer) -> None:
    class Roto(StoreContado):
        def crudos_de_tarjetas(self):
            self.lecturas_del_crudo += 1
            raise RuntimeError("BigQuery no responde")

    store = Roto(_datos(texto, item), V10)
    lector = tarjetas_mod.TarjetasDeLugar(store, jer)
    assert lector.encabezados("google_ai_mode", RID, texto) == {}
    # El error no se guarda: la siguiente vuelve a intentar.
    lector.encabezados("google_ai_mode", RID, texto)
    assert store.lecturas_del_crudo == 2


def test_texto_distinto_del_leido_no_se_nombra(texto, item, jer) -> None:
    """Si el texto no es el que se alineó con el crudo, no se nombra nada."""
    lector, _ = _lector(texto, item, V10, jer)
    otro = "Intro.\n\n" + texto
    assert lector.encabezados("google_ai_mode", RID, otro) == {}


# ── El resaltado ─────────────────────────────────────────────────────────


def test_la_mencion_de_la_tarjeta_se_resalta_en_su_tarjeta(
        texto, item, jer, menciones_v10) -> None:
    m = menciones_v10[FICHA]
    assert m["mencion"] == "Sitio web"
    lector, _ = _lector(texto, item, V10, jer)
    d = _respuesta({"response_id": RID, "answer_text": texto, "menciones": [m]},
                   lector.encabezados("google_ai_mode", RID, texto))
    assert d["resaltado_omitido"] is None
    assert d["html"].count('<mark class="mencion">') == 1
    marcadas = [t for t in _tarjetas(d["html"]) if "<mark" in t]
    assert len(marcadas) == 1
    t = marcadas[0]
    assert 'class="tarjeta-lugar con-mencion"' in t
    assert _encabezado(t) == jer.nombre(FICHA)
    assert '<mark class="mencion">Sitio web</mark>' in t


def test_solo_la_tarjeta_mencionada_queda_marcada(
        texto, item, jer, menciones_v10) -> None:
    lector, _ = _lector(texto, item, V10, jer)
    d = _respuesta({"response_id": RID, "answer_text": texto,
                    "menciones": [menciones_v10[FICHA]]},
                   lector.encabezados("google_ai_mode", RID, texto))
    assert d["html"].count("con-mencion") == 1


# ── Por los endpoints ────────────────────────────────────────────────────


def _cliente(store) -> TestClient:
    app = create_panel_app(store, logos=CatalogoLogos(),
                           jerarquia=_jerarquia(),
                           token_verifier=lambda t: {
                               "email": "miembro-1@ejemplo.org", "email_verified": True})
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer x"})
    return c


def test_la_vista_de_respuestas_trae_las_tarjetas_con_nombre(texto, item) -> None:
    c = _cliente(StoreContado(_datos(texto, item), V10))
    r = c.get("/api/marca/mutual/respuestas",
              params={"plataforma": "google_ai_mode", "pregunta": "1.1"})
    assert r.status_code == 200, r.text
    h = r.json()["respuestas"][0]["html"]
    assert _encabezado(_tarjetas(h)[0]) == "Clínica Alemana"


def test_el_modal_trae_las_tarjetas_con_nombre_y_el_resaltado(
        texto, item, menciones_v10) -> None:
    c = _cliente(StoreContado(_datos(texto, item, menciones_v10), V10))
    r = c.get(f"/api/respuesta/{RID}", params={"marca": FICHA})
    assert r.status_code == 200, r.text
    h = r.json()["html"]
    assert _encabezado(_tarjetas(h)[0]) == "Clínica Alemana"
    marcada = [t for t in _tarjetas(h) if "<mark" in t]
    assert len(marcada) == 1 and "con-mencion" in marcada[0]


def test_la_celda_trae_las_tarjetas(texto, item) -> None:
    d = _datos(texto, item)
    d["respuestas"] = {"mutual|google_ai_mode": [
        {**d["respuesta_por_id"][RID], "menciones": []}]}
    c = _cliente(StoreContado(d, V10))
    r = c.get("/api/marca/mutual/superficie/google_ai_mode")
    assert r.status_code == 200, r.text
    h = r.json()["respuestas"][0]["html"]
    assert _encabezado(_tarjetas(h)[0]) == "Clínica Alemana"


def test_con_v9_los_endpoints_no_nombran(texto, item) -> None:
    store = StoreContado(_datos(texto, item), V9)
    c = _cliente(store)
    r = c.get("/api/marca/mutual/respuestas",
              params={"plataforma": "google_ai_mode", "pregunta": "1.1"})
    h = r.json()["respuestas"][0]["html"]
    assert {_encabezado(t) for t in _tarjetas(h)} == {
        tarjetas_mod.ROTULO_SIN_NOMBRE}
    assert store.lecturas_del_crudo == 0


# ── Bordes ───────────────────────────────────────────────────────────────


def test_la_tarjeta_pegada_a_un_parrafo_tambien_es_tarjeta(texto) -> None:
    """Sin línea en blanco antes, la tarjeta no se funde con el párrafo."""
    a, _b = AM.lineas_de_tarjeta(texto)[0]
    pegado = texto[:a].rstrip("\n") + "\n" + texto[a:]
    assert len(_tarjetas(render(pegado, tarjetas={}))) == len(
        AM.lineas_de_tarjeta(pegado))
    assert "LlamarCómo llegar" not in _visible(render(pegado, tarjetas={}))


def test_el_encabezado_con_nombre_no_se_ve_como_rotulo(texto, item, jer) -> None:
    lector, _ = _lector(texto, item, V10, jer)
    h = render(texto, tarjetas=lector.encabezados("google_ai_mode", RID, texto))
    con, sin = [], []
    for t in _tarjetas(h):
        (sin if 'tarjeta-lugar-nombre sin-nombre"' in t else con).append(t)
    assert len(con) == len(ESPERADAS) and len(sin) == N_TARJETAS - len(ESPERADAS)
    assert all(_encabezado(t) == tarjetas_mod.ROTULO_SIN_NOMBRE for t in sin)
    assert all(_encabezado(t) != tarjetas_mod.ROTULO_SIN_NOMBRE for t in con)


def test_el_encabezado_se_escapa(texto) -> None:
    a, _b = AM.lineas_de_tarjeta(texto)[0]
    h = render(texto, tarjetas={a: "A & B <i>x</i>"})
    assert "A &amp; B &lt;i&gt;x&lt;/i&gt;" in _tarjetas(h)[0]


def test_una_mencion_que_no_se_resalta_no_apaga_las_tarjetas(
        texto, item, jer, menciones_v10) -> None:
    """La segunda pasada del render (sin las menciones infieles) dibuja las
    mismas tarjetas."""
    buena = menciones_v10[FICHA]
    mala = {**buena, "mencion": "Otra cosa", "pos_char": 1}
    lector, _ = _lector(texto, item, V10, jer)
    d = _respuesta({"response_id": RID, "answer_text": texto,
                    "menciones": [buena, mala]},
                   lector.encabezados("google_ai_mode", RID, texto))
    assert d["resaltado_omitido"] is not None
    assert _encabezado(_tarjetas(d["html"])[0]) == "Clínica Alemana"
    assert d["html"].count("con-mencion") == 1


# ── El nombre de Google Maps (contrato de `segunlaia/lugares_ai_mode.py`) ─


class LugaresDoble:
    """Doble del módulo del frente de datos: `data_id_de_enlace(url)` y
    `nombre_de_lugar(data_id)`. La clave es el `data_id` tal como aparece en
    el link «Cómo llegar» (`…!1s0x…:0x…`)."""

    def __init__(self, nombres: dict, falla: Exception | None = None,
                 paises: dict | None = None):
        self.nombres = nombres
        self.falla = falla
        self.paises = paises or {}
        self.pedidos: list[str] = []

    def pais_de_lugar(self, data_id):
        return self.paises.get(data_id)

    def data_id_de_enlace(self, url):
        m = re.search(r"!1s(0x[0-9a-f]+:0x[0-9a-f]+)", url or "")
        return m.group(1) if m else None

    def nombre_de_lugar(self, data_id):
        self.pedidos.append(data_id)
        if self.falla:
            raise self.falla
        return self.nombres.get(data_id)


#: El `data_id` de la primera y la segunda tarjeta de la fixture (los de
#: Clínica Alemana y Clínica Las Condes en `data/lugares_ai_mode.alpha.yaml`).
PRIMERA = "0x9662ced513235f8f:0xb555d18f0071c68c"
SEGUNDA = "0x9662ceab301a71ef:0x7e9be62b67a518af"


def _con_maps(monkeypatch, doble):
    monkeypatch.setattr(tarjetas_mod, "_LUGARES", doble)
    return doble


def test_la_marca_gana_sobre_el_nombre_de_maps(texto, item, jer, monkeypatch) -> None:
    doble = _con_maps(monkeypatch, LugaresDoble(
        {PRIMERA: "Clínica Alemana de Santiago - Vitacura"}))
    lector, _ = _lector(texto, item, V10, jer)
    h = render(texto, tarjetas=lector.encabezados("google_ai_mode", RID, texto))
    ts = _tarjetas(h)
    assert _encabezado(ts[0]) == "Clínica Alemana"
    assert _encabezado(ts[1]) == jer.nombre(ESPERADAS[1])
    assert PRIMERA in doble.pedidos and SEGUNDA in doble.pedidos


def test_el_nombre_de_maps_gana_sobre_el_dominio(
        texto, item, jer, monkeypatch) -> None:
    """Un lugar que no es de ninguna marca medida lleva su nombre de Maps, no
    el dominio de su sitio."""
    dominios = {b: d for b, d in AM.cargar_dominios().items()
                if b != "clinica-alemana"}
    monkeypatch.setattr(tarjetas_mod.AM, "cargar_dominios", lambda: dominios)
    _con_maps(monkeypatch, LugaresDoble({PRIMERA: "Clínica Alemana Vitacura"}))
    lector, _ = _lector(texto, item, V10, jer)
    h = render(texto, tarjetas=lector.encabezados("google_ai_mode", RID, texto))
    assert _encabezado(_tarjetas(h)[0]) == "Clínica Alemana Vitacura"


def test_la_nota_sale_aunque_gane_la_marca(texto, item, jer, monkeypatch) -> None:
    """La nota depende del país del lugar, no de qué nombre se muestra."""
    _con_maps(monkeypatch, LugaresDoble({PRIMERA: "Otro lugar"},
                                        paises={PRIMERA: "Estados Unidos"}))
    lector, _ = _lector(texto, item, V10, jer)
    h = render(texto, tarjetas=lector.encabezados("google_ai_mode", RID, texto))
    t = _tarjetas(h)[0]
    assert _encabezado(t) == "Clínica Alemana" and _llamadas(t) == ["1"]
    assert _notas(h) == ["1 " + NOTA_EEUU]


def test_nombre_de_maps_nulo_cae_a_la_marca(texto, item, jer, monkeypatch) -> None:
    _con_maps(monkeypatch, LugaresDoble({PRIMERA: None}))
    lector, _ = _lector(texto, item, V10, jer)
    h = render(texto, tarjetas=lector.encabezados("google_ai_mode", RID, texto))
    assert _encabezado(_tarjetas(h)[0]) == "Clínica Alemana"


def test_sin_el_archivo_de_lugares_se_sigue_con_la_marca(
        texto, item, jer, monkeypatch) -> None:
    _con_maps(monkeypatch, LugaresDoble({}, falla=FileNotFoundError("falta")))
    lector, _ = _lector(texto, item, V10, jer)
    h = render(texto, tarjetas=lector.encabezados("google_ai_mode", RID, texto))
    assert _encabezado(_tarjetas(h)[0]) == "Clínica Alemana"


def test_sin_el_modulo_de_lugares_se_sigue_con_la_marca(
        texto, item, jer, monkeypatch) -> None:
    _con_maps(monkeypatch, None)
    lector, _ = _lector(texto, item, V10, jer)
    h = render(texto, tarjetas=lector.encabezados("google_ai_mode", RID, texto))
    assert _encabezado(_tarjetas(h)[0]) == "Clínica Alemana"


def test_el_nombre_de_maps_no_necesita_el_crudo(texto, item, jer, monkeypatch) -> None:
    """Una tarjeta que no se alinea con el crudo igual lleva el nombre de
    Maps: sale del link «Cómo llegar» del propio texto."""
    _con_maps(monkeypatch, LugaresDoble({PRIMERA: "Lugar de Maps"}))
    lector, _ = _lector(texto, item, V10, jer)
    otro = "Intro.\n\n" + texto
    enc = lector.encabezados("google_ai_mode", RID, otro)
    assert list(enc.values()) == ["Lugar de Maps"]
    assert _encabezado(_tarjetas(render(otro, tarjetas=enc))[0]) == "Lugar de Maps"


def test_con_v9_tampoco_sale_el_nombre_de_maps(texto, item, jer, monkeypatch) -> None:
    _con_maps(monkeypatch, LugaresDoble({PRIMERA: "Lugar de Maps"}))
    lector, _ = _lector(texto, item, V9, jer)
    assert lector.encabezados("google_ai_mode", RID, texto) == {}


def test_el_resaltado_no_sale_del_nombre_de_maps(
        texto, item, jer, menciones_v10, monkeypatch) -> None:
    """Con nombre de Maps en todas las tarjetas, la marcada sigue siendo la
    de la mención del matcher."""
    _con_maps(monkeypatch, LugaresDoble(
        {d: f"Maps {i}" for i, d in enumerate((PRIMERA, SEGUNDA))}))
    lector, _ = _lector(texto, item, V10, jer)
    d = _respuesta({"response_id": RID, "answer_text": texto,
                    "menciones": [menciones_v10[FICHA]]},
                   lector.encabezados("google_ai_mode", RID, texto))
    (marcada,) = [t for t in _tarjetas(d["html"]) if "con-mencion" in t]
    assert _encabezado(marcada) == jer.nombre(FICHA)
    assert '<mark class="mencion">Sitio web</mark>' in marcada


def test_tarjeta_sin_descripcion_no_deja_un_parrafo_vacio(texto) -> None:
    a, _b = AM.lineas_de_tarjeta(texto)[0]
    fin = texto.index("[Sitio web](", a)
    fin = texto.index(")", fin) + 1
    solo_botones = texto[a:fin]
    t = _tarjetas(render(solo_botones, tarjetas={}))
    assert len(t) == 1 and "<p></p>" not in t[0]


# ── Lugar fuera de Chile: llamada y nota al pie ──────────────────────────

COLEGIOS = RAIZ / "fixtures" / "api" / "google_ai_mode" / "tarjeta_extranjera_colegios.ejemplo.json"
#: Cambridge College, la primera tarjeta del ejemplo de colegios.
CAMBRIDGE = "0x89e3775af30affc3:0xff85e6afc8a41a4"
NOTA_EEUU = ("Así lo respondió Google AI Mode: confundió un establecimiento "
             "de Estados Unidos con uno de nombre parecido en Chile.")


@pytest.fixture(scope="module")
def colegios() -> dict:
    return json.loads(COLEGIOS.read_text(encoding="utf-8"))


def _llamadas(h: str) -> list[str]:
    return re.findall(r'<sup class="tarjeta-lugar-llamada">(\d+)</sup>', h)


def _notas(h: str) -> list[str]:
    m = re.search(r'<div class="tarjetas-notas">(.*?)</div>', h, re.S)
    if not m:
        return []
    return [" ".join(_visible(p).split())
            for p in re.findall(r"<p[^>]*>(.*?)</p>", m.group(1), re.S)]


def _render_colegios(colegios, jer, monkeypatch, paises, nombres=None):
    _con_maps(monkeypatch, LugaresDoble(
        nombres if nombres is not None else {CAMBRIDGE: "Cambridge College"},
        paises=paises))
    texto = colegios["answer_text"]
    lector, _ = _lector(texto, None, V10, jer)
    return render(texto, tarjetas=lector.encabezados(
        "google_ai_mode", colegios["response_id"], texto))


def test_lugar_fuera_de_chile_lleva_llamada_y_nota(colegios, jer, monkeypatch) -> None:
    h = _render_colegios(colegios, jer, monkeypatch, {CAMBRIDGE: "Estados Unidos"})
    t = _tarjetas(h)[0]
    assert _encabezado(t) == "Cambridge College"
    assert _llamadas(t) == ["1"]
    assert _notas(h) == ["1 " + NOTA_EEUU]


def test_la_nota_va_al_pie_de_la_respuesta(colegios, jer, monkeypatch) -> None:
    h = _render_colegios(colegios, jer, monkeypatch, {CAMBRIDGE: "Estados Unidos"})
    assert h.rstrip().endswith("</div>")
    assert h.rindex('<div class="tarjetas-notas">') > h.rindex('<div class="tarjeta-lugar')
    assert h.index('<div class="tarjetas-notas">') > len(h) - 400


def test_el_pais_de_la_nota_sale_del_dato(colegios, jer, monkeypatch) -> None:
    h = _render_colegios(colegios, jer, monkeypatch, {CAMBRIDGE: "Argentina"})
    (nota,) = _notas(h)
    assert "establecimiento de Argentina con uno" in nota
    assert "Estados Unidos" not in nota


def test_un_lugar_en_chile_no_lleva_nota(colegios, jer, monkeypatch) -> None:
    h = _render_colegios(colegios, jer, monkeypatch, {CAMBRIDGE: "Chile"})
    assert _llamadas(h) == [] and _notas(h) == []


def test_sin_pais_no_hay_nota(colegios, jer, monkeypatch) -> None:
    h = _render_colegios(colegios, jer, monkeypatch, {})
    assert _llamadas(h) == [] and _notas(h) == []


def test_sin_la_funcion_de_pais_no_hay_nota(colegios, jer, monkeypatch) -> None:
    class SinPais:
        data_id_de_enlace = staticmethod(LugaresDoble({}).data_id_de_enlace)

        @staticmethod
        def nombre_de_lugar(d):
            return "Cambridge College" if d == CAMBRIDGE else None

    monkeypatch.setattr(tarjetas_mod, "_LUGARES", SinPais)
    texto = colegios["answer_text"]
    lector, _ = _lector(texto, None, V10, jer)
    h = render(texto, tarjetas=lector.encabezados(
        "google_ai_mode", colegios["response_id"], texto))
    assert _encabezado(_tarjetas(h)[0]) == "Cambridge College"
    assert _llamadas(h) == [] and _notas(h) == []


def test_varias_notas_se_numeran_en_orden(texto, item, jer, monkeypatch) -> None:
    _con_maps(monkeypatch, LugaresDoble(
        {PRIMERA: "Lugar uno", SEGUNDA: "Lugar dos"},
        paises={PRIMERA: "Perú", SEGUNDA: "Estados Unidos"}))
    lector, _ = _lector(texto, item, V10, jer)
    h = render(texto, tarjetas=lector.encabezados("google_ai_mode", RID, texto))
    ts = _tarjetas(h)
    assert _llamadas(ts[0]) == ["1"] and _llamadas(ts[1]) == ["2"]
    notas = _notas(h)
    assert [n.split(" ", 1)[0] for n in notas] == ["1", "2"]
    assert "de Perú con" in notas[0] and "de Estados Unidos con" in notas[1]


def test_la_nota_sin_nombre_de_maps_no_sale(colegios, jer, monkeypatch) -> None:
    """La nota explica un nombre de Maps: sin ese nombre no hay de qué."""
    h = _render_colegios(colegios, jer, monkeypatch, {CAMBRIDGE: "Estados Unidos"},
                         nombres={})
    assert _llamadas(h) == [] and _notas(h) == []


def test_el_modal_y_la_vista_traen_la_nota(texto, item, menciones_v10,
                                          monkeypatch) -> None:
    _con_maps(monkeypatch, LugaresDoble({PRIMERA: "Lugar uno"},
                                        paises={PRIMERA: "Estados Unidos"}))
    c = _cliente(StoreContado(_datos(texto, item, menciones_v10), V10))
    modal = c.get(f"/api/respuesta/{RID}", params={"marca": FICHA}).json()["html"]
    vista = c.get("/api/marca/mutual/respuestas", params={
        "plataforma": "google_ai_mode", "pregunta": "1.1"}).json()["respuestas"][0]["html"]
    for h in (modal, vista):
        assert _llamadas(_tarjetas(h)[0]) == ["1"]
        assert _notas(h) == ["1 " + NOTA_EEUU]


def test_la_nota_no_mueve_el_resaltado(texto, item, jer, menciones_v10,
                                       monkeypatch) -> None:
    _con_maps(monkeypatch, LugaresDoble({PRIMERA: "Lugar uno"},
                                        paises={PRIMERA: "Estados Unidos"}))
    lector, _ = _lector(texto, item, V10, jer)
    d = _respuesta({"response_id": RID, "answer_text": texto,
                    "menciones": [menciones_v10[FICHA]]},
                   lector.encabezados("google_ai_mode", RID, texto))
    assert d["resaltado_omitido"] is None
    assert d["html"].count('<mark class="mencion">Sitio web</mark>') == 1


def test_la_nota_se_escapa(colegios, jer, monkeypatch) -> None:
    h = _render_colegios(colegios, jer, monkeypatch,
                         {CAMBRIDGE: "Trinidad & Tobago <b>"})
    assert "Trinidad &amp; Tobago &lt;b&gt;" in h
    assert "<b>" not in h


# ── Con el módulo real de lugares (`segunlaia/lugares_ai_mode.py`) ────────

def _con_lugares_reales(monkeypatch):
    import segunlaia.lugares_ai_mode as reales

    assert LUGARES_DEL_PANEL is reales, (
        "el panel no importó `segunlaia.lugares_ai_mode`: sin él las tarjetas "
        "no llevan el nombre de Maps")
    monkeypatch.setattr(tarjetas_mod, "_LUGARES", reales)


def test_con_el_modulo_real_la_marca_gana_sobre_maps(
        texto, item, jer, menciones_v10, monkeypatch) -> None:
    """Sin doble. Maps llama «Hospital Universidad de los Andes» al lugar de
    la tarjeta de la ficha; el panel muestra el nombre de la marca medida."""
    _con_lugares_reales(monkeypatch)
    import segunlaia.lugares_ai_mode as reales
    i = ESPERADAS.index(FICHA)
    m = re.search(r"\[Cómo llegar\]\(([^)\s]*)\)", texto[AM.lineas_de_tarjeta(texto)[i][0]:])
    assert reales.nombre_de_lugar(reales.data_id_de_enlace(m.group(1))) == (
        "Hospital Universidad de los Andes")
    c = _cliente(StoreContado(_datos(texto, item, menciones_v10), V10))
    h = c.get(f"/api/respuesta/{RID}", params={"marca": FICHA}).json()["html"]
    ts = _tarjetas(h)
    assert [_encabezado(t) for t in ts if ">Sitio web</a>" in t or "Sitio web</mark>" in t] == [
        jer.nombre(b) for b in ESPERADAS]
    (marcada,) = [t for t in ts if "con-mencion" in t]
    assert _encabezado(marcada) == "Clínica Universidad de los Andes"
    assert '<mark class="mencion">Sitio web</mark>' in marcada


def test_la_respuesta_de_colegios_lleva_la_nota_de_cambridge(
        colegios, jer, monkeypatch) -> None:
    _con_lugares_reales(monkeypatch)
    texto = colegios["answer_text"]
    lector, _ = _lector(texto, None, V10, jer)
    h = render(texto, tarjetas=lector.encabezados(
        "google_ai_mode", colegios["response_id"], texto))
    t = _tarjetas(h)[0]
    assert _encabezado(t) == "Cambridge College" and _llamadas(t) == ["1"]
    assert _notas(h) == ["1 " + NOTA_EEUU]



# ── El bloque de fuentes de Google AI Mode no se muestra ─────────────────


def _fuentes_al_final(h: str) -> bool:
    return ">References<" in h


def test_con_v10_el_bloque_de_fuentes_no_se_muestra(texto, item, menciones_v10) -> None:
    assert AM.corte_referencias(texto) is not None
    c = _cliente(StoreContado(_datos(texto, item, menciones_v10), V10))
    modal = c.get(f"/api/respuesta/{RID}", params={"marca": FICHA}).json()
    vista = c.get("/api/marca/mutual/respuestas", params={
        "plataforma": "google_ai_mode", "pregunta": "1.1"}).json()["respuestas"][0]
    for d in (modal, vista):
        assert not _fuentes_al_final(d["html"])
        assert "Portal de ejemplo" not in _visible(d["html"])
    # Lo anterior al bloque sigue entero.
    ultima = texto[:AM.corte_referencias(texto)].rstrip().rsplit("\n", 1)[-1]
    assert " ".join(ultima.split()[-4:]) in " ".join(_visible(modal["html"]).split())
    assert modal["resaltado_omitido"] is None


def test_la_celda_tampoco_muestra_el_bloque(texto, item) -> None:
    d = _datos(texto, item)
    d["respuestas"] = {"mutual|google_ai_mode": [
        {**d["respuesta_por_id"][RID], "menciones": []}]}
    c = _cliente(StoreContado(d, V10))
    h = c.get("/api/marca/mutual/superficie/google_ai_mode").json()["respuestas"][0]["html"]
    assert not _fuentes_al_final(h)


def test_con_v9_el_bloque_se_muestra_porque_cuenta(texto, item) -> None:
    """Con v9 el matcher cuenta lo que nombra el bloque: ocultarlo dejaría
    menciones sin texto donde resaltarlas."""
    c = _cliente(StoreContado(_datos(texto, item), V9))
    h = c.get("/api/marca/mutual/respuestas", params={
        "plataforma": "google_ai_mode", "pregunta": "1.1"}).json()["respuestas"][0]["html"]
    assert _fuentes_al_final(h)


def test_otra_plataforma_no_corta_su_texto(texto, item, jer) -> None:
    lector, _ = _lector(texto, item, V10, jer)
    assert lector.corte("chatgpt", texto) is None
    assert lector.corte("google_ai_mode", texto) == AM.corte_referencias(texto)
    h = render(texto)
    assert _fuentes_al_final(h)


def test_sin_bloque_no_se_corta_nada(texto, item, jer) -> None:
    lector, _ = _lector(texto, item, V10, jer)
    sin = texto[:AM.corte_referencias(texto)]
    assert lector.corte("google_ai_mode", sin) is None


def test_una_mencion_que_no_se_resalta_no_devuelve_el_bloque(
        texto, item, jer, menciones_v10) -> None:
    """La segunda pasada del render (sin las menciones infieles) también
    corta el bloque de fuentes."""
    buena = menciones_v10[FICHA]
    mala = {**buena, "mencion": "Otra cosa", "pos_char": 1}
    lector, _ = _lector(texto, item, V10, jer)
    d = _respuesta({"response_id": RID, "answer_text": texto,
                    "menciones": [buena, mala]},
                   lector.encabezados("google_ai_mode", RID, texto),
                   lector.corte("google_ai_mode", texto))
    assert d["resaltado_omitido"] is not None
    assert not _fuentes_al_final(d["html"])
