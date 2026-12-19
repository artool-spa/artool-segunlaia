"""El panel dentro del back-office, MIRADO en Chrome (`interno_arnes_panel.mjs`).

Delante del panel va un balanceador falso que hace lo mismo que el de verdad:
`/m/x/*` llega al panel SIN el prefijo; `/comun/*` y `/yo` son del back-office
(acá, falsos); cualquier otra cosa es un 404 del back-office.

* Con `PREFIJO_BASE=/m/x` el navegador no pide NADA fuera del prefijo, salvo la
  cabecera común y la identidad del back-office.
* La grilla de rubros suma una columna desde 1440 px (`COLUMNA_EXTRA`).
* El panel completa el rubro y la marca en el evento `cabecera:medicion`.
* Sin la cabecera común (no cargó), el panel sigue con la suya.
* El sitio público, en cambio, no cambia: ninguna petición a la cabecera común,
  la lista sigue en una columna y la cabecera es la de siempre.

Sin `node` o sin Chrome se salta; `PANEL_INTERNO_NAV=exigir` lo vuelve fallo.
`PANEL_INTERNO_CAPTURAS=<dir>` guarda capturas.
"""
from __future__ import annotations

import json
import os
import shutil
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import pytest
import uvicorn

from segunlaia.api.panel import store
from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.navegador import chrome as _chrome
from tests.api.navegador import correr
from tests.api.panel import datos_ficha as F

RAIZ = Path(__file__).resolve().parents[3]
ARNES = Path(__file__).parent / "interno_arnes_panel.mjs"
EXIGIR = os.environ.get("PANEL_INTERNO_NAV") == "exigir"
CAPTURAS = os.environ.get("PANEL_INTERNO_CAPTURAS")
PREFIJO = "/m/x"
#: Desde este ancho de pantalla la grilla interna de rubros suma una columna.
COLUMNA_EXTRA = 1440
#: Columnas de la grilla interna por ancho (ver `rubros.css`).
COLUMNAS = {390: 1, 620: 1, 621: 2, 900: 2, 901: 3, 1199: 3, 1200: 4, 1439: 4, 1440: 5, 1600: 5}
#: Lo único que el panel interno pide fuera de su prefijo.
FUERA_DEL_PREFIJO = {"/comun/cabecera.js", "/comun/base.css", "/yo", "/api/mediciones"}
PERMISOS = ["panel.ver", "avance.ver"]
CABECERA_FALSA = (
    "window.Cabecera = { montar: function (o) { window.__montada = { medicion: o.medicion,"
    " seccion: o.seccion, permisos: o.permisos, ubicacion: o.ubicacion(), token: o.token(),"
    " alSalir: typeof o.alSalir };"
    " var d = document.createElement('div'); d.id = 'cabecera-falsa'; d.textContent = 'Cabecera';"
    " document.body.prepend(d); } };")


def _falta(que: str):
    msg = f"No se pudo MIRAR el panel interno: falta {que}. PANEL_INTERNO_NAV=exigir lo convierte en fallo."
    if EXIGIR:
        pytest.fail(msg)
    pytest.skip(msg)


class Balanceador:
    """El balanceador del back-office, en chico. Anota cada ruta que recibe."""

    def __init__(self, panel, prefijo: str, *, cabecera: bool) -> None:
        self.panel, self.prefijo, self.cabecera = panel, prefijo, cabecera
        self.vistas: list[str] = []

    async def _responder(self, send, codigo: int, tipo: str, cuerpo: bytes) -> None:
        await send({"type": "http.response.start", "status": codigo,
                    "headers": [(b"content-type", tipo.encode())]})
        await send({"type": "http.response.body", "body": cuerpo})

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.panel(scope, receive, send)
        ruta = scope["path"]
        self.vistas.append(ruta)
        if not self.prefijo:
            return await self.panel(scope, receive, send)
        if ruta.startswith(self.prefijo + "/"):
            resto = ruta[len(self.prefijo):]
            return await self.panel({**scope, "path": resto, "raw_path": resto.encode()}, receive, send)
        if ruta == "/comun/cabecera.js" and self.cabecera:
            return await self._responder(send, 200, "text/javascript", CABECERA_FALSA.encode())
        if ruta == "/comun/base.css" and self.cabecera:
            return await self._responder(send, 200, "text/css", b"")
        if ruta == "/yo":
            return await self._responder(send, 200, "application/json",
                                         json.dumps({"permisos": PERMISOS}).encode())
        return await self._responder(send, 404, "text/plain", b"no")


