"""La foto de las fichas de lugar de AI Mode (`fotos_lugares.py`) y su tope de gasto.

Ningún test llama a Google: la red es un `httpx.MockTransport` que anota cada
petición y responde lo que el test decide. La forma de las respuestas sale de
la documentación de Places API (New) (Place Details con `photos` y Place
Photos con `skipHttpRedirect=true`), no de una captura: no hay llave todavía.
SUPUESTO hasta la primera llamada real: los nombres de campo
(`photos[].name`, `authorAttributions[].displayName/uri`, `googleMapsUri`,
`photoUri`).
"""
from __future__ import annotations

import builtins
import io
import os
import re
import pathlib
import tempfile

import httpx
import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel import fotos_lugares as F
from segunlaia.api.panel import vista_ai_mode as V
from tests.api.panel import datos_ai_mode as D

CID = "0x9662ced513235f8f:0xb555d18f0071c68c"   # Clínica Alemana en `datos_ai_mode`
# Modificado (seguridad, 2026-11-23): `foto` recibe el correo de quien pide,
# que tiene un tope de fotos al día; sin correo no hay foto. Todas las
# llamadas de este archivo pasan esta cuenta.
USUARIO = "analista-1@ejemplo.org"
OTRO_CID = "0x9662c5be392e19a9:0x9971d897a27d16f5"
PID = "ChIJj18jE9XOYpYRjMZxAI_RVbU"
NOMBRE_FOTO = f"places/{PID}/photos/AelY_CfotoFalsa123"
PHOTO_URI = "https://lh3.googleusercontent.com/places/fotoFalsa=s240"
DETALLE = {"photos": [{
    "name": NOMBRE_FOTO, "widthPx": 4032, "heightPx": 3024,
    "authorAttributions": [{"displayName": "Marta Pérez",
                            "uri": "https://maps.google.com/maps/contrib/123",
                            "photoUri": "https://lh3.googleusercontent.com/a/avatar"}],
    "flagContentUri": "https://www.google.com/local/review/rap/report?x",
    "googleMapsUri": "https://www.google.com/maps/place//data=!3m4!1e2!foto"}]}
MES = "2026-11"
AHORA = 1_795_096_800.0  # 2026-11-19 14:00 UTC
PRECIO = F.micro(F.PRECIO_FOTO_USD)
TOPE = F.micro(14.0)


class Google:
    """La red falsa: anota cada petición y responde según el test."""

    def __init__(self, detalle=200, media=200, media_lanza=False, cuerpo=None):
        self.peticiones: list[httpx.Request] = []
        self.detalle, self.media, self.media_lanza = detalle, media, media_lanza
        self.cuerpo = DETALLE if cuerpo is None else cuerpo

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.peticiones.append(req)
        if req.url.path.endswith("/media"):
            if self.media_lanza:
                raise httpx.ReadTimeout("lento", request=req)
            if self.media != 200:
                return httpx.Response(self.media, json={"error": {"code": self.media}})
            return httpx.Response(200, json={"name": NOMBRE_FOTO, "photoUri": PHOTO_URI})
        if self.detalle != 200:
            return httpx.Response(self.detalle, json={"error": {"code": self.detalle}})
        return httpx.Response(200, json=self.cuerpo)

    def a_media(self) -> list[httpx.Request]:
        return [r for r in self.peticiones if r.url.path.endswith("/media")]


def _fotos(google=None, contador=None, mapa=None, tope_usd=14.0):
    google = google or Google()
    contador = contador if contador is not None else F.ContadorEnMemoria()
    mapa = mapa or F.MapaDePlaceId(lambda: {CID: PID})
    f = F.FotosDeLugares("llave-falsa", mapa, contador, tope_usd,
                         http=httpx.Client(transport=httpx.MockTransport(google)),
                         reloj=lambda: AHORA)
    return f, google, contador


# ── El tope ───────────────────────────────────────────────────────────────


def test_con_el_tope_alcanzado_no_se_llama_a_la_foto_que_se_cobra() -> None:
    contador = F.ContadorEnMemoria()
    contador.por_mes[MES] = TOPE - PRECIO + 1   # no cabe una foto más
    f, google, _ = _fotos(contador=contador)
    assert f.foto(CID, usuario=USUARIO) is None
    assert google.a_media() == [], "con el tope alcanzado no se pide ninguna foto"
    assert contador.por_mes[MES] == TOPE - PRECIO + 1, "una foto no pedida no suma"


