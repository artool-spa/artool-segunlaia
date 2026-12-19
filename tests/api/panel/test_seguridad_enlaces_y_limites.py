"""Enlaces que llegan a un `href`, el cuerpo de `/api/feedback` y el tope de
fotos por cuenta (auditoría de seguridad previa al lanzamiento, 2026-11).

* C1: una fuente citada con un esquema que no es http(s) no llega a un enlace
  (`vistas.fuente` del lado del servidor, `app.js` como segunda llave).
* C2: «Cómo llegar» se ofrece solo si es una ruta https de Google Maps.
* C3: `/api/feedback` lee el cuerpo por trozos y corta en el tope aunque no
  venga `content-length`, y el servicio síncrono corre fuera del bucle.
* C6: una cuenta no puede agotar el tope de fotos del mes: tiene un tope
  diario, y un lugar sin foto se recuerda.
"""
from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel import feedback
from segunlaia.api.panel import fotos_lugares as F
from segunlaia.api.panel import vista_ai_mode as V
from segunlaia.api.panel import vistas
from tests.api.panel import datos_ai_mode as D
from tests.api.panel.test_fotos_lugares import (
    AHORA, CID, MES, PID, PRECIO, Google)

RAIZ = Path(__file__).resolve().parents[3]

# ── C1 · Fuentes citadas: solo http(s) ───────────────────────────────────

PELIGROSAS = [
    "javascript:alert(1)", "JavaScript:alert(1)", " javascript:alert(1)",
    "javascript://ejemplo.cl/%0Aalert(1)", "data:text/html,<script>1</script>",
    "vbscript:msgbox(1)", "file:///etc/passwd", "//ejemplo.cl/x", "https://",
    "ftp://ejemplo.cl/x", "ejemplo.cl/x",
]


@pytest.mark.parametrize("url", PELIGROSAS)
@pytest.mark.parametrize("estado", [vistas.FUENTE_RESUELTA, vistas.FUENTE_NO_REQUERIA])
def test_una_fuente_que_no_es_http_no_sale_como_enlace(url, estado) -> None:
    f = vistas.fuente({"title": "t", "url_final": url, "dominio_real": "x.cl",
                       "estado_resolucion": estado})
    assert f["url"] is None, (url, f)
    assert f["resolucion"] == vistas.FUENTE_PENDIENTE


@pytest.mark.parametrize("url", ["https://www.latercera.com/x?a=1",
                                 "http://sitio-viejo.cl/", "HTTPS://EJEMPLO.CL/"])
def test_una_fuente_http_sigue_siendo_enlace(url) -> None:
    f = vistas.fuente({"title": "t", "url_final": url, "dominio_real": "x.cl",
                       "estado_resolucion": vistas.FUENTE_RESUELTA})
    assert f["url"] == url


def test_el_front_exige_http_antes_de_poner_el_href() -> None:
    """Segunda llave en el navegador: el `href` de una fuente citada solo se
    pone si la URL empieza con http:// o https://."""
    js = (RAIZ / "segunlaia/api/panel/static/app.js").read_text(encoding="utf-8")
    i = js.index("a.href = s.url;")
    antes = js[max(0, i - 400):i]
    condicion = re.findall(r"if \(([^\n]*)\) \{\s*\n\s*const a = el\(\"a\"\);\s*$", antes)
    assert condicion, antes[-300:]
    assert r"/^https?:\/\//i.test(s.url)" in condicion[-1], condicion[-1]


# ── C2 · «Cómo llegar» ───────────────────────────────────────────────────

MAPS_MALOS = [
    "javascript://www.google.com/maps/%0Aalert(1)",
    "javascript://ejemplo.cl/maps",
    "http://www.google.com/maps/dir//x",
    "https://ejemplo.cl/maps/dir//x",
    "https://maps.ejemplo.cl/maps",
    "https://www.google.com/search?q=/maps",
    "https://www.google.com/mapsx",
    "https://www.google.com.evil.cl/maps/dir//x",
]


@pytest.mark.parametrize("url", MAPS_MALOS)
def test_como_llegar_solo_con_una_ruta_https_de_google_maps(url) -> None:
    assert not V._es_enlace_de_maps(url)


@pytest.mark.parametrize("url", [D.MAPS_1, D.MAPS_2,
                                 "https://www.google.cl/maps/place/x",
                                 "https://google.com/maps"])
def test_las_rutas_de_maps_reales_siguen_pasando(url) -> None:
    assert V._es_enlace_de_maps(url)


