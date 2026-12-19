"""La vista previa de cada rubro al compartirse: `/rubro/<id>` (`og_rubro.py`).

Qué se exige:

* **Un rubro publicado** responde el panel con su `og:title` («<Rubro> · <nombre
  del panel>»), su `og:url` (`<origen>/rubro/<id>`), y una descripción FIJA:
  «¿Qué marcas de <rubro> recomiendan las IA en Chile? Míralo en Según la IA.».
* **La descripción no depende de los datos**: ni nombra una marca ni lleva una
  cifra, y es la misma con cualquier ranking, con el almacén vacío o roto.
* **Un rubro no publicado o inexistente** responde exactamente lo mismo que
  una ruta desconocida, sin su nombre. Fuera del sitio público, tampoco existe.
* **Todo se escapa**: un valor con comillas o `<` no rompe la etiqueta.
* La imagen sigue siendo la del panel.
"""
from __future__ import annotations

import html
import re

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel import nombre as nombre_mod
from segunlaia.api.panel import og_rubro
from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.panel.datos_panel import _fila

PUBLICADOS = ("aerolineas", "banca", "ecommerce")
NO_PUBLICADO = "construccion"
RARO = 'Aero "Sur" <b>&'


def _vis():
    return {"puntajes": [
        # Aerolíneas: LATAM lidera en visibilidad; SKY en recomendación. La
        # oculta tiene el puntaje más alto guardado, pero ninguna respuesta la
        # nombró en ninguna dimensión.
        _fila("latam", "LATAM", "aerolineas", 80.0, 80.0, 100.0, 1, 4),
        _fila("sky", "SKY", "aerolineas", 60.0, 60.0, 100.0, 2, 4),
        _fila("jetsmart", "JetSMART", "aerolineas", 40.0, 40.0, 100.0, 3, 4),
        _fila("fantasma", "Fantasma", "aerolineas", 99.0, 99.0, 100.0, 4, 4),
        # Banca: empate en el 1º de visibilidad; recomendación sin empate.
        _fila("b1", "Banco Uno", "banca", 50.0, 50.0, 100.0, 1, 2),
        _fila("b2", "Banco Dos", "banca", 50.0, 50.0, 100.0, 1, 2),
        # Comercio electrónico: el mismo líder en las dos, con nombre raro.
        _fila("raro", RARO, "ecommerce", 70.0, 70.0, 100.0, 1, 2),
        _fila("e2", "Tienda Dos", "ecommerce", 30.0, 30.0, 100.0, 2, 2),
        # No publicado.
        _fila("k1", "Constructora Secreta", NO_PUBLICADO, 80.0, 80.0, 100.0, 1, 1),
        # Alimentos: no se publica por su cuenta.
        _fila("al1", "Alimentos Uno", "alimentos", 50.0, 50.0, 100.0, 1, 1),
    ], "sin_menciones": [["aerolineas", "fantasma"]]}


def _otra(puntajes: dict):
    d = _vis()
    for f in d["puntajes"]:
        f["puntaje"] = puntajes.get(f["brand_id"], f["puntaje"])
    return d


def _rec():
    return _otra({"latam": 20.0, "sky": 45.0, "jetsmart": 10.0,
                  "b1": 30.0, "b2": 10.0, "raro": 60.0, "e2": 5.0})


def _app(*, rec=None, publica=True, listadas=PUBLICADOS):
    return create_panel_app(
        PanelStoreEstatico(_vis(), categorias_listadas=listadas),
        store_confiabilidad=PanelStoreEstatico(_vis(), categorias_listadas=listadas),
        store_recomendacion=PanelStoreEstatico(rec or _rec(), categorias_listadas=listadas),
        logos=CatalogoLogos(), servir_front=True, portada_publica=publica,
        token_verifier=lambda _t: {"email": "x@ejemplo.org", "email_verified": True})


def _get(app, ruta, accept="text/html"):
    return TestClient(app).get(ruta, headers={"Host": "segunlaia.mi-dominio.example",
                                              "Accept": accept})


def _meta(pagina: str, clave: str) -> str:
    m = re.search(rf'<meta (?:property|name)="{re.escape(clave)}" content="([^"]*)">', pagina)
    assert m, f"falta {clave}"
    return html.unescape(m.group(1))


def test_un_rubro_publicado_trae_titulo_descripcion_y_url() -> None:
    r = _get(_app(), "/rubro/aerolineas")
    assert r.status_code == 200
    p = r.text
    assert _meta(p, "og:title") == f"Aerolíneas · {nombre_mod.NOMBRE_DEL_PANEL}"
    assert _meta(p, "og:description") == (
        "¿Qué marcas de aerolíneas recomiendan las IA en Chile? "
        "Míralo en Según la IA.")
    assert _meta(p, "og:url") == "https://segunlaia.mi-dominio.example/rubro/aerolineas"
    assert _meta(p, "twitter:title") == _meta(p, "og:title")
    assert _meta(p, "twitter:description") == _meta(p, "og:description")
    assert _meta(p, "description") == _meta(p, "og:description")
    assert _meta(p, "og:image") == "https://segunlaia.mi-dominio.example/static/og-panel.png"
    assert "/static/app.js" in p, "es el panel"


