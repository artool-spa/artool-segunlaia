"""El panel dentro del back-office: prefijo base y modo interno.

* Sin `PREFIJO_BASE` ni `MODO_INTERNO`, el panel público es idéntico al de
  antes (el HTML servido es la plantilla con el nombre y las huellas, nada más).
* Con prefijo, toda dirección de la raíz del HTML pasa al prefijo, salvo la
  cabecera común del back-office, que es de la raíz a propósito.
* El modo interno: solo cuentas del dominio, sin acceso propio (puerta,
  portada, cookie) y con `GET /api/universo` (contrato K4).
* El front tiene UNA salida a la red (`pedirCrudo`): ningún `fetch` fuera de
  ella, y ninguna dirección de `/static/` sin `aBase`.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel import app as app_mod
from segunlaia.api.panel import nombre as nombre_mod
from segunlaia.api.panel.app import (create_panel_app, index_renderizado,
                                     interno_del_entorno, validar_prefijo)

ESTATICOS = Path(app_mod.__file__).resolve().parent / "static"
PREFIJO = "/m/2026-11"


# ── El HTML ──────────────────────────────────────────────────────────────

def _como_antes() -> str:
    """El HTML que el panel servía antes del prefijo y del modo interno: la
    plantilla con el nombre del panel y la huella de cada estático. Escrito
    acá, aparte del servidor, para que un cambio en `index_renderizado` que
    toque el sitio público se vea."""
    crudo = (ESTATICOS / "index.html").read_text(encoding="utf-8")
    pagina = crudo.replace(nombre_mod.HUECO_EN_LA_PLANTILLA, nombre_mod.NOMBRE_DEL_PANEL)
    for archivo in ("app.js", "styles.css", "rubros.js", "rubros.css", "tutorial.js",
                    "precarga.js", "respuestas.js", "citas.js"):
        pagina = pagina.replace(
            f'"/static/{archivo}"',
            f'"/static/{archivo}?v={app_mod.version_de_estatico(archivo)}"')
    return pagina


def test_sin_prefijo_ni_modo_interno_el_html_es_el_de_antes() -> None:
    assert index_renderizado() == _como_antes()
    assert index_renderizado("", False) == _como_antes()


def test_el_html_con_prefijo_no_deja_ninguna_direccion_de_la_raiz() -> None:
    html = index_renderizado(PREFIJO, False)
    raiz = re.findall(r'\b(?:href|src)="(/[^"]*)"', html)
    assert raiz, "la plantilla no trae direcciones: el test no mira nada"
    fuera = [d for d in raiz if not d.startswith(PREFIJO + "/")]
    assert fuera == [], fuera
    assert f'window.PANEL_BASE = "{PREFIJO}";' in html
    # Con prefijo pero sin modo interno: nada de la cabecera común.
    assert "/comun/" not in html and "PANEL_INTERNO" not in html


def test_el_html_interno_trae_la_cabecera_comun_en_la_raiz() -> None:
    html = index_renderizado(PREFIJO, True)
    assert '<html lang="es-CL" data-modo="interno">' in html
    assert '<link rel="stylesheet" href="/comun/base.css">' in html
    assert '<script src="/comun/cabecera.js" defer></script>' in html
    assert "window.PANEL_INTERNO = true;" in html
    # base.css antes de las hojas del panel: si chocan, manda el panel.
    assert html.index("/comun/base.css") < html.index(f"{PREFIJO}/static/styles.css")
    # Fuera del prefijo, SOLO la cabecera común.
    raiz = re.findall(r'\b(?:href|src)="(/[^"]*)"', html)
    fuera = sorted(d for d in raiz if not d.startswith(PREFIJO + "/"))
    assert fuera == ["/comun/base.css", "/comun/cabecera.js"], fuera


def test_el_html_interno_no_trae_aviso_de_cookies_ni_pie_publico() -> None:
    html = index_renderizado(PREFIJO, True)
    assert "cookies.js" not in html
    assert "data-cookies-abrir" not in html and "/privacidad" not in html
    assert "Herramienta interna." in html


def test_ningun_texto_interno_nombra_el_proceso() -> None:
    """Lo que el modo interno agrega a la pantalla no lleva DEC, rutas ni el
    nombre interno del proyecto."""
    js =(ESTATICOS / "app.js").read_text(encoding="utf-8")
    textos = [app_mod.PIE_INTERNO] + [
        m.group(1) for m in re.finditer(r'^const TEXTO_SIN_(?:SESION|ACCESO)_INTERN[OA] = "([^"]+)";', js, re.M)]
    assert len(textos) == 3, textos
    rubros = (ESTATICOS / "rubros.js").read_text(encoding="utf-8")
    textos.append(re.search(r'"cg-cuantas", `([^`]+)`', rubros).group(1))
    textos.append(re.search(r'`Medición de \$\{medicion\}\.`', rubros).group(0))
    for t in textos:
        assert not re.search(r"DEC-|segunlaia|\.py\b|\.css\b|\.js\b|/m/|/comun", t, re.I), t


@pytest.mark.parametrize("malo", ["/m/2026-11/", "m/2026-11", "/M/2026", "/m//x", "/m/x y"])
def test_un_prefijo_mal_escrito_no_deja_arrancar(malo) -> None:
    with pytest.raises(ValueError):
        validar_prefijo(malo)
    with pytest.raises(ValueError):
        interno_del_entorno({"PREFIJO_BASE": malo})


def test_las_variables_del_entorno() -> None:
    assert interno_del_entorno({}) == {"prefijo_base": "", "modo_interno": False}
    assert interno_del_entorno({"PREFIJO_BASE": PREFIJO, "MODO_INTERNO": "1"}) == {
        "prefijo_base": PREFIJO, "modo_interno": True}
    assert interno_del_entorno({"MODO_INTERNO": "0"})["modo_interno"] is False
    with pytest.raises(ValueError):
        interno_del_entorno({"MODO_INTERNO": "si"})


# ── El servidor ──────────────────────────────────────────────────────────

class _Store:
    """Un store falso con lo que el universo lee: `ranking()`."""

    categorias_listadas = None
    categorias_publicadas = None

    def __init__(self, filas):
        self._filas = filas

    def ranking(self, category_id=None):
        return [dict(f) for f in self._filas
                if category_id is None or f["category_id"] == category_id]


FILAS = [
    {"brand_id": "zeta", "category_id": "banca", "nombre": "Zeta"},
    # En dos rubros (y en desorden): la lista trae los dos, ordenados por id.
    {"brand_id": "alfa", "category_id": "seguros", "nombre": "Alfa"},
    {"brand_id": "alfa", "category_id": "banca", "nombre": "Alfa"},
    {"brand_id": "beta", "category_id": "isapres", "nombre": "Beta"},
    # Sin menciones en las tres dimensiones: no se ve, no está en el universo.
    {"brand_id": "muda", "category_id": "afp", "nombre": "Muda", "sin_menciones": True},
]


def _verificador(token: str) -> dict:
    correo = {"artool": "analista-1@ejemplo.org", "externo": "cliente@ejemplo.com"}[token]
    return {"email": correo, "email_verified": True}


class _ConRolPanel:
    def roles_de(self, correo):
        from segunlaia.api.roles import ROL_PANEL

        return frozenset({ROL_PANEL})


def _app(modo_interno=True, prefijo=PREFIJO, filas=FILAS, **kw):
    st = _Store(filas)
    return create_panel_app(
        st, store_confiabilidad=_Store(filas), store_recomendacion=_Store(filas),
        token_verifier=_verificador, resolutor=_ConRolPanel(),
        solo_hosts_internos=True, hosts_portada_publica=("publico.ejemplo",),
        prefijo_base=prefijo, modo_interno=modo_interno, **kw)


def _get(app, ruta, token="artool", **kw):
    c = TestClient(app, base_url="https://backoffice.ejemplo")
    h = {"Authorization": f"Bearer {token}"} if token else {}
    return c.get(ruta, headers=h, follow_redirects=False, **kw)


def test_universo_con_un_store_falso() -> None:
    r = _get(_app(), "/api/universo")
    assert r.status_code == 200, r.text
    assert r.json() == {
        "rubros": ["banca", "isapres", "seguros"],
        "marcas": {"alfa": ["banca", "seguros"], "beta": ["isapres"], "zeta": ["banca"]},
    }


def test_universo_sigue_al_store_y_no_a_una_lista() -> None:
    """Otro store, otro universo: las cifras salen de `ranking()`."""
    otras = [{"brand_id": "solo", "category_id": "mineria", "nombre": "Solo"}]
    assert _get(_app(filas=otras), "/api/universo").json() == {
        "rubros": ["mineria"], "marcas": {"solo": ["mineria"]}}


def test_universo_una_marca_en_dos_rubros_trae_la_lista_de_los_dos() -> None:
    filas = [{"brand_id": "doble", "category_id": "seguros", "nombre": "Doble"},
             {"brand_id": "doble", "category_id": "banca", "nombre": "Doble"}]
    marcas = _get(_app(filas=filas), "/api/universo").json()["marcas"]
    assert marcas == {"doble": ["banca", "seguros"]}


def test_universo_exige_sesion_del_dominio() -> None:
    app = _app()
    assert _get(app, "/api/universo", token=None).status_code == 401
    assert _get(app, "/api/universo", token="externo").status_code == 403


def test_universo_no_existe_fuera_del_modo_interno() -> None:
    assert _get(_app(modo_interno=False), "/api/universo").status_code == 404


def test_en_el_modo_interno_no_entra_una_cuenta_de_fuera_aunque_tenga_el_rol() -> None:
    assert _get(_app(), "/api/grilla", token="externo").status_code == 403
    assert _get(_app(), "/api/grilla", token="artool").status_code == 200
    # Fuera del modo interno, la misma cuenta con el rol entra (la regla de siempre).
    assert _get(_app(modo_interno=False), "/api/grilla", token="externo").status_code == 200


@pytest.mark.parametrize("ruta", ["/auth/puerta", "/acceso", "/privacidad", "/landing/cookies.js"])
def test_el_modo_interno_no_tiene_acceso_propio_ni_portada(ruta) -> None:
    assert _get(_app(), ruta).status_code == 404
    c = TestClient(_app(), base_url="https://backoffice.ejemplo")
    assert c.post("/auth/portada", headers={"Authorization": "Bearer artool"}).status_code in (404, 405)


def test_fuera_del_modo_interno_la_puerta_sigue() -> None:
    assert _get(_app(modo_interno=False), "/auth/puerta").status_code == 200


def test_la_raiz_y_la_barra_llevan_al_panel_con_prefijo() -> None:
    app = _app()
    r = _get(app, "/", token=None)
    assert r.status_code == 302 and r.headers["location"] == f"{PREFIJO}/panel"
    r = _get(app, "/panel/", token=None)
    assert r.status_code == 308 and r.headers["location"] == f"{PREFIJO}/panel"
    # Sin prefijo, como siempre.
    r = _get(_app(modo_interno=False, prefijo=""), "/panel/", token=None)
    assert r.headers["location"] == "/panel"


def test_el_panel_interno_sirve_el_html_interno() -> None:
    r = _get(_app(), "/panel", token=None)
    assert r.status_code == 200
    assert 'data-modo="interno"' in r.text and f"{PREFIJO}/static/app.js?v=" in r.text


def test_el_sitio_publico_sirve_el_html_de_antes() -> None:
    from segunlaia.api.panel import identidad as identidad_mod

    app = create_panel_app(_Store(FILAS), token_verifier=_verificador,
                           resolutor=_ConRolPanel(), portada_publica=True)
    c = TestClient(app, base_url="https://publico.ejemplo")
    r = c.get("/panel")
    assert r.status_code == 200
    esperado = identidad_mod.con_origen(_como_antes(), r.request)
    assert r.text == esperado


# ── El front: una sola salida a la red ───────────────────────────────────

JS = ("app.js", "rubros.js", "respuestas.js", "tutorial.js", "precarga.js", "citas.js")


def _sin_comentarios(js: str) -> str:
    js = re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group(0).count("\n"), js, flags=re.S)
    return re.sub(r"(?m)^\s*//.*$", "", js)


def _cuerpo_de(js: str, funcion: str) -> tuple[int, int]:
    ini = js.index(f"function {funcion}(")
    fin = js.index("\n}\n", ini)
    return ini, fin


def test_ningun_fetch_fuera_de_pedir_crudo() -> None:
    llamadas = []
    for nombre in JS:
        js = _sin_comentarios((ESTATICOS / nombre).read_text(encoding="utf-8"))
        for m in re.finditer(r"\bfetch\s*\(", js):
            llamadas.append((nombre, m.start(), js))
    assert len(llamadas) == 1, [(n, p) for n, p, _ in llamadas]
    nombre, pos, js = llamadas[0]
    ini, fin = _cuerpo_de(js, "pedirCrudo")
    assert nombre == "app.js" and ini < pos < fin


def test_ningun_fetch_con_ruta_literal_de_la_raiz() -> None:
    for nombre in JS:
        js = _sin_comentarios((ESTATICOS / nombre).read_text(encoding="utf-8"))
        assert not re.search(r"""\bfetch\s*\(\s*["'`]/""", js), nombre


def test_las_direcciones_de_estaticos_pasan_por_abase() -> None:
    for nombre in JS:
        js = _sin_comentarios((ESTATICOS / nombre).read_text(encoding="utf-8"))
        for linea in js.splitlines():
            if re.search(r"""["'`]/static/""", linea):
                assert "aBase(" in linea, (nombre, linea.strip())


def test_las_fuentes_se_piden_relativas_a_la_hoja() -> None:
    css = (ESTATICOS / "rubros.css").read_text(encoding="utf-8")
    assert 'url("/' not in css