def test_un_como_llegar_peligroso_no_llega_a_la_ficha() -> None:
    malo = "javascript://www.google.com/maps/%0Aalert(1)"
    raw = D.raw_json().replace(json.dumps(D.MAPS_1)[1:-1], malo)
    assert malo in raw, "el reemplazo no se aplicó: el test no probaría nada"
    v = V.render(D.ANSWER, raw, [], [])
    assert v is not None
    assert "javascript:" not in v.html
    # La de la otra ficha, que sí es buena, sigue.
    assert D.MAPS_2.replace("&", "&amp;") in v.html


# ── C3 · El cuerpo de /api/feedback ──────────────────────────────────────


class _Servicio:
    def __init__(self):
        self.recibidos = []
        self.en_bucle = []

    def recibir(self, cuerpo, user):
        try:
            asyncio.get_running_loop()
            self.en_bucle.append(True)
        except RuntimeError:
            self.en_bucle.append(False)
        self.recibidos.append(cuerpo)
        return {"ok": True}


@pytest.fixture
def app_de_feedback(monkeypatch):
    from segunlaia.api.panel.app import create_panel_app
    from segunlaia.api.panel.logos import CatalogoLogos
    from segunlaia.api.panel.store import PanelStoreEstatico
    from tests.api.panel.altas_falsas import resolutor_del_equipo_y_altas
    from tests.api.panel.datos_panel import DATOS

    servicio = _Servicio()
    monkeypatch.setattr(feedback, "FABRICA", lambda store: servicio)
    app = create_panel_app(
        PanelStoreEstatico(DATOS), logos=CatalogoLogos(),
        token_verifier=lambda t: {"email": "miembro-1@ejemplo.org", "email_verified": True},
        resolutor=resolutor_del_equipo_y_altas([]))
    return app, servicio


async def _llamar(app, trozos):
    """Llama la app ASGI con un cuerpo chunked (sin `content-length`) y
    cuenta cuántos trozos llegó a pedir."""
    pedidos = {"n": 0}
    pendientes = list(trozos)

    async def recibir():
        pedidos["n"] += 1
        if pendientes:
            t = pendientes.pop(0)
            return {"type": "http.request", "body": t, "more_body": bool(pendientes)}
        return {"type": "http.disconnect"}

    salida = []

    async def enviar(msg):
        salida.append(msg)

    alcance = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": "POST", "scheme": "https", "path": "/api/feedback",
        "raw_path": b"/api/feedback", "query_string": b"",
        "headers": [(b"host", b"segunlaia.mi-dominio.example"),
                    (b"authorization", b"Bearer t"),
                    (b"content-type", b"application/json"),
                    (b"transfer-encoding", b"chunked")],
        "client": ("127.0.0.1", 1), "server": ("segunlaia.mi-dominio.example", 443),
    }
    await app(alcance, recibir, enviar)
    estado = next(m["status"] for m in salida if m["type"] == "http.response.start")
    cuerpo = b"".join(m.get("body", b"") for m in salida if m["type"] == "http.response.body")
    return estado, cuerpo, pedidos["n"]


def test_un_cuerpo_chunked_sobre_el_tope_se_corta_sin_leerlo_entero(app_de_feedback) -> None:
    app, servicio = app_de_feedback
    trozo = b"x" * 1_000_000
    total = 40   # 40 MB declarados por trozos, sin content-length
    estado, cuerpo, pedidos = asyncio.run(_llamar(app, [b'{"a":"'] + [trozo] * total))
    assert estado == 422, cuerpo
    msg = json.loads(cuerpo)["error"]["message"]
    assert str(feedback.TOPE_CUERPO) in msg and "pesa" in msg, msg
    # Se dejó de leer apenas pasó el tope: 4 MB son 5 trozos de 1 MB (más el
    # primero), no 41.
    assert pedidos <= feedback.TOPE_CUERPO // len(trozo) + 3, pedidos
    assert servicio.recibidos == []


def test_un_cuerpo_chunked_chico_se_lee_entero(app_de_feedback) -> None:
    app, servicio = app_de_feedback
    estado, cuerpo, _ = asyncio.run(_llamar(app, [b'{"tipo":', b' "dato"}']))
    assert estado == 200, cuerpo
    assert servicio.recibidos == [{"tipo": "dato"}]


def test_el_servicio_sincrono_corre_fuera_del_bucle_de_eventos(app_de_feedback) -> None:
    """`recibir` sube el pantallazo y escribe en BigQuery: en el bucle,
    bloquearía todas las peticiones del proceso mientras dura."""
    app, servicio = app_de_feedback
    c = TestClient(app)
    r = c.post("/api/feedback", json={"tipo": "dato"},
               headers={"Authorization": "Bearer t"})
    assert r.status_code == 200, r.text
    assert servicio.en_bucle == [False]