def _descripciones(app) -> dict[str, str]:
    return {cid: _meta(_get(app, f"/rubro/{cid}").text, "og:description")
            for cid in PUBLICADOS}


def test_la_descripcion_no_nombra_marcas_ni_lleva_cifras() -> None:
    marcas = ("LATAM", "SKY", "JetSMART", "Fantasma", "Banco Uno", "Banco Dos",
              "Tienda Dos", "Alimentos Uno")
    for cid, d in _descripciones(_app()).items():
        assert not any(m.lower() in d.lower() for m in marcas + (RARO,)), (cid, d)
        assert not re.search(r"\d", d), (cid, d)
        assert "lidera" not in d and "encabeza" not in d, (cid, d)


def test_la_descripcion_es_la_misma_con_cualquier_ranking() -> None:
    otra = _rec()
    for f in otra["puntajes"]:
        f["puntaje"] = 100.0 - f["puntaje"]
    base = _descripciones(_app())
    assert _descripciones(_app(rec=otra)) == base
    # Y con los almacenes vacíos: la página sale igual, con la misma frase.
    vacio = create_panel_app(
        PanelStoreEstatico({"puntajes": []}, categorias_listadas=PUBLICADOS),
        store_confiabilidad=PanelStoreEstatico({"puntajes": []}, categorias_listadas=PUBLICADOS),
        store_recomendacion=PanelStoreEstatico({"puntajes": []}, categorias_listadas=PUBLICADOS),
        logos=CatalogoLogos(), servir_front=True, portada_publica=True,
        token_verifier=lambda _t: {"email": "x@ejemplo.org", "email_verified": True})
    assert _descripciones(vacio) == base


def test_la_ruta_no_consulta_el_ranking(monkeypatch) -> None:
    def explota(self):
        raise AssertionError("la vista previa consultó el ranking")
    app = _app()
    monkeypatch.setattr(PanelStoreEstatico, "ranking", explota)
    assert _get(app, "/rubro/aerolineas").status_code == 200


def test_el_escape_de_la_descripcion_y_del_titulo() -> None:
    pagina = _get(_app(), "/rubro/aerolineas").text
    crudo = og_rubro.con_etiquetas(
        pagina, titulo_og=f"T {RARO}", descripcion_og=f"D {RARO}",
        url_og="https://x.cl/rubro/a")
    assert RARO not in crudo, "el valor entró sin escapar"
    assert html.escape(RARO, quote=True) in crudo
    assert _meta(crudo, "og:description") == f"D {RARO}"
    assert _meta(crudo, "twitter:title") == f"T {RARO}"


@pytest.mark.parametrize("cid", [NO_PUBLICADO, "no-existe"])
@pytest.mark.parametrize("accept", ["text/html", "*/*"])
def test_no_publicado_o_inexistente_responde_como_una_ruta_desconocida(cid, accept) -> None:
    app = _app()
    r = _get(app, f"/rubro/{cid}", accept)
    desconocida = _get(app, "/no-es-una-ruta-del-panel", accept)
    assert r.status_code == desconocida.status_code == 404
    assert r.content == desconocida.content
    assert r.headers.get("content-type") == desconocida.headers.get("content-type")
    assert "Construcci" not in r.text and "Constructora" not in r.text


def test_fuera_del_sitio_publico_no_existe() -> None:
    assert _get(_app(publica=False), "/rubro/aerolineas").status_code == 404


def test_sin_lista_de_publicados_no_existe() -> None:
    assert _get(_app(listadas=None), "/rubro/aerolineas").status_code == 404


def test_el_panel_de_siempre_no_cambia() -> None:
    p = _get(_app(), "/panel").text
    assert _meta(p, "og:url") == "https://segunlaia.mi-dominio.example/panel"
    assert "twitter:title" not in p


# ── La frase ───────────────────────────────────────────────────────────────

def test_la_frase_es_la_aprobada() -> None:
    assert og_rubro.descripcion("clínicas y prestadores de salud", "Según la IA") == (
        "¿Qué marcas de clínicas y prestadores de salud recomiendan las IA en "
        "Chile? Míralo en Según la IA.")


def test_la_frase_solo_depende_de_los_dos_nombres() -> None:
    import inspect
    assert list(inspect.signature(og_rubro.descripcion).parameters) == [
        "nombre_rubro", "nombre_panel"]


# ── El rubro a mitad de frase ──────────────────────────────────────────────