def test_el_tope_deja_pasar_la_ultima_foto_que_cabe_y_no_la_siguiente() -> None:
    contador = F.ContadorEnMemoria()
    contador.por_mes[MES] = TOPE - PRECIO
    f, google, _ = _fotos(contador=contador)
    assert f.foto(CID, usuario=USUARIO) is not None
    assert contador.por_mes[MES] == TOPE
    assert f.foto(CID, usuario=USUARIO) is None
    assert len(google.a_media()) == 1


def test_con_14_dolares_caben_2000_fotos() -> None:
    assert TOPE // PRECIO == 2000


def test_cada_foto_suma_su_precio_al_contador_del_mes() -> None:
    f, _, contador = _fotos()
    assert f.foto(CID, usuario=USUARIO) is not None
    assert f.foto(CID, usuario=USUARIO) is not None
    # Modificado (seguridad, 2026-11-23): el contador guarda también el de
    # la cuenta en el día; el del mes es el mismo de siempre.
    assert contador.por_mes[MES] == 2 * PRECIO
    assert contador.llamadas[MES] == 2


def test_el_detalle_sin_costo_no_suma_si_el_lugar_no_tiene_fotos() -> None:
    f, google, contador = _fotos(google=Google(cuerpo={}))
    assert f.foto(CID, usuario=USUARIO) is None
    assert google.a_media() == [] and contador.por_mes == {}


def test_un_error_de_google_no_se_cobra_y_se_devuelve_la_reserva() -> None:
    f, _, contador = _fotos(google=Google(media=403))
    assert f.foto(CID, usuario=USUARIO) is None
    assert contador.por_mes[MES] == 0


def test_un_corte_de_red_en_la_foto_queda_contado_porque_pudo_cobrarse() -> None:
    f, _, contador = _fotos(google=Google(media_lanza=True))
    assert f.foto(CID, usuario=USUARIO) is None
    assert contador.por_mes[MES] == PRECIO


def test_sin_contador_legible_no_hay_foto() -> None:
    class Ciego(F.ContadorEnMemoria):
        def reservar(self, mes, monto, tope):
            return False

        def gastado(self, mes):
            return None

    f, google, _ = _fotos(contador=Ciego())
    assert f.mostrable(CID) is False
    assert f.foto(CID, usuario=USUARIO) is None and google.a_media() == []


def test_el_tope_sale_del_entorno_y_un_valor_raro_apaga_las_fotos() -> None:
    assert F.tope_del_entorno({}) == 14.0
    assert F.tope_del_entorno({"TOPE_FOTOS_USD_MES": ""}) == 14.0
    assert F.tope_del_entorno({"TOPE_FOTOS_USD_MES": "3.5"}) == 3.5
    for raro in ("catorce", "-1", "nan"):
        assert F.tope_del_entorno({"TOPE_FOTOS_USD_MES": raro}) == 0.0


def test_el_mes_es_el_de_facturacion_de_google_en_hora_del_pacifico() -> None:
    # 1 de diciembre a las 05:00 UTC todavía es noviembre en el Pacífico.
    assert F.mes_de_facturacion(1_796_101_200.0) == "2026-11"
    assert F.mes_de_facturacion(1_796_101_200.0 + 4 * 3600) == "2026-12"


# ── La petición a Google ──────────────────────────────────────────────────


def test_el_detalle_pide_solo_photos_que_es_el_sku_sin_costo() -> None:
    f, google, _ = _fotos()
    f.foto(CID, usuario=USUARIO)
    det = google.peticiones[0]
    assert det.url.path == f"/v1/places/{PID}"
    # Otro campo en la máscara cambia el SKU a uno que se cobra.
    assert det.headers["X-Goog-FieldMask"] == "photos"


def test_la_foto_se_pide_sin_redireccion_y_la_llave_no_viaja_en_la_url() -> None:
    f, google, _ = _fotos()
    f.foto(CID, usuario=USUARIO)
    (media,) = google.a_media()
    assert media.url.path == f"/v1/{NOMBRE_FOTO}/media"
    assert media.url.params["skipHttpRedirect"] == "true"
    assert media.url.params["maxWidthPx"] == "240"
    for r in google.peticiones:
        assert "llave-falsa" not in str(r.url)
        assert r.headers["X-Goog-Api-Key"] == "llave-falsa"


