"""Google AI Mode dibujada como la ve el usuario en Google (`vista_ai_mode`).

Lo que se exige, con una respuesta de forma real (`datos_ai_mode`):

* en pantalla no queda ni un marcador de cita (`[0]`, `0]`) ni una URL cruda
  de Google, ni las barras de escape del markdown;
* los bloques salen con su tipo: titulares, listas, tablas, negritas;
* cada cita es un chip con el medio de la primera fuente y «+N», que lleva
  a la URL final si se conoce y, si no, a la portada del dominio;
* cada lugar es una ficha con nombre, calificación, reseñas, tipo, estado,
  dirección y los enlaces que se pueden abrir (nunca un redirector, nunca
  una imagen de Google);
* el resaltado de la mención es el de la medición (`pos_char` sobre
  `answer_text`), entero o nada.
"""
from __future__ import annotations

import copy
import re

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel import vista_ai_mode as V
from segunlaia.api.panel import vistas
from segunlaia.api.panel.markdown import Resaltado
from tests.api.panel import datos_ai_mode as D


def _fuentes():
    return [{**vistas.fuente(s), "position": s["position"]} for s in D.FUENTES]


def _vista(resaltados=(), raw=None, fuentes=None):
    v = V.render(D.ANSWER, raw if raw is not None else D.raw_json(),
                 list(resaltados), _fuentes() if fuentes is None else fuentes)
    assert v is not None
    return v


def _texto(html: str) -> str:
    return re.sub(r"<[^>]+>", "", html)


def _sin_atributos(html: str) -> str:
    return re.sub(r'\s(?:href|title)="[^"]*"', "", html)


# ── Lo que no debe verse ──────────────────────────────────────────────────


def test_no_quedan_marcadores_de_cita_en_pantalla() -> None:
    texto = _texto(_vista().html)
    assert not re.search(r"\[\d+\]|\b\d\]", texto), texto


def test_no_quedan_urls_ni_barras_de_escape_en_el_texto() -> None:
    html = _vista().html
    texto = _texto(html)
    assert "http" not in texto and "google.com" not in texto
    assert "\\" not in texto
    # Ningún redirector de Google como destino de un enlace.
    assert "goto?url" not in html
    assert "google.com/search" not in html


def test_ninguna_imagen_de_google() -> None:
    html = _vista().html
    assert "<img" not in html
    for host in ("googleusercontent", "gstatic"):
        assert host not in html


def test_el_html_del_crudo_sale_escapado() -> None:
    raw = copy.deepcopy(D.RAW)
    raw["text_blocks"][1]["snippet"] = "1. <script>alert(1)</script>"
    html = _vista(raw=raw).html
    assert "<script>" not in html and "&lt;script&gt;" in html


# ── Bloques ───────────────────────────────────────────────────────────────


def test_los_titulares_salen_como_titulares() -> None:
    assert re.findall(r"<h4>(.*?)</h4>", _vista().html) == [
        "1. Principales Clínicas en la Región Metropolitana",
        "2. Costos de referencia"]


def test_las_palabras_destacadas_salen_en_negrita() -> None:
    assert ("<strong>las principales clínicas privadas del país se ordenan de "
            "esta forma breve:</strong>") in _vista().html


def test_la_tabla_sale_como_tabla_sin_escapes() -> None:
    html = _vista().html
    tabla = re.search(r"<table>(.*?)</table>", html).group(1)
    assert re.findall(r"<th>(.*?)</th>", tabla) == [
        "Clínica", "Copago (Referencial + IVA)"]
    assert "<td>Desde ~2,89%</td>" in tabla


def test_los_enlaces_del_texto_se_abren_solo_si_no_son_de_google() -> None:
    html = _vista().html
    assert '<a href="https://laudus.cl/contenidos/clinicas/"' in html
    assert ('<a href="https://www.superdesalud.gob.cl/" target="_blank" '
            'rel="noopener noreferrer">Superintendencia de Salud</a>') in html
    # El de QuePlan es un redirector y el de «planes de salud», una búsqueda
    # de Google: quedan como texto.
    assert re.search(r"comparativas en QuePlan o", html)
    assert "comparar planes de salud según" in html


def test_las_citas_escritas_en_el_texto_y_los_saltos_escapados_no_se_ven() -> None:
    raw = copy.deepcopy(D.RAW)
    raw["text_blocks"][1]["snippet"] = (
        "1. Principales Clínicas [2.2] de la Región\\nMetropolitana [1.13, 2.21]")
    html = _vista(raw=raw).html
    titular = re.search(r"<h4>(.*?)</h4>", html).group(1)
    assert titular == "1. Principales Clínicas de la Región Metropolitana"