#: La forma revisada de CADA rubro del catálogo (publicado o no). Un rubro
#: nuevo pone esto en rojo hasta que alguien mire cómo se lee y lo agregue
#: (y, si la regla por omisión no sirve, una excepción en `og_rubro.EN_FRASE`).
REVISADOS = {
    "acuicultura": "acuicultura y salmonicultura",
    "aerolineas": "aerolíneas",
    "afp": "AFP",
    "agencias-marketing": "agencias de comunicaciones y marketing",
    "alimentos": "alimentos",
    "automotriz": "automotriz",
    "banca": "bancos",
    "bebidas-cervezas": "bebidas y cervezas",
    "cajas-compensacion": "cajas de compensación",
    "carnes-avicola": "carnes y avícola",
    "casinos-entretencion": "casinos y entretención",
    "centros-comerciales": "centros comerciales",
    "clinicas": "clínicas y prestadores de salud",
    "clubes-futbol": "clubes de fútbol",
    "colegios": "colegios",
    "combustibles-gas": "combustibles y gas",
    "comida-rapida": "comida rápida y restaurantes",
    "construccion": "construcción",
    "consultoras-auditoras": "consultoras y auditoras",
    "courier-logistica": "courier y logística",
    "delivery": "apps de delivery",
    "deportes-calzado": "deportes y calzado",
    "distribucion-electrica": "distribuidoras eléctricas",
    "ecommerce": "comercio electrónico",
    "educacion-tecnica": "educación técnica",
    "energia-electrica": "energía eléctrica",
    "estaciones-servicio": "estaciones de servicio",
    "estudios-abogados": "estudios de abogados",
    "farmaceuticas": "farmacéuticas",
    "farmacias": "farmacias",
    "fintech": "fintech",
    "fintech-pagos": "fintech y medios de pago",
    "forestal-celulosa": "empresas forestales y de celulosa",
    "gas": "distribuidoras de gas",
    "generacion-electrica": "generadoras eléctricas",
    "gestion-inversiones": "gestión de inversiones",
    "gimnasios": "gimnasios",
    "gremios-asociaciones": "gremios y asociaciones",
    "grupos-holdings": "grupos o holdings",
    "hoteles-turismo": "hoteles y turismo",
    "inmobiliarias": "inmobiliarias",
    "isapres": "isapres",
    "lacteos": "lácteos",
    "medios-pago": "medios de pago",
    "mejoramiento-hogar": "mejoramiento del hogar",
    "mineria": "empresas mineras",
    "moda-vestuario": "moda y vestuario",
    "movilidad-apps": "apps de movilidad",
    "mutuales-seguridad": "mutuales de seguridad",
    "navieras": "navieras",
    "prensa": "prensa y medios digitales",
    "radios": "radios",
    "sanitarias": "empresas sanitarias",
    "seguros": "seguros",
    "supermercados": "supermercados",
    "tecnologia-software": "tecnología y software",
    "telecomunicaciones": "telecomunicaciones",
    "television": "televisión",
    "tiendas-departamento": "tiendas por departamento",
    "transmision-electrica": "transmisoras eléctricas",
    "transporte-pasajeros": "transporte de pasajeros",
    "universidades": "universidades",
    "vinos": "vinos",
}


def _catalogo() -> dict[str, str]:
    from segunlaia.api.panel import vocabulario
    ids = set(vocabulario._categorias())
    return {i: vocabulario.nombre_de_categoria(i) for i in ids}


def test_el_catalogo_se_lee_entero() -> None:
    assert len(_catalogo()) >= 60, "sin el YAML de categorías esto no mira nada"


def test_cada_rubro_del_catalogo_tiene_su_forma_en_frase_revisada() -> None:
    catalogo = _catalogo()
    sin_revisar = sorted(set(catalogo) - set(REVISADOS))
    assert not sin_revisar, (
        f"Rubros sin forma a mitad de frase revisada: {sin_revisar}. Mira cómo "
        "se leen en «¿Qué marcas de … recomiendan las IA en Chile?» y agrégalos a REVISADOS "
        "(con una excepción en og_rubro.EN_FRASE si la inicial en minúscula "
        "no sirve).")
    distintos = {i: (og_rubro.en_frase(i, n), REVISADOS[i])
                 for i, n in catalogo.items() if og_rubro.en_frase(i, n) != REVISADOS[i]}
    assert not distintos, distintos


def test_todos_los_publicados_estan_revisados() -> None:
    from segunlaia.api.panel import store
    assert set(store.CATEGORIAS_LISTADAS) <= set(REVISADOS)


def test_las_excepciones_son_de_rubros_que_existen() -> None:
    assert set(og_rubro.EN_FRASE) <= set(_catalogo())


def test_sin_excepcion_una_sigla_no_se_baja() -> None:
    assert og_rubro.en_frase("otro", "AFP") == "AFP"
    assert og_rubro.en_frase("otro", "Grupos o Holdings") == "Grupos o Holdings"
    assert og_rubro.en_frase("otro", "Clínicas y prestadores de salud") == "clínicas y prestadores de salud"


def test_el_titulo_conserva_la_mayuscula() -> None:
    p = _get(_app(), "/rubro/aerolineas").text
    assert _meta(p, "og:title").startswith("Aerolíneas · ")