def _panel(prefijo: str, interno: bool, publico: bool):
    return create_panel_app(
        PanelStoreEstatico(F.datos()), logos=CatalogoLogos(),
        token_verifier=lambda _t: {"email": "local@ejemplo.org", "email_verified": True},
        resolutor=F.resolutor_del_equipo_y_altas(()),
        servir_front=True, jerarquia=F.jerarquia(), oficiales=F.Oficiales(),
        store_confiabilidad=PanelStoreEstatico(F.datos_de_confiabilidad()),
        store_recomendacion=PanelStoreEstatico(F.datos_de_recomendacion()),
        portada_publica=publico, prefijo_base=prefijo, modo_interno=interno)


@contextmanager
def _servidor(app):
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error"))
    hilo = threading.Thread(target=server.run, daemon=True)
    hilo.start()
    try:
        limite = time.monotonic() + 30
        while time.monotonic() < limite and not (server.started and server.servers):
            time.sleep(0.05)
        yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    finally:
        server.should_exit = True
        hilo.join(timeout=20)


def mirar(prefijo: str, *, interno: bool, publico: bool = False, cabecera: bool = True,
          capturas: str | None = None) -> tuple[dict, list[str]]:
    if not shutil.which("node"):
        _falta("`node` en el PATH")
    if not _chrome():
        _falta("un Chrome/Chromium instalado")
    lb = Balanceador(_panel(prefijo, interno, publico), prefijo, cabecera=cabecera)
    with _servidor(lb) as origen:
        args = ["node", str(ARNES), f"{origen}{prefijo}/panel", _chrome(), F.BID, F.CID]
        if capturas:
            Path(capturas).mkdir(parents=True, exist_ok=True)
            args += ["--capturas", capturas]
        proc = correr(args, cwd=RAIZ, capture_output=True, text=True, timeout=300)
    if proc.returncode != 0:
        raise AssertionError(f"el arnés no pudo mirar el panel:\n{proc.stderr[-3000:]}")
    return json.loads(proc.stdout), lb.vistas


@pytest.fixture(scope="module")
def interno():
    # El fixture trae a Universidades, que ya no es candidata: se le da la marca.
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(store, "CATEGORIAS_CANDIDATAS", (*store.CATEGORIAS_CANDIDATAS, F.UCID))
        return mirar(PREFIJO, interno=True,
                     capturas=f"{CAPTURAS}/interno" if CAPTURAS else None)


@pytest.fixture(scope="module")
def sin_cabecera():
    return mirar(PREFIJO, interno=True, cabecera=False)


@pytest.fixture(scope="module")
def publico():
    return mirar("", interno=False, publico=True,
                 capturas=f"{CAPTURAS}/publico" if CAPTURAS else None)


# ── Con prefijo ──────────────────────────────────────────────────────────

def test_el_recorrido_llega_a_cada_pantalla_sin_errores(interno) -> None:
    v, _ = interno
    assert (v["lista"], v["rubro"], v["ficha"], v["respuestas"]) == (True, True, True, True), v
    assert v["errores"] == []


def test_ninguna_peticion_fuera_del_prefijo(interno) -> None:
    v, vistas = interno
    for cuales in (v["pedidos"], vistas):
        fuera = sorted({p for p in cuales if not p.startswith(PREFIJO + "/")} - FUERA_DEL_PREFIJO)
        assert fuera == [], fuera
    # Y el recorrido pidió de todo: datos, estáticos y la figura de las plataformas.
    for esperado in (f"{PREFIJO}/api/categorias", f"{PREFIJO}/api/categorias/orden",
                     f"{PREFIJO}/static/app.js", f"{PREFIJO}/static/iconos.svg",
                     f"{PREFIJO}/auth/config", f"{PREFIJO}/static/outfit.woff2"):
        assert esperado in v["pedidos"], (esperado, v["pedidos"])
    assert any(p.startswith(f"{PREFIJO}/api/marca/{F.BID}/respuestas") for p in v["pedidos"]), v["pedidos"]


def test_la_cabecera_comun_se_monta_con_la_medicion_y_los_permisos(interno) -> None:
    c = interno[0]["cabecera"]
    assert c["modo"] == "interno" and c["comun"] == "comun"
    # En el modo local no hay sesión que cerrar: sin «Salir».
    assert c["montada"] == {"medicion": "x", "seccion": "panel", "permisos": PERMISOS,
                            "ubicacion": {"rubro": None, "marca": None}, "token": "local",
                            "alSalir": "undefined"}
    assert c["propiaVisible"] is False
    assert "Herramienta interna." in c["pie"]