def test_la_formula_sale_como_texto() -> None:
    # El navegador junta los espacios seguidos; acá también.
    assert "cobran un 2% a 3% anual" in re.sub(r"\s+", " ", _texto(_vista().html))


# ── Citas ────────────────────────────────────────────────────────────────


def _chips(html: str) -> list[tuple[str, str | None]]:
    out = []
    for m in re.finditer(r'<(a|span) class="aim-chip"([^>]*)>(.*?)</\1>', html):
        href = re.search(r'href="([^"]*)"', m.group(2))
        out.append((_texto(m.group(3)), href.group(1) if href else None))
    return out


def test_cada_bloque_citado_lleva_un_chip_con_el_medio_y_cuantas_mas() -> None:
    assert _chips(_vista().html) == [
        # Párrafo [0, 1, 2]: la 0 está pendiente → la portada de su dominio.
        ("Clínicas de Chile +2", "https://clinicasdechile.cl/"),
        # Alemana [1, 3]: la 1 era una URL directa.
        ("Meganoticias +1",
         "https://www.meganoticias.cl/nacional/ranking-clinicas.html"),
        # Dávila [2]: un redirector ya resuelto → su URL final.
        ("QuePlan.cl", "https://queplan.cl/blog/clinicas-de-chile"),
        ("Clínicas de Chile", "https://clinicasdechile.cl/"),
    ]


def test_sin_la_vista_de_fuentes_el_chip_usa_el_crudo() -> None:
    chips = _chips(_vista(fuentes=[]).html)
    # Enlace directo en el crudo: se usa tal cual.
    assert chips[1] == (
        "Meganoticias +1", "https://www.meganoticias.cl/nacional/ranking-clinicas.html")
    # Redirector sin resolver: la portada del dominio del ícono.
    assert chips[2] == ("QuePlan.cl", "https://queplan.cl/")


def test_un_chip_de_google_no_enlaza_a_google() -> None:
    raw = copy.deepcopy(D.RAW)
    raw["text_blocks"][0]["reference_indexes"] = [3]
    chip = _chips(_vista(raw=raw, fuentes=[]).html)[0]
    assert chip == ("Google", None)


# ── Lugares ──────────────────────────────────────────────────────────────


def _lugares(html: str) -> list[str]:
    return re.findall(r'<div class="aim-lugar">(.*?)</div>', html)


def test_cada_lugar_es_una_ficha_con_sus_datos() -> None:
    alemana, davila = _lugares(_vista().html)
    t = _texto(alemana)
    for dato in (D.ALEMANA, "3,8", "(1.000 reseñas)", "Centro médico",
                 "Abierto", "Av. Manquehue Nte. 1410",
                 "Una de las clínicas privadas más antiguas"):
        assert dato in t, dato
    assert "(6.200 reseñas)" in _texto(davila) and "Cerrado" in _texto(davila)
    assert "(y urgencias)" in _texto(davila)


def test_la_ficha_ofrece_como_llegar_y_el_sitio_solo_si_es_directo() -> None:
    alemana, davila = _lugares(_vista().html)
    botones = lambda h: re.findall(  # noqa: E731
        r'<a href="([^"]*)"[^>]*>(Cómo llegar|Sitio web)</a>', h)
    assert botones(alemana) == [
        (D.MAPS_1.replace("&", "&amp;"), "Cómo llegar"),
        ("https://www.clinicaalemana.cl/", "Sitio web")]
    # El «Sitio web» de Dávila es un redirector de Google: no se ofrece.
    assert botones(davila) == [(D.MAPS_2.replace("&", "&amp;"), "Cómo llegar")]


# ── Resaltado ────────────────────────────────────────────────────────────


def _marcas(html: str) -> list[str]:
    # En la ruta de respuestas el `<mark>` lleva además la clase de la
    # mención (`mencion-<clase>`) y su `title` (`clase_de_mencion`).
    return [_texto(x) for x in re.findall(
        r'<mark class="mencion(?: mencion-[a-z-]+)?"[^>]*>(.*?)</mark>', html)]


def test_la_mencion_en_el_nombre_del_lugar_se_resalta_entera() -> None:
    v = _vista([Resaltado(D.pos(D.ALEMANA), len(D.ALEMANA))])
    assert v.no_puestos == []
    assert _marcas(v.html) == [D.ALEMANA]
    nombre = re.search(r'<p class="aim-lugar-nombre">(.*?)</p>', v.html).group(1)
    assert "<mark" in nombre


