"""`alias-v10`: Google AI Mode sin el bloque de fuentes y con las tarjetas de
lugar atribuidas por el dominio de su link «Sitio web» (`ai_mode.py`).

Fixture: `tests/fixtures/api/google_ai_mode/tarjetas_de_lugar_clinicas.ejemplo.json`,
un `raw_item` de ejemplo escrito a mano para una respuesta 1.1 de clínicas
(cuatro tarjetas de lugar sin título, tres con «Sitio web», y bloque de
fuentes). Su `reconstructed_markdown` hace de `answer_text`.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from segunlaia.config import DATA_DIR, load_alpha_brands
from segunlaia.scoring import ai_mode as AM
from segunlaia.scoring import menciones as MEN

RAIZ = Path(__file__).resolve().parents[1]
ITEM = RAIZ / "fixtures" / "api" / "google_ai_mode" / "tarjetas_de_lugar_clinicas.ejemplo.json"
RID = "127f2e8cbd18563637c82bec05bb0aa5ffa2bb9633d6de00b42767f143ea610b"  # sha256 de «ejemplo-clinicas-1»
#: Las tres tarjetas con «Sitio web» del ejemplo, en orden.
ESPERADAS = ["clinica-alemana", "clinica-las-condes", "clinica-u-de-los-andes"]


@pytest.fixture(scope="module")
def marcas():
    return load_alpha_brands(DATA_DIR / "brands.alpha.yaml")


@pytest.fixture(scope="module")
def v9(marcas):
    return MEN.MatcherAlias(marcas, "alias-v9")


@pytest.fixture(scope="module")
def v10(marcas):
    return MEN.MatcherAlias(marcas, "alias-v10")


@pytest.fixture(scope="module")
def item():
    return json.loads(ITEM.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def texto(item):
    return item["reconstructed_markdown"].strip()


def con_catalogo(monkeypatch, marcas, dominios):
    """`alias-v10` con otro catálogo: el constructor no lo recibe, así que se
    reemplaza la copia del árbol y su huella fijada."""
    monkeypatch.setattr(AM, "cargar_dominios", lambda *a, **k: dict(dominios))
    monkeypatch.setattr(MEN, "DOMINIOS_DE_ALIAS_V10",
                        AM.huella_dominios(dominios))
    return MEN.MatcherAlias(marcas, "alias-v10")


def _menciones(m, texto, raw_item, plataforma="google_ai_mode", sources=None):
    kw = {"raw_item": raw_item} if m.config.ai_mode_fuentes else {}
    return {x.brand_id: x for x in m.menciones(
        RID, "alpha-v1-20260919", texto, plataforma=plataforma,
        sources=sources or [], categoria_id="clinicas", **kw)}


# -- rótulo -----------------------------------------------------------------

def test_alias_v10_es_v9_mas_la_regla_de_ai_mode():
    v9, v10 = MEN.CONFIGS["alias-v9"], MEN.CONFIGS["alias-v10"]
    assert v10.ai_mode_fuentes and not v9.ai_mode_fuentes
    import dataclasses
    assert dataclasses.replace(v10, ai_mode_fuentes=False) == v9
    assert MEN.MATCHER_VERSION == "alias-v10"


def test_el_pin_nuevo_se_distingue_del_publicado(v9, v10):
    assert v10.matcher_version != v9.matcher_version
    assert MEN.rotulo_de_version(v10.matcher_version) == "alias-v10"
    assert v10.universo_version == v9.universo_version


def test_rotulo_experimental_lleva_el_token_aimode():
    c = MEN.ConfigMatcher(r1_refinada=True, ai_mode_fuentes=True)
    v = MEN.version_de_config(c)
    assert v == "exp:r1refinada+aimode"
    assert MEN.config_de_version(v) == c


def test_la_regla_y_el_catalogo_que_definen_v10_estan_fijados():
    assert AM.VERSION == MEN.AI_MODE_VERSION_DE_ALIAS_V10 == "ai-mode-v1"
    assert (AM.huella_dominios(AM.cargar_dominios())
            == MEN.DOMINIOS_DE_ALIAS_V10)


def test_v10_levanta_si_el_catalogo_no_es_el_fijado(marcas, monkeypatch):
    monkeypatch.setattr(AM, "cargar_dominios",
                        lambda *a, **k: {"enjoy": "enjoy.cl"})
    with pytest.raises(ValueError, match="dom-"):
        MEN.MatcherAlias(marcas, "alias-v10")


# -- bloque de fuentes --------------------------------------------------------

def test_la_fixture_tiene_la_forma_del_crudo(item, texto):
    assert set(item) >= {"text_blocks", "references", "reconstructed_markdown"}
    assert texto.count(AM.ENCABEZADO_REFERENCIAS) == 1
    enlaces = AM.enlaces_de_tarjetas(item)
    assert len(enlaces) == 4 and enlaces[-1] is None


def test_el_bloque_de_fuentes_no_produce_menciones(v9, v10, item, texto):
    corte = AM.corte_referencias(texto)
    antes = _menciones(v9, texto, item)
    despues = _menciones(v10, texto, item)
    # control: con v9 hay marcas cuya primera aparición está en las fuentes
    solo_fuentes = {b for b, m in antes.items() if m.pos_char - 1 > corte}
    assert {"hospital-clinico-uchile", "clinica-alemana"} <= solo_fuentes
    assert all(m.pos_char - 1 < corte for m in despues.values())
    # sin tarjeta, las que solo estaban en las fuentes desaparecen; las de
    # tarjeta vuelven por la tarjeta (`test_la_tarjeta_adelanta…`)
    assert {"hospital-clinico-uchile", "universidad-de-chile"} <= solo_fuentes
    assert not {"hospital-clinico-uchile", "universidad-de-chile"} & set(despues)
    assert not solo_fuentes & set(_menciones(v10, texto, None))


def test_ninguna_aparicion_de_v10_cae_en_las_fuentes(v10, item, texto):
    corte = AM.corte_referencias(texto)
    ap = v10.apariciones(texto, plataforma="google_ai_mode", sources=[],
                         categoria_id="clinicas", raw_item=item)
    assert ap and all(fin <= corte for xs in ap.values() for _, fin in xs)


def test_bloque_referencias_va_del_encabezado_al_final():
    t = "Cuerpo.\n### References\n[0] [Enjoy](https://enjoy.cl) — x"
    assert AM.bloque_referencias(t) == [(7, len(t), "referencias")]
    assert AM.bloque_referencias("sin fuentes") == []
    assert AM.bloque_referencias(None) == []


def test_pos_char_de_lo_anterior_al_bloque_no_se_mueve(v9, v10, item, texto):
    """Sin crudo (no hay tarjetas) v10 es v9 recortada al cuerpo: misma
    posición, misma forma y `veces` sin las apariciones de las fuentes."""
    corte = AM.corte_referencias(texto)
    antes = _menciones(v9, texto, item)
    despues = _menciones(v10, texto, None)
    cuerpo = {b: m for b, m in antes.items() if m.pos_char - 1 < corte}
    assert cuerpo and set(despues) == set(cuerpo)
    for b, m in despues.items():
        assert (m.pos_char, m.mencion) == (cuerpo[b].pos_char, cuerpo[b].mencion)
        assert 1 <= m.veces <= cuerpo[b].veces
    assert any(m.veces < cuerpo[b].veces for b, m in despues.items())


def test_el_largo_y_el_texto_no_cambian(v10, item, texto):
    for m in _menciones(v10, texto, item).values():
        i = m.pos_char - 1
        assert texto[i:i + len(m.mencion)] == m.mencion


# -- tarjetas -------------------------------------------------------------------

def test_tarjeta_con_clinicauandes_da_mencion_de_la_u_de_los_andes(
        v9, v10, item, texto):
    assert "clinica-u-de-los-andes" not in _menciones(v9, texto, item)
    m = _menciones(v10, texto, item)["clinica-u-de-los-andes"]
    assert m.mencion == "Sitio web"
    i = m.pos_char - 1
    assert texto[i:i + 9] == "Sitio web"
    linea = texto[texto.rfind("\n", 0, i) + 1:texto.find("\n", i)]
    assert "Ubicada en Las Condes" in linea
    assert m.veces == 1 and m.dudosa_por is None and m.metodo == "alias"


def test_las_tarjetas_con_link_se_atribuyen_en_orden(v10, item, texto):
    ms = _menciones(v10, texto, item)
    tarjetas = AM.tarjetas(texto, item)
    assert len(tarjetas) == len(ESPERADAS)
    for t, b in zip(tarjetas, ESPERADAS):
        assert ms[b].pos_char - 1 <= t.ini
    pos = [ms[b].pos_char for b in ESPERADAS]
    assert pos == sorted(pos)


def test_la_tarjeta_adelanta_la_primera_aparicion(v9, v10, item, texto):
    """Clínica Alemana está en las fuentes con v9; con v10 su primera
    aparición es su tarjeta, la primera de la respuesta."""
    t0 = AM.tarjetas(texto, item)[0]
    m = _menciones(v10, texto, item)["clinica-alemana"]
    assert m.pos_char == t0.ini + 1


def test_las_apariciones_incluyen_la_tarjeta(v10, item, texto):
    ap = v10.apariciones(texto, plataforma="google_ai_mode", sources=[],
                         categoria_id="clinicas", raw_item=item)
    t = AM.tarjetas(texto, item)[ESPERADAS.index("clinica-u-de-los-andes")]
    assert (t.ini, t.fin) in ap["clinica-u-de-los-andes"]


def test_tarjetas_desalineadas_no_atribuyen_nada(item, texto):
    sin_una = json.loads(json.dumps(item))
    sin_una["text_blocks"] = [b for b in sin_una["text_blocks"]
                              if "clinicauandes" not in json.dumps(b)]
    assert AM.tarjetas(texto, sin_una) == []
    assert AM.tarjetas(texto, None) == []


def test_tarjeta_sin_sitio_web_se_salta_sin_desalinear():
    texto = ("Intro\n\nLlamar[Cómo llegar](https://g.co/a)Descripción A.\n\n"
             "Llamar[Cómo llegar](https://g.co/b)[Sitio web](https://www.google.com/goto?url=x)Descripción B.\n")
    raw = {"text_blocks": [
        {"snippet": "Intro"},
        {"snippet": "LlamarCómo llegarDescripción A.",
         "snippet_links": [{"text": "Cómo llegar", "link": "https://g.co/a"}]},
        {"type": "list", "list": [
            {"snippet": "LlamarCómo llegarSitio webDescripción B.",
             "snippet_links": [{"text": "Sitio web", "link": "https://www.enjoy.cl/"}]}]},
    ]}
    ts = AM.tarjetas(texto, json.dumps(raw))
    assert [(texto[t.ini:t.fin], t.enlace) for t in ts] == [
        ("Sitio web", "https://www.enjoy.cl/")]


def test_sin_crudo_explicito_levanta_en_ai_mode(v10, texto):
    with pytest.raises(ValueError, match="raw_item"):
        v10.menciones(RID, "r", texto, plataforma="google_ai_mode",
                      sources=[], categoria_id="clinicas")


def test_tarjeta_fuera_del_universo_no_da_fila(marcas, item, texto,
                                              monkeypatch):
    m = con_catalogo(monkeypatch, marcas, {"clinica-u-de-los-andes": "otra.cl"})
    assert "clinica-u-de-los-andes" not in _menciones(m, texto, item)
    m = con_catalogo(monkeypatch, marcas, {"no-existe": "clinicauandes.cl"})
    assert "no-existe" not in _menciones(m, texto, item)


def test_la_tarjeta_quita_la_duda(marcas, monkeypatch):
    """Una tarjeta atribuida por dominio no es equívoca: si la marca además
    aparece en el texto como dudosa (regla 9: «Universidad Católica» suelta
    junto a la PUCV), la fila deja de serlo y la tarjeta suma una vez."""
    m = con_catalogo(monkeypatch, marcas, {"uc": "uc.cl"})
    texto = ("La Pontificia Universidad Católica de Valparaíso y la "
             "Universidad Católica.\n\n"
             "Llamar[Cómo llegar](https://g.co/a)[Sitio web](https://www.google.com/goto?url=x)Campus.\n")
    raw = {"text_blocks": [{"snippet": "La Pontificia…"}, {
        "snippet": "LlamarCómo llegarSitio webCampus.",
        "snippet_links": [{"text": "Sitio web", "link": "https://www.uc.cl/"}]}]}
    kw = dict(plataforma="google_ai_mode", sources=[], categoria_id=None)
    sin = {x.brand_id: x for x in m.menciones("r", "r", texto, raw_item=None, **kw)}
    con = {x.brand_id: x for x in m.menciones("r", "r", texto, raw_item=raw, **kw)}
    assert sin["uc"].dudosa_por == "pucv" and sin["uc"].dudosa_tipo
    assert con["uc"].dudosa_por is None and con["uc"].dudosa_tipo is None
    assert con["uc"].veces == sin["uc"].veces + 1
    assert con["uc"].pos_char == sin["uc"].pos_char


# -- las demás plataformas (capturas reales de septiembre) ----------------------



# -- catálogo de dominios --------------------------------------------------------

@pytest.fixture(scope="module")
def catalogo():
    return AM.CatalogoDominios(AM.cargar_dominios())


@pytest.mark.parametrize("url,marca,regla", [
    ("http://www.clinicauandes.cl/", "clinica-u-de-los-andes", "exacta"),
    ("https://www.enjoy.cl/santiago", "enjoy", "exacta"),
    ("http://mundodreams.com/", "dreams", "exacta"),
    ("https://www.mallplaza.com/cl", "mallplaza", "otro_sufijo"),
    ("https://monticello.dreams.cl/", "monticello", "subdominio"),
    ("https://www.bice.cl/", None, "ambigua"),
    ("https://cumbreslastarria.com/", None, "sin_catalogo"),
    ("https://www.araucoquilicura.cl/", None, "sin_catalogo"),
    ("https://santiago.kidzania.com/", None, "sin_catalogo"),
    ("", None, "sin_catalogo"),
])
def test_regla_del_catalogo_sobre_links_reales(catalogo, url, marca, regla):
    assert catalogo.regla(url) == (marca, regla)


def test_gana_el_dominio_mas_largo():
    c = AM.CatalogoDominios({"madre": "dreams.cl", "hija": "monticello.dreams.cl"})
    assert c.regla("https://monticello.dreams.cl/x") == ("hija", "exacta")
    assert c.regla("https://otro.dreams.cl/") == ("madre", "exacta")


def test_la_regla_exacta_no_confunde_sufijos_de_texto():
    c = AM.CatalogoDominios({"plaza": "plaza.cl"})
    assert c.regla("https://mallplaza.cl/") == (None, "sin_catalogo")


def test_dominio_registrable_con_segundo_nivel_generico():
    assert AM.dominio_registrable("tienda.empresa.com.br") == "empresa.com.br"
    assert AM.dominio_registrable("monticello.dreams.cl") == "dreams.cl"
    assert AM.dominio_registrable("cambridgecollege.edu") == "cambridgecollege.edu"
    assert AM.subetiquetas("a.b.empresa.com.br") == ["a", "b"]
    assert AM.subetiquetas("empresa.cl") == []
    c = AM.CatalogoDominios({"x": "empresa.com.br"})
    assert c.regla("https://empresa.cl/") == ("x", "otro_sufijo")


def test_ambigua_no_pasa_a_la_regla_siguiente():
    c = AM.CatalogoDominios({"a": "dreams.cl", "b": "dreams.com",
                             "c": "monticello.cl"})
    assert c.regla("https://dreams.net/") == (None, "ambigua")
    c = AM.CatalogoDominios({"a": "monticello.cl", "b": "monticello.com"})
    assert c.regla("https://monticello.dreams.net/") == (None, "ambigua")


# -- re-juicio P6: las apariciones de la tarjeta se marcan ------------------------

def _fila_p6(m, texto, item):
    ms = [{"brand_id": x.brand_id, "mencion": x.mencion, "pos_char": x.pos_char,
           "veces": x.veces, "origen": "matcher", "mencion_id": x.mencion_id}
          for x in m.menciones(RID, "run", texto, plataforma="google_ai_mode",
                               sources=[], categoria_id="clinicas",
                               raw_item=item)]
    return {"response_id": RID, "platform": "google_ai_mode",
            "category_id": "clinicas", "reactivo_id": "1.3",
            "answer_text": texto, "menciones": ms}


def test_rejuicio_arma_la_tarjeta_con_el_crudo(v10, item, texto):
    from segunlaia.scoring import rejuicio_p6 as R
    a = R.armar([_fila_p6(v10, texto, item)], {}, v10, {}, "run",
                v10.matcher_version, {RID: json.dumps(item)})
    assert not a.no_cuadran and len(a.casos) == 1
    uandes = next(x for x in a.casos[0].menciones
                  if x.brand_id == "clinica-u-de-los-andes")
    assert [texto[i:j] for i, j in uandes.apariciones] == ["Sitio web"]


def test_rejuicio_sin_el_crudo_no_cuadra(v10, item, texto):
    from segunlaia.scoring import rejuicio_p6 as R
    a = R.armar([_fila_p6(v10, texto, item)], {}, v10, {}, "run",
                v10.matcher_version)
    assert [x["response_id"] for x in a.no_cuadran] == [RID]


# -- casos de borde (arnés de mutación) ---------------------------------------------

def test_un_encabezado_references_en_otra_plataforma_no_se_enmascara(v9, v10):
    t = "Respuesta.\n### References\nCompro en Jumbo."
    for plat in ("chatgpt", "perplexity", "gemini", "claude", "copilot"):
        a = v9.menciones("r", "r", t, plataforma=plat, sources=[])
        b = v10.menciones("r", "r", t, plataforma=plat, sources=[])
        assert [m.brand_id for m in a] == [m.brand_id for m in b] == ["jumbo"]


def test_una_config_solo_con_la_regla_11_enmascara_las_fuentes(marcas):
    m = MEN.MatcherAlias(marcas, "exp:r1refinada+aimode")
    t = "Respuesta.\n### References\nCompro en Jumbo."
    assert m.menciones("r", "r", t, plataforma="google_ai_mode", sources=[],
                       raw_item=None) == []


def test_tarjeta_con_link_en_el_texto_y_sin_link_en_el_crudo_desalinea():
    texto = ("Llamar[Cómo llegar](https://g.co/a)[Sitio web](https://g.co/x)A.\n"
             "Llamar[Cómo llegar](https://g.co/b)[Sitio web](https://g.co/y)B.\n")
    raw = {"text_blocks": [
        {"snippet": "LlamarCómo llegarSitio webA.", "snippet_links": [
            {"text": "Sitio web", "link": "https://www.enjoy.cl/"}]},
        {"snippet": "LlamarCómo llegarSitio webB.", "snippet_links": [
            {"text": "Cómo llegar", "link": "https://g.co/b"}]}]}
    assert AM.tarjetas(texto, raw) == []


def test_una_tarjeta_dentro_de_las_fuentes_no_cuenta():
    texto = ("Cuerpo.\n### References\n"
             "Llamar[Cómo llegar](https://g.co/a)[Sitio web](https://g.co/x)A.\n")
    raw = {"text_blocks": [{"snippet": "Cuerpo."}]}
    assert AM.tarjetas(texto, raw) == []
    raw = {"text_blocks": [{"snippet": "LlamarCómo llegarSitio webA.",
                            "snippet_links": [{"text": "Sitio web",
                                               "link": "https://www.enjoy.cl/"}]}]}
    assert AM.tarjetas(texto, raw) == []


def test_segundo_nivel_generico_solo_bajo_codigo_de_pais():
    assert AM.dominio_registrable("tienda.co.com") == "co.com"


def test_el_host_va_sin_www():
    assert AM.host_de("https://www.enjoy.cl/santiago") == "enjoy.cl"
    assert AM.host_de("https://WWW.Enjoy.CL") == "enjoy.cl"


def test_el_catalogo_se_recorta_al_universo(marcas, item, texto, monkeypatch):
    """Un dominio compartido con una marca que no está en el universo no
    vuelve ambigua a la que sí está."""
    m = con_catalogo(monkeypatch, marcas, {
        "clinica-u-de-los-andes": "clinicauandes.cl",
        "no-existe": "clinicauandes.cl"})
    assert "clinica-u-de-los-andes" in _menciones(m, texto, item)