def test_la_foto_lleva_la_atribucion_del_autor_y_el_enlace_a_maps() -> None:
    f, _, _ = _fotos()
    foto = f.foto(CID, usuario=USUARIO)
    assert foto == {"url": PHOTO_URI,
                    "autores": [{"nombre": "Marta Pérez",
                                 "uri": "https://maps.google.com/maps/contrib/123"}],
                    "maps_uri": DETALLE["photos"][0]["googleMapsUri"]}


def test_sin_place_id_o_con_un_id_raro_no_se_llama_a_google() -> None:
    f, google, _ = _fotos()
    assert f.foto(OTRO_CID, usuario=USUARIO) is None
    assert f.foto("../../etc", usuario=USUARIO) is None
    assert google.peticiones == []
    assert f.mostrable(OTRO_CID) is False and f.mostrable(CID) is True


def test_si_el_detalle_falla_no_hay_foto_ni_gasto() -> None:
    f, google, contador = _fotos(google=Google(detalle=500))
    assert f.foto(CID, usuario=USUARIO) is None
    assert google.a_media() == [] and contador.por_mes == {}


def test_una_lectura_fallida_del_mapa_se_recuerda_poco() -> None:
    reloj = [0.0]
    llamadas = []

    def cargar():
        llamadas.append(1)
        if len(llamadas) == 1:
            raise RuntimeError("BigQuery no contesta")
        return {CID: PID}

    m = F.MapaDePlaceId(cargar, ttl=3600, ttl_fallo=60, reloj=lambda: reloj[0])
    assert m.place_id(CID) is None
    reloj[0] = 61
    assert m.place_id(CID) == PID


def test_sin_llave_no_hay_fotos() -> None:
    assert F.del_entorno({}, None, "p", "d") is None


# ── Nada se escribe ───────────────────────────────────────────────────────


def test_ninguna_imagen_se_escribe_en_disco_ni_pasa_por_el_servidor(monkeypatch) -> None:
    def prohibido(*a, **k):
        raise AssertionError(f"escritura prohibida: {a[:1]}")

    abrir = builtins.open

    def abrir_solo_lectura(archivo, modo="r", *a, **k):
        if any(c in modo for c in "wax+"):
            prohibido(archivo)
        return abrir(archivo, modo, *a, **k)

    monkeypatch.setattr(builtins, "open", abrir_solo_lectura)
    monkeypatch.setattr(io, "open", abrir_solo_lectura)
    monkeypatch.setattr(pathlib.Path, "write_bytes", prohibido)
    monkeypatch.setattr(pathlib.Path, "write_text", prohibido)
    monkeypatch.setattr(tempfile, "NamedTemporaryFile", prohibido)
    monkeypatch.setattr(tempfile, "mkstemp", prohibido)
    monkeypatch.setattr(os, "open", prohibido)
    f, google, _ = _fotos()
    assert f.foto(CID, usuario=USUARIO)["url"] == PHOTO_URI
    # La imagen la carga el navegador desde Google: el servidor no la baja.
    assert all(r.url.host == "places.googleapis.com" for r in google.peticiones)


# ── La ficha y la ruta ────────────────────────────────────────────────────


def _html(con_foto):
    v = V.render(D.ANSWER, D.raw_json(), [], [], con_foto=con_foto)
    assert v is not None
    return v.html


def test_la_ficha_con_foto_lleva_el_hueco_con_su_lugar_y_ninguna_imagen() -> None:
    html = _html(lambda cid: cid == CID)
    assert html.count('class="aim-lugar-foto"') == 1
    assert f'data-lugar="{CID}"' in html
    assert 'class="aim-lugar aim-lugar-con-foto"' in html
    # El hueco está vacío: nada de Google sale del servidor en el HTML.
    assert "<img" not in html and "googleusercontent" not in html


def test_sin_fotos_la_ficha_es_la_de_siempre() -> None:
    assert _html(None) == _html(lambda cid: False)
    assert "aim-lugar-foto" not in _html(None)


def test_si_preguntar_por_la_foto_falla_la_ficha_sale_igual() -> None:
    def roto(cid):
        raise RuntimeError("x")
    assert _html(roto) == _html(None)