def test_la_mencion_en_una_celda_se_resalta_en_esa_celda() -> None:
    v = _vista([Resaltado(D.pos(D.ALEMANA, 2), len(D.ALEMANA))])
    assert v.no_puestos == []
    assert f'<td><mark class="mencion">{D.ALEMANA}</mark></td>' in v.html
    assert _marcas(v.html) == [D.ALEMANA]


def test_la_mencion_con_escapes_adentro_sale_en_un_solo_mark() -> None:
    crudo = "Copago \\(Referencial \\+ IVA\\)"
    v = _vista([Resaltado(D.pos(crudo), len(crudo))])
    assert v.no_puestos == []
    assert _marcas(v.html) == ["Copago (Referencial + IVA)"]


def test_la_mencion_en_el_texto_de_un_enlace_se_resalta_entera() -> None:
    m = "Superintendencia de Salud"
    v = _vista([Resaltado(D.pos(m), len(m))])
    assert v.no_puestos == [] and _marcas(v.html) == [m]


def test_la_mencion_fuera_de_lo_que_se_dibuja_no_se_resalta_y_se_declara() -> None:
    # Dentro del enlace crudo de Maps: no hay texto visible que marcar.
    m = "Manquehue"
    v = _vista([Resaltado(D.pos(m, 2), len(m))])
    assert v.no_puestos == [0]
    assert "<mark" not in v.html


def test_la_mencion_que_cae_a_medias_en_lo_visible_no_se_resalta() -> None:
    # «de Santiago» es visible (el nombre del lugar); « — 3.8★» es la ficha
    # que el markdown agrega y aquí no se dibuja como texto.
    m = "de Santiago — 3.8★"
    v = _vista([Resaltado(D.pos(m), len(m))])
    assert v.no_puestos == [0]
    assert "<mark" not in v.html


def test_dos_menciones_se_resaltan_cada_una_en_su_lugar() -> None:
    v = _vista([Resaltado(D.pos(D.ALEMANA), len(D.ALEMANA)),
                Resaltado(D.pos(D.DAVILA), len(D.DAVILA))])
    assert v.no_puestos == []
    assert _marcas(v.html) == [D.ALEMANA, D.DAVILA]


# ── Fuentes ──────────────────────────────────────────────────────────────


def test_la_lista_de_fuentes_trae_titulo_medio_y_extracto() -> None:
    html = _vista().html
    caja = re.search(r'<details class="aim-fuentes">(.*?)</details>', html).group(1)
    assert "<summary>4 fuentes</summary>" in caja
    items = re.findall(r"<li>(.*?)</li>", caja)
    assert len(items) == 4
    assert "Meganoticias · meganoticias.cl" in items[1]
    assert ('<a href="https://queplan.cl/blog/clinicas-de-chile"' in items[2])
    # El salto de línea que llegó escapado no se ve como «\n».
    assert "asociación gremial. Reúne" in _texto(items[0])
    # La de Google Maps no lleva enlace.
    assert "<a " not in items[3] and "Clínica Dávila Vespucio" in items[3]


# ── Cuándo no aplica ─────────────────────────────────────────────────────


def test_sin_crudo_o_con_tarjetas_del_formato_anterior_no_hay_vista() -> None:
    assert V.render(D.ANSWER, None, []) is None
    assert V.render(D.ANSWER, "{}", []) is None
    viejo = {"text_blocks": [{
        "snippet": "LlamarCómo llegarSitio web",
        "snippet_links": [{"text": "Cómo llegar", "link": D.MAPS_1}]}]}
    assert V.render(D.ANSWER, viejo, []) is None


def test_el_texto_limpio_no_mueve_las_posiciones() -> None:
    limpio = V.limpiar_texto(D.ANSWER)
    assert len(limpio) == len(D.ANSWER)
    assert D.ALEMANA in limpio and limpio.index(D.ALEMANA) == D.ANSWER.index(D.ALEMANA)
    assert not re.search(r"\[\d+\]", limpio)
    assert "google.com/maps" not in limpio and "goto?url=CAESfalso1" not in limpio