def test_el_panel_completa_rubro_y_marca_en_el_cambio_de_medicion(interno) -> None:
    v, _ = interno
    assert v["cambioEnLista"] == {"desde": "a", "hasta": "b", "rubro": None, "marca": None}
    assert v["cambioEnRubro"] == {"desde": "a", "hasta": "b", "rubro": F.CID, "marca": None}
    assert v["cambioEnFicha"] == {"desde": "a", "hasta": "b", "rubro": F.CID, "marca": F.BID}


@pytest.mark.parametrize("w", sorted(COLUMNAS))
def test_la_grilla_suma_una_columna_desde_el_ancho_acordado(interno, w) -> None:
    v, _ = interno
    assert v["columnas"][str(w)] == COLUMNAS[w], v["columnas"]
    assert v["desborde"][str(w)] <= 0, v["desborde"]


def test_la_columna_extra_aparece_justo_en_el_corte(interno) -> None:
    col = interno[0]["columnas"]
    assert col[str(COLUMNA_EXTRA)] == col[str(COLUMNA_EXTRA - 1)] + 1, col


def test_la_lista_interna_dice_cuantas_marcas_tiene_cada_rubro(interno) -> None:
    cuantas = interno[0]["cabecera"]["cuantas"]
    assert cuantas and all(x.endswith(("marca", "marcas")) for x in cuantas), cuantas


def test_en_las_respuestas_queda_el_volver_del_panel(interno) -> None:
    assert interno[0]["volverVisible"] is True


# Fixture: Banca se publica, Universidades es candidata y Administradoras de
# inversión no es ninguna de las dos (`store.publicacion_de`).
MARCAS_ESPERADAS = {F.CID: (["cg-publicado"], "solid"), F.UCID: (["cg-candidato"], "dashed"),
                    F.INVERSIONES: ([], "none")}


def test_la_grilla_interna_marca_publicados_y_candidatos(interno) -> None:
    filas = {f["categoria"]: f for f in interno[0]["publicacion"]["filas"]}
    assert set(filas) == set(MARCAS_ESPERADAS), filas
    for cid, (clases, borde) in MARCAS_ESPERADAS.items():
        assert (filas[cid]["clases"], filas[cid]["borde"]) == (clases, borde), filas[cid]
    # Tres fondos distintos: publicado, candidato (gris neutro) y sin marca.
    pub, cand, resto = (filas[c]["fondo"] for c in MARCAS_ESPERADAS)
    assert len({pub, cand, resto}) == 3, (pub, cand, resto)


def test_la_grilla_interna_lleva_la_leyenda(interno) -> None:
    assert interno[0]["publicacion"]["leyenda"] == ["Publicado", "Candidato a publicar"]


# ── Sin la cabecera común ────────────────────────────────────────────────

def test_sin_la_cabecera_comun_el_panel_sigue_con_la_suya(sin_cabecera) -> None:
    v, vistas = sin_cabecera
    assert v["ficha"] and v["errores"] == []
    c = v["cabecera"]
    assert c["comun"] is None and c["montada"] is None
    assert c["propiaVisible"] is True and c["enlacesPublicos"] == 0
    fuera = sorted({p for p in vistas if not p.startswith(PREFIJO + "/")} - FUERA_DEL_PREFIJO)
    assert fuera == []
    # Aunque no haya cabecera, el panel completa el evento (lo puede emitir otro).
    assert v["cambioEnFicha"]["marca"] == F.BID


# ── El sitio público no cambia ───────────────────────────────────────────

def test_el_publico_no_pide_nada_del_back_office(publico) -> None:
    v, vistas = publico
    assert v["errores"] == []
    assert not any(p.startswith("/comun/") or p == "/yo" or p.startswith("/m/") for p in vistas), vistas
    assert "/static/app.js" in v["pedidos"]


def test_el_publico_no_marca_ningun_rubro_ni_lleva_leyenda(publico) -> None:
    p = publico[0]["publicacion"]
    assert p["filas"], "sin filas no se prueba nada"
    assert all(f["clases"] == [] and f["borde"] == "none" for f in p["filas"]), p["filas"]
    assert p["leyenda"] == []


def test_el_publico_conserva_lista_cabecera_y_evento(publico) -> None:
    v, _ = publico
    assert set(v["columnas"].values()) == {1}, v["columnas"]
    c = v["cabecera"]
    assert c["modo"] is None and c["comun"] is None and c["propiaVisible"] is True
    assert c["cuantas"] == []
    assert v["cambioEnFicha"] == {"desde": "a", "hasta": "b", "rubro": None, "marca": None}