@pytest.fixture
def app_con_fotos():
    from segunlaia.api.panel.app import create_panel_app
    from segunlaia.api.panel.logos import CatalogoLogos
    from segunlaia.api.panel.store import PanelStoreEstatico
    from tests.api.panel.altas_falsas import resolutor_del_equipo_y_altas
    from tests.api.panel.datos_respuestas import _fila, datos

    fila = _fila("aim-1", "google_ai_mode", "1.1", 1, level="category",
                 texto=D.ANSWER, aparece=False)
    fila["raw_item"] = D.raw_json()
    fila["fuentes"] = D.FUENTES
    d = datos()
    d["respuestas_crudas"] = d["respuestas_crudas"] + [fila]

    def hacer(fotos):
        app = create_panel_app(
            PanelStoreEstatico(d), logos=CatalogoLogos(),
            token_verifier=lambda t: {"email": "miembro-1@ejemplo.org", "email_verified": True},
            resolutor=resolutor_del_equipo_y_altas([]), fotos=fotos)
        c = TestClient(app)
        c.headers.update({"Authorization": "Bearer t"})
        return c
    return hacer


def test_la_ruta_de_la_foto_devuelve_la_url_y_el_autor_sin_cache(app_con_fotos) -> None:
    f, _, contador = _fotos()
    r = app_con_fotos(f).get(f"/api/foto-lugar/{CID}")
    assert r.status_code == 200
    assert r.json()["foto"]["autores"][0]["nombre"] == "Marta Pérez"
    assert r.headers["cache-control"] == "no-store"
    assert contador.por_mes[MES] == PRECIO


def test_la_ruta_de_la_foto_exige_sesion(app_con_fotos) -> None:
    f, google, _ = _fotos()
    c = app_con_fotos(f)
    del c.headers["Authorization"]
    assert c.get(f"/api/foto-lugar/{CID}").status_code == 401
    assert google.peticiones == []


def test_sin_fotos_configuradas_la_ruta_dice_que_no_hay(app_con_fotos) -> None:
    r = app_con_fotos(None).get(f"/api/foto-lugar/{CID}")
    assert r.status_code == 200 and r.json() == {"foto": None}


def test_las_respuestas_de_ai_mode_traen_el_hueco_solo_con_fotos(app_con_fotos) -> None:
    params = {"plataforma": "google_ai_mode", "pregunta": "1.1"}
    f, google, _ = _fotos()
    con = app_con_fotos(f).get("/api/marca/mutual/respuestas", params=params)
    sin = app_con_fotos(None).get("/api/marca/mutual/respuestas", params=params)
    assert f'data-lugar="{CID}"' in con.json()["respuestas"][-1]["html"]
    assert "aim-lugar-foto" not in sin.json()["respuestas"][-1]["html"]
    # Dibujar la ficha no gasta: la foto se pide cuando la pantalla la muestra.
    assert google.a_media() == []


# ── La pantalla (lectura del código: sin navegador) ───────────────────────

ESTATICOS = pathlib.Path(__file__).resolve().parents[3] / "segunlaia/api/panel/static"


def _js_de_fotos() -> str:
    js = (ESTATICOS / "respuestas.js").read_text()
    ini = js.index("/* ── Fotos de las fichas de lugar")
    return js[ini:]


def test_la_pantalla_pide_la_foto_perezosa_y_sin_html() -> None:
    js = _js_de_fotos()
    assert "IntersectionObserver" in js, "la foto se pide cuando la ficha se acerca"
    assert 'img.loading = "lazy"' in js
    assert 'img.referrerPolicy = "no-referrer"' in js
    assert "innerHTML" not in js, "lo que llega de Google no se interpreta como HTML"
    assert '"Google Maps"' in js, "la atribución a Google Maps va bajo la foto"


def test_el_hueco_de_la_foto_tiene_tamano_fijo() -> None:
    css = (ESTATICOS / "styles.css").read_text()
    assert re.search(r"\.aim-foto-caja \{[^}]*width: 120px; height: 120px;", css)
    assert re.search(r"\.aim-foto-autor \{[^}]*height: 2\.6em;", css)


def test_un_id_que_no_es_de_maps_no_llega_a_google_aunque_este_en_el_mapa() -> None:
    """El `data_cid` viene de la URL: se valida antes de buscarlo, aunque la
    tabla (escrita por un script) trajera una fila mala."""
    raro = f"{CID}/../../otro"
    f, google, _ = _fotos(mapa=F.MapaDePlaceId(lambda: {raro: PID}))
    assert f.foto(raro, usuario=USUARIO) is None
    assert google.peticiones == []