# ── C6 · Fotos de lugares: tope por cuenta y caché de negativos ─────────


def _fotos(google=None, contador=None, por_dia=3, reloj=None):
    google = google or Google()
    contador = contador if contador is not None else F.ContadorEnMemoria()
    f = F.FotosDeLugares(
        "llave-falsa", F.MapaDePlaceId(lambda: {CID: PID}), contador, 14.0,
        http=httpx.Client(transport=httpx.MockTransport(google)),
        reloj=reloj or (lambda: AHORA), fotos_por_usuario_dia=por_dia)
    return f, google, contador


def test_una_cuenta_no_pasa_de_su_tope_del_dia() -> None:
    f, google, contador = _fotos(por_dia=3)
    for _ in range(3):
        assert f.foto(CID, usuario="analista-1@cliente.cl") is not None
    assert f.foto(CID, usuario="analista-1@cliente.cl") is None
    # La que no se dio no se cobró ni tocó el tope del mes.
    assert contador.por_mes[MES] == 3 * PRECIO
    assert len(google.a_media()) == 3
    # Otra cuenta tiene el suyo.
    assert f.foto(CID, usuario="analista-2@cliente.cl") is not None


def test_el_tope_de_la_cuenta_no_distingue_mayusculas() -> None:
    f, _, _ = _fotos(por_dia=1)
    assert f.foto(CID, usuario="Analista-1@Cliente.cl") is not None
    assert f.foto(CID, usuario="analista-1@cliente.cl ") is None


def test_el_tope_de_la_cuenta_vuelve_al_dia_siguiente() -> None:
    t = {"ahora": AHORA}
    f, _, _ = _fotos(por_dia=1, reloj=lambda: t["ahora"])
    assert f.foto(CID, usuario="analista-1@cliente.cl") is not None
    assert f.foto(CID, usuario="analista-1@cliente.cl") is None
    t["ahora"] += 86_400
    assert f.foto(CID, usuario="analista-1@cliente.cl") is not None


def test_sin_cuenta_rigen_los_topes_globales() -> None:
    """Con el panel abierto no hay cuenta: la foto sale y cuenta contra el
    día y el mes, sin tope por cuenta."""
    f, google, contador = _fotos(por_dia=1)
    assert f.foto(CID) is not None and f.foto(CID, usuario="") is not None
    assert contador.por_mes[MES] == 2 * PRECIO
    assert contador.por_mes[F.clave_del_dia(AHORA)] == 2 * PRECIO
    assert not [k for k in contador.por_mes if k.startswith("usuario-")]


def _fotos_con_dia(tope_dia_usd, reloj=None, contador=None):
    google = Google()
    contador = contador if contador is not None else F.ContadorEnMemoria()
    f = F.FotosDeLugares(
        "llave-falsa", F.MapaDePlaceId(lambda: {CID: PID}), contador, 14.0,
        http=httpx.Client(transport=httpx.MockTransport(google)),
        reloj=reloj or (lambda: AHORA), tope_dia_usd=tope_dia_usd)
    return f, google, contador


def test_el_tope_del_dia_corta_a_los_visitantes_sin_cuenta() -> None:
    f, google, contador = _fotos_con_dia(3 * F.PRECIO_FOTO_USD)
    assert [f.foto(CID) is not None for _ in range(5)] == [True] * 3 + [False] * 2
    assert len(google.a_media()) == 3
    # Lo que no se dio no tocó el mes.
    assert contador.por_mes[MES] == 3 * PRECIO


def test_el_tope_del_dia_tambien_corta_a_las_cuentas() -> None:
    f, _, _ = _fotos_con_dia(2 * F.PRECIO_FOTO_USD)
    assert f.foto(CID, usuario="a@x.cl") is not None
    assert f.foto(CID, usuario="b@x.cl") is not None
    assert f.foto(CID, usuario="c@x.cl") is None


def test_si_el_dia_no_alcanza_se_devuelve_la_reserva_de_la_cuenta() -> None:
    f, _, contador = _fotos_con_dia(0.0)
    assert f.foto(CID, usuario="analista-1@cliente.cl") is None
    assert contador.por_mes.get(F.clave_de_usuario("analista-1@cliente.cl", AHORA), 0) == 0
    assert contador.por_mes.get(MES, 0) == 0


def test_si_el_mes_no_alcanza_se_devuelve_la_del_dia() -> None:
    contador = F.ContadorEnMemoria()
    contador.por_mes[MES] = F.micro(14.0)
    f, _, _ = _fotos_con_dia(1.0, contador=contador)
    assert f.foto(CID) is None
    assert contador.por_mes.get(F.clave_del_dia(AHORA), 0) == 0