def test_el_texto_limpio_no_toca_los_enlaces_de_tarjeta_del_formato_anterior() -> None:
    viejo = f"Llamar[Cómo llegar]({D.MAPS_1})[Sitio web]({D.GOTO}9) [3]"
    limpio = V.limpiar_texto(viejo)
    assert limpio.startswith(f"Llamar[Cómo llegar]({D.MAPS_1})[Sitio web]({D.GOTO}9)")
    assert "[3]" not in limpio


# ── La ruta ──────────────────────────────────────────────────────────────


@pytest.fixture
def cliente():
    from segunlaia.api.panel.app import create_panel_app
    from segunlaia.api.panel.logos import CatalogoLogos
    from segunlaia.api.panel.store import PanelStoreEstatico
    from tests.api.panel.altas_falsas import resolutor_del_equipo_y_altas
    from tests.api.panel.datos_respuestas import CID, _fila, datos

    fila = _fila("aim-1", "google_ai_mode", "1.1", 1, level="category",
                 texto=D.ANSWER, aparece=False)
    fila["menciones"] = [{"mencion": D.ALEMANA, "pos_char": D.pos(D.ALEMANA),
                          "orden": 1, "veces": 2, "confianza": "bajo"}]
    fila["raw_item"] = D.raw_json()
    fila["fuentes"] = D.FUENTES
    sin_crudo = _fila("aim-2", "google_ai_mode", "1.1", 2, level="category",
                      texto=D.ANSWER, aparece=False)
    d = datos()
    d["respuestas_crudas"] = d["respuestas_crudas"] + [fila, sin_crudo]
    assert fila["category_id"] == CID

    def verificador(token):
        return {"email": "miembro-1@ejemplo.org", "email_verified": True}

    app = create_panel_app(PanelStoreEstatico(d), logos=CatalogoLogos(),
                           token_verifier=verificador,
                           resolutor=resolutor_del_equipo_y_altas([]))
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer t"})
    return c


def test_la_ruta_dibuja_ai_mode_desde_el_crudo(cliente) -> None:
    r = cliente.get("/api/marca/mutual/respuestas",
                    params={"plataforma": "google_ai_mode", "pregunta": "1.1"})
    assert r.status_code == 200, r.text
    con, sin = r.json()["respuestas"]
    assert 'class="aim-lugar"' in con["html"]
    assert _marcas(con["html"]) == [D.ALEMANA]
    assert con["aparece"] is True
    # La fuente resuelta viaja desde la vista de fuentes hasta el chip.
    assert ('class="aim-chip" href="https://queplan.cl/blog/clinicas-de-chile"'
            in con["html"])
    # Sin crudo: el render de siempre, pero sin marcadores ni URLs de Google.
    assert "aim-lugar" not in sin["html"]
    texto = _texto(sin["html"])
    assert not re.search(r"\b\d\]", texto) and "google.com/maps" not in sin["html"]


def test_la_consulta_trae_el_crudo_solo_para_ai_mode() -> None:
    from segunlaia.api.panel import store as m

    class Captura(m.BigQueryPanelStore):
        def __init__(self):
            self.sqls = []

        def _q(self, sql, **extra):
            self.sqls.append(sql)
            return []

    s = Captura()
    s.respuestas_de_marca("mutual", "c", "google_ai_mode", "1.1", "category", "base")
    s.respuestas_de_marca("mutual", "c", "gemini", "1.1", "category", "base")
    aim, gem = s.sqls
    assert "r.raw_item" in aim and "AS fuentes" in aim
    assert "f.platform = @plataforma" in aim
    assert "raw_item" not in gem and "AS fuentes" not in gem


# ── El modal y la superficie: el render de siempre, sin marcadores ───────
#
# `/api/respuesta/{id}` (el modal, con perfil y repetición) y
# `/api/marca/{id}/superficie/{plataforma}` no dibujan desde el crudo: pasan
# `answer_text` por `markdown.py`. Ahí `[0] [2] [3]` salía como «0] 2] 3]»
# (lo vio el equipo en la respuesta de BHP, pregunta 2.2).


RID_AIM = "a1" * 32


def _sin_marcadores(html: str) -> None:
    texto = _texto(html)
    assert re.search(r"\w", texto)
    assert not re.search(r"\d\]", texto), texto