def test_el_tope_del_dia_vuelve_al_dia_siguiente() -> None:
    t = {"ahora": AHORA}
    f, _, _ = _fotos_con_dia(F.PRECIO_FOTO_USD, reloj=lambda: t["ahora"])
    assert f.foto(CID) is not None and f.foto(CID) is None
    t["ahora"] += 86_400
    assert f.foto(CID) is not None


def test_un_error_de_google_devuelve_tambien_la_del_dia() -> None:
    f, _, contador = _fotos(google=Google(media=500))
    f.foto(CID)
    assert contador.por_mes[F.clave_del_dia(AHORA)] == 0


def test_el_tope_del_dia_por_omision_es_el_del_mes_entre_15() -> None:
    f, _, _ = _fotos()
    assert f.tope_dia == F.micro(14.0 / 15)
    assert F.DIVISOR_DEL_TOPE_DIARIO == 15


@pytest.mark.parametrize("crudo, esperado", [
    (None, 14.0 / 15), ("", 14.0 / 15), ("2.5", 2.5), ("0", 0.0),
    ("-1", 14.0 / 15), ("nan", 14.0 / 15), ("mucho", 14.0 / 15)])
def test_el_tope_del_dia_se_lee_del_entorno(crudo, esperado) -> None:
    env = {} if crudo is None else {F.VARIABLE_TOPE_DIA: crudo}
    assert F.tope_diario_del_entorno(env, 14.0) == pytest.approx(esperado)


def test_el_servicio_toma_el_tope_del_dia_del_entorno() -> None:
    f = F.del_entorno({F.VARIABLE_LLAVE: "llave-falsa", F.VARIABLE_TOPE_DIA: "0.07"},
                      bq_cliente=None, proyecto="p", dataset="d",
                      firestore_desde=lambda base: object())
    assert f.tope_dia == 10 * PRECIO


def test_si_el_mes_no_alcanza_se_devuelve_la_reserva_de_la_cuenta() -> None:
    contador = F.ContadorEnMemoria()
    contador.por_mes[MES] = F.micro(14.0)          # el mes, agotado
    f, google, _ = _fotos(contador=contador, por_dia=3)
    assert f.foto(CID, usuario="analista-1@cliente.cl") is None
    clave = F.clave_de_usuario("analista-1@cliente.cl", AHORA)
    assert contador.por_mes.get(clave, 0) == 0
    assert google.a_media() == []


def test_un_error_de_google_devuelve_las_dos_reservas() -> None:
    f, _, contador = _fotos(google=Google(media=500))
    assert f.foto(CID, usuario="analista-1@cliente.cl") is None
    assert contador.por_mes[MES] == 0
    assert contador.por_mes[F.clave_de_usuario("analista-1@cliente.cl", AHORA)] == 0


def test_la_clave_de_la_cuenta_no_guarda_el_correo() -> None:
    clave = F.clave_de_usuario("analista-1@cliente.cl", AHORA)
    assert "analista-1" not in clave and "cliente" not in clave and "/" not in clave
    assert clave.startswith("usuario-2026-11-19-")


def test_un_lugar_sin_foto_se_recuerda_y_no_se_vuelve_a_preguntar() -> None:
    t = {"ahora": AHORA}
    f, google, _ = _fotos(google=Google(cuerpo={}), reloj=lambda: t["ahora"])
    for _ in range(20):
        assert f.foto(CID, usuario="analista-1@cliente.cl") is None
    assert len(google.peticiones) == 1
    # Pasado el plazo corto de una falla, «sin foto» se sigue recordando.
    t["ahora"] += F.SEGUNDOS_DE_NEGATIVO_POR_FALLA + 1
    f.foto(CID, usuario="analista-1@cliente.cl")
    assert len(google.peticiones) == 1
    t["ahora"] += F.SEGUNDOS_DE_NEGATIVO
    f.foto(CID, usuario="analista-1@cliente.cl")
    assert len(google.peticiones) == 2


def test_una_falla_de_google_se_recuerda_poco() -> None:
    t = {"ahora": AHORA}
    f, google, _ = _fotos(google=Google(detalle=503), reloj=lambda: t["ahora"])
    f.foto(CID, usuario="analista-1@cliente.cl")
    f.foto(CID, usuario="analista-1@cliente.cl")
    assert len(google.peticiones) == 1
    t["ahora"] += F.SEGUNDOS_DE_NEGATIVO_POR_FALLA + 1
    f.foto(CID, usuario="analista-1@cliente.cl")
    assert len(google.peticiones) == 2
    assert F.SEGUNDOS_DE_NEGATIVO_POR_FALLA < F.SEGUNDOS_DE_NEGATIVO


def test_la_ruta_cuenta_por_el_correo_de_quien_pide() -> None:
    from segunlaia.api.panel.app import create_panel_app
    from segunlaia.api.panel.logos import CatalogoLogos
    from segunlaia.api.panel.store import PanelStoreEstatico
    from tests.api.panel.altas_falsas import resolutor_del_equipo_y_altas
    from tests.api.panel.datos_panel import DATOS

    f, _, contador = _fotos(por_dia=2)
    app = create_panel_app(
        PanelStoreEstatico(DATOS), logos=CatalogoLogos(),
        token_verifier=lambda t: {"email": "miembro-1@ejemplo.org", "email_verified": True},
        resolutor=resolutor_del_equipo_y_altas([]), fotos=f)
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer t"})
    vistas_ = [c.get(f"/api/foto-lugar/{CID}").json()["foto"] for _ in range(3)]
    assert [v is not None for v in vistas_] == [True, True, False]
    assert contador.por_mes[F.clave_de_usuario("miembro-1@ejemplo.org", AHORA)] == 2 * PRECIO


@pytest.mark.parametrize("crudo, esperado", [
    (None, F.FOTOS_POR_USUARIO_DIA), ("", F.FOTOS_POR_USUARIO_DIA),
    ("25", 25), ("0", 0), ("-3", F.FOTOS_POR_USUARIO_DIA),
    ("muchas", F.FOTOS_POR_USUARIO_DIA)])
def test_el_tope_por_cuenta_se_lee_del_entorno(crudo, esperado) -> None:
    env = {} if crudo is None else {F.VARIABLE_FOTOS_USUARIO: crudo}
    assert F.fotos_por_usuario_del_entorno(env) == esperado


def test_nadie_agota_el_mes_en_menos_de_15_dias() -> None:
    """La cifra del hallazgo: el tope del mes son 2.000 fotos y se agotaba
    en minutos. Con el tope global del día, ni con muchas cuentas ni sin
    ninguna se gasta más de 1/15 del mes en un día."""
    fotos_del_mes = F.micro(F.TOPE_POR_OMISION_USD) // F.micro(F.PRECIO_FOTO_USD)
    assert fotos_del_mes == 2000
    f, _, _ = _fotos()
    assert f.tope_dia * 15 <= f.tope


def test_el_servicio_toma_el_tope_por_cuenta_del_entorno() -> None:
    f = F.del_entorno(
        {F.VARIABLE_LLAVE: "llave-falsa", F.VARIABLE_FOTOS_USUARIO: "25"},
        bq_cliente=None, proyecto="p", dataset="d",
        firestore_desde=lambda base: object())
    assert f is not None
    assert f.tope_usuario == 25 * PRECIO


# ── Ajustes de la auditoría (2026-11-24) ─────────────────────────────────


@pytest.mark.parametrize("url", [
    "https://www.google.com\\@ejemplo.cl/maps/dir//x",
    "https://www.google.com@ejemplo.cl/maps/dir//x",
    "https://usuario@www.google.com/maps/dir//x",
    "https://www.google.com/maps\\..\\x",
])
def test_como_llegar_rechaza_barra_invertida_y_arroba_en_la_autoridad(url) -> None:
    assert not V._es_enlace_de_maps(url)


def test_la_arroba_de_las_coordenadas_de_maps_sigue_pasando() -> None:
    assert V._es_enlace_de_maps("https://www.google.com/maps/place/Lugar/@-33.4,-70.6,15z")


def test_con_el_dia_agotado_no_se_pregunta_ni_el_detalle() -> None:
    """Auditoría: alcanzado el tope del día se recuerda (como el mes) y se
    corta ANTES de Place Details."""
    f, google, _ = _fotos_con_dia(F.PRECIO_FOTO_USD)
    assert f.foto(CID) is not None
    assert f.foto(CID) is None           # aquí se descubre el tope
    antes = len(google.peticiones)
    for _ in range(10):
        assert f.foto(CID) is None
    assert len(google.peticiones) == antes
    assert f.mostrable(CID) is False


def test_el_dia_agotado_se_olvida_al_dia_siguiente() -> None:
    t = {"ahora": AHORA}
    f, google, _ = _fotos_con_dia(F.PRECIO_FOTO_USD, reloj=lambda: t["ahora"])
    f.foto(CID)
    f.foto(CID)
    t["ahora"] += 86_400
    assert f.mostrable(CID) is True
    assert f.foto(CID) is not None