@pytest.fixture
def cliente_modal():
    from segunlaia.api.panel.app import create_panel_app
    from segunlaia.api.panel.logos import CatalogoLogos
    from segunlaia.api.panel.store import PanelStoreEstatico
    from tests.api.panel.altas_falsas import resolutor_del_equipo_y_altas
    from tests.api.panel.datos_respuestas import BID, _fila, datos

    fila = _fila(RID_AIM, "google_ai_mode", "1.1", 1, level="brand",
                 texto=D.ANSWER, aparece=False)
    fila["menciones"] = [{"mencion": D.ALEMANA, "pos_char": D.pos(D.ALEMANA),
                          "orden": 1, "veces": 2, "confianza": "bajo"}]
    d = datos()
    d["respuesta_por_id"] = {**d.get("respuesta_por_id", {}), RID_AIM: fila}
    # La consulta de la superficie trae `r.platform`, no `plataforma`.
    de_celda = {**{k: v for k, v in fila.items() if k != "plataforma"},
                "platform": "google_ai_mode"}
    d["respuestas"] = {**d.get("respuestas", {}),
                       f"{BID}|google_ai_mode": [de_celda]}
    app = create_panel_app(PanelStoreEstatico(d), logos=CatalogoLogos(),
                           token_verifier=lambda t: {"email": "miembro-1@ejemplo.org",
                                                     "email_verified": True},
                           resolutor=resolutor_del_equipo_y_altas([]))
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer t"})
    return c


def test_el_modal_de_una_respuesta_de_ai_mode_no_muestra_marcadores(cliente_modal) -> None:
    r = cliente_modal.get(f"/api/respuesta/{RID_AIM}")
    assert r.status_code == 200, r.text
    _sin_marcadores(r.json()["html"])


def test_el_modal_resalta_la_mencion_en_el_mismo_lugar(cliente_modal) -> None:
    r = cliente_modal.get(f"/api/respuesta/{RID_AIM}")
    assert r.status_code == 200, r.text
    d = r.json()
    assert _marcas(d["html"]) == [D.ALEMANA]
    assert d["resaltado_omitido"] is None


def test_la_superficie_de_ai_mode_no_muestra_marcadores(cliente_modal) -> None:
    r = cliente_modal.get("/api/marca/mutual/superficie/google_ai_mode")
    assert r.status_code == 200, r.text
    rs = r.json()["respuestas"]
    assert rs
    for x in rs:
        _sin_marcadores(x["html"])


def test_el_texto_limpio_no_toca_un_enlace_cuyo_texto_es_un_numero() -> None:
    # Medido en beta-v1-20261119: «el [208](…)» de Peugeot es un enlace, no
    # una cita. Taparlo dejaba la URL suelta en pantalla.
    t = "como el [208](https://www.google.com/search?q=208&udm=50), o el 2008. [0] [1]"
    limpio = V.limpiar_texto(t)
    assert limpio.startswith("como el [208](https://www.google.com/search?q=208&udm=50)")
    assert len(limpio) == len(t)
    assert not re.search(r"\[\d+\](?!\()", limpio)


def test_el_texto_limpio_quita_las_citas_escritas_por_el_modelo() -> None:
    # `\\[22.1\\]` llega escapado en `answer_text` y salía como «22.1]».
    # La `[Ley N° 19.995](…)` es un enlace y se queda.
    t = ("Escasez hídrica \\[22.2\\], en Coquimbo \\[1.13, 2.21\\]. "
         "Ver la [Ley N° 19.995](https://www.bcn.cl/ley).")
    limpio = V.limpiar_texto(t)
    assert len(limpio) == len(t)
    assert "22.2" not in limpio and "2.21" not in limpio
    assert "[Ley N° 19.995](https://www.bcn.cl/ley)" in limpio


# ── «[Highlight start]» / «[Highlight end]» ──────────────────────────────
#
# SerpApi delimita así lo que Google destaca. En el crudo llegan dentro del
# `snippet` (y de `snippet_highlighted_words`); en `answer_text`, escapadas.
# Se veían como texto en los tres caminos (189 respuestas de
# beta-v1-20261119). El tramo destacado sigue en negrita, que es como lo
# dibuja Google; las marcas no se ven.

_HL_SNIPPETS = (
    "La presencia de BHP en Chile — [Highlight start] principalmente a "
    "través de Minera Escondida y Spence [Highlight end] — es un pilar.",
    "Lo dice [Highlight start] la prensa [Highlight end] , según Escondida.",
)
_HL_ANSWER = "\n\n".join(
    s.replace("[Highlight start]", "\\[Highlight start\\]")
     .replace("[Highlight end]", "\\[Highlight end\\]")
    for s in _HL_SNIPPETS) + " [0]"
_HL_DESTACADO = "principalmente a través de Minera Escondida y Spence"


def _hl_raw() -> dict:
    return {
        "text_blocks": [
            {"type": "paragraph", "snippet": _HL_SNIPPETS[0],
             "snippet_highlighted_words": [
                 "[Highlight start] " + _HL_DESTACADO + " [Highlight end]"],
             "reference_indexes": [0]},
            {"type": "paragraph", "snippet": _HL_SNIPPETS[1]},
        ],
        "references": [{"title": "Nota", "link": "https://www.df.cl/nota",
                        "source": "DF"}],
    }


def _hl_resaltados() -> list[Resaltado]:
    out = []
    i = -1
    for _ in range(2):
        i = _HL_ANSWER.index("Escondida", i + 1)
        out.append(Resaltado(i + 1, len("Escondida")))
    return out


def test_las_marcas_de_destacado_no_se_ven_en_la_vista_del_crudo() -> None:
    v = V.render(_HL_ANSWER, _hl_raw(), _hl_resaltados())
    assert v is not None
    texto = _texto(v.html)
    assert "Highlight" not in texto, texto
    assert "Chile — principalmente a través" in texto
    assert "Spence — es un pilar." in texto
    assert "Lo dice la prensa, según Escondida." in texto


def test_el_tramo_destacado_sigue_en_negrita_y_la_mencion_en_su_lugar() -> None:
    v = V.render(_HL_ANSWER, _hl_raw(), _hl_resaltados())
    assert v is not None
    negrita = "".join(_texto(s) for s in re.findall(r"<strong>(.*?)</strong>", v.html))
    assert negrita == _HL_DESTACADO
    assert _marcas(v.html) == ["Escondida", "Escondida"]
    assert v.no_puestos == []


def test_el_texto_limpio_tapa_las_marcas_de_destacado() -> None:
    limpio = V.limpiar_texto(_HL_ANSWER)
    assert len(limpio) == len(_HL_ANSWER)
    assert "Highlight" not in limpio
    i = _HL_ANSWER.index("Escondida")
    assert limpio[i:i + 9] == "Escondida"


def test_el_modal_no_muestra_las_marcas_de_destacado() -> None:
    from segunlaia.api.panel import app as A
    i = _HL_ANSWER.index("Escondida")
    d = A._respuesta({"answer_text": _HL_ANSWER, "plataforma": "google_ai_mode",
                      "menciones": [{"mencion": "Escondida", "pos_char": i + 1}]})
    assert "Highlight" not in _texto(d["html"])
    assert _marcas(d["html"]) == ["Escondida"]
    assert d["resaltado_omitido"] is None


# ── Las mismas marcas en español ─────────────────────────────────────────
#
# AI Mode ahora entrega `[Inicio del texto destacado]` / `[Fin del texto
# destacado]` (603 respuestas de beta-v1-20261119, ninguna sin escapar).

_HL_ES = (
    "En este ejemplo inventado, el comercio en línea de Chile lo encabezan "
    "\\[Inicio del texto destacado\\] tiendas grandes "
    "\\[Fin del texto destacado\\] . [0] [1]")


def test_el_texto_limpio_tapa_las_marcas_en_espanol() -> None:
    limpio = V.limpiar_texto(_HL_ES)
    assert len(limpio) == len(_HL_ES)
    assert "destacado" not in limpio and "[0]" not in limpio
    assert "tiendas grandes" in limpio
    i = _HL_ES.index("grandes")
    assert limpio[i:i + 7] == "grandes"


@pytest.mark.parametrize("marca", [
    "[Inicio del texto destacado]", "\\[Inicio del texto destacado\\]",
    "[FIN DEL TEXTO DESTACADO]", "\\[Fin del texto destacado\\]",
    "\\[HIGHLIGHT START\\]", "[Highlight end]",
])
def test_el_texto_limpio_tapa_cada_variante_con_o_sin_barras(marca) -> None:
    limpio = V.limpiar_texto(f"a {marca} b")
    assert limpio.split() == ["a", "b"] and len(limpio) == len(f"a {marca} b")


def test_la_vista_del_crudo_quita_las_marcas_en_espanol() -> None:
    sn = ("Lo dice [Inicio del texto destacado] la prensa "
          "[Fin del texto destacado] , según Escondida.")
    raw = {"text_blocks": [{"type": "paragraph", "snippet": sn}], "references": []}
    v = V.render(sn.replace("[", "\\[").replace("]", "\\]"), raw, [])
    assert v is not None
    texto = _texto(v.html)
    assert "destacado" not in texto, texto
    assert "Lo dice la prensa, según Escondida." in texto
