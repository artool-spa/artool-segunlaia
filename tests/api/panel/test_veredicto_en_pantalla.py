"""El veredicto de la invariante, dicho en pantalla con lo que de verdad se
comprobó.

**El problema que este archivo persigue.** `store.resumir_invariante`
devuelve un booleano y el panel lo publica. Mientras ese booleano
empaquetaba dos propiedades distintas bajo un nombre genérico —«la
invariante se cumple»— el rótulo era imposible de comprobar: no se podía
decidir, leyendo la consulta, si lo que afirmaba era verdad. Al salir del
veredicto la condición del markdown (ver el docstring de
`resumir_invariante`), lo que queda afirmado es UNA cosa, y el rótulo tiene
que decir exactamente esa:

    el `pos_char` de cada mención cae sobre su propia mención,
    o sea `SUBSTR(answer_text, pos_char, LENGTH(mencion)) = mencion`

De ahí salen las dos propiedades que persigue este archivo, y son dos:

1. **El rótulo y el veredicto dicen lo mismo, y ese mismo es lo que se
   midió.** El texto se deriva en el servidor de la MISMA fila que trae el
   booleano. Un rótulo compuesto en el front sería una segunda copia del
   criterio, y dos copias del mismo criterio es cómo el rótulo termina
   afirmando algo distinto de lo que la consulta comprobó.
2. **Y lo que afirma es ANGOSTO.** «La medición es sólida» no se puede
   comprobar leyendo nada; «el pos_char de N menciones cae sobre su propia
   mención» se comprueba leyendo la consulta. Por eso hay un test que
   prohíbe la frase ancha y otro que exige que el alcance —qué comprueba y
   qué NO— viaje pegado al chip.

**Y se mira en Chrome, no en un DOM de juguete.** Dos de las condiciones
son de pintura y de secuencia: que el chip se VEA (lo decide la cascada, y
jsdom resuelve por especificidad sin respetar el origen de la hoja del
navegador) y que `/api/validacion` —que corre las invariantes completas
contra BigQuery— NO se pida antes de la primera pantalla. Las dos se miden
sobre lo que el navegador hizo.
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
from fastapi.testclient import TestClient

from segunlaia.api.panel import vistas
from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico, resumir_invariante
from tests.api.navegador import chrome as _chrome
from tests.api.navegador import correr
from tests.api.panel.datos_panel import DATOS

RAIZ = Path(__file__).resolve().parents[3]
ARNES = Path(__file__).parent / "veredicto_arnes_panel.mjs"
EXIGIR = os.environ.get("PANEL_VEREDICTO") == "exigir"

#: La fila MUTANTE que se le hace medir al panel. Las cifras no se parecen a
#: ninguna del repo ni del fixture a propósito: si el rótulo las trajera
#: escritas, o las compusiera el front, buscar la cifra real daría verde
#: igual. Lo que se busca en la pantalla es ESTE número.
MUT_MENCIONES = 90817

MUT_FILA = {
    "menciones": MUT_MENCIONES,
    # Hay markdown en el dato, y el veredicto igual concluye que sí: es la
    # decisión que este cambio fijó. Si volviera a tumbar el veredicto, el
    # chip de abajo saldría en aviso y los tests de la pintura lo dirían.
    "con_sintaxis_de_markdown": 326,
    "offset_que_no_apunta_a_la_mencion": 0,
    "controles_markdown": 11,
    "control_markdown_detectado": 11,
    "controles_offset": 1,
    "control_offset_detectado": 1,
}
MUT_FILA["cada_offset_apunta_a_su_mencion"] = resumir_invariante(MUT_FILA)

assert MUT_FILA["cada_offset_apunta_a_su_mencion"] is True, (
    "la fila mutante tiene que ser una medición CONCLUYENTE: con el "
    "veredicto en False el chip saldría en aviso y lo que se miraría en el "
    "navegador sería la otra rama"
)
assert str(MUT_MENCIONES) not in DATOS["invariante"].values().__str__(), (
    "el mutante coincide con el fixture: buscarlo en la pantalla no "
    "distinguiría «se derivó» de «salió del fixture»"
)


def _verificador_local(_token: str) -> dict:
    """Acepta CUALQUIER token, igual que el modo local del panel.

    El front en modo sin auth manda `"local"`: un verificador que exige un
    token concreto le daría 401 y la pantalla quedaría sin datos — un rojo
    que no habla de este chip.
    """
    return {"email": "local@ejemplo.org", "email_verified": True}


class _StoreQueMide(PanelStoreEstatico):
    """El store del fixture, con la fila mutante como medición.

    Sustituye SOLO `validar_invariante_de_menciones`: todo lo demás —la
    grilla, las categorías— sigue saliendo del fixture, porque la pantalla
    tiene que llegar a pintarse para que el chip tenga dónde aparecer.
    """

    def validar_invariante_de_menciones(self) -> dict:
        return dict(MUT_FILA)


def _app(store=None):
    return create_panel_app(
        store or _StoreQueMide(DATOS),
        logos=CatalogoLogos(),
        token_verifier=_verificador_local,
    )


class _ResolutorPanel:
    def roles_de(self, _correo):
        from segunlaia.api.roles import ROL_PANEL

        return frozenset({ROL_PANEL})


def _cliente(store=None) -> TestClient:
    c = TestClient(_app(store))
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    return c


# ── 1 · El rótulo se DERIVA de la fila medida ─────────────────────────────


class TestElRotuloSigueALaMedicion:
    def test_la_cifra_del_rotulo_sale_de_la_fila_y_no_de_ninguna_constante(
        self,
    ) -> None:
        v = vistas.veredicto_del_offset(MUT_FILA)
        assert str(MUT_MENCIONES) in v["texto"], v

    def test_mover_la_cifra_mueve_el_rotulo(self) -> None:
        """El test que distingue «derivado» de «escrito». Un rótulo fijo
        pasaría el de arriba si alguien hubiera escrito ese número."""
        otra = dict(MUT_FILA, menciones=7)
        otra["cada_offset_apunta_a_su_mencion"] = resumir_invariante(otra)
        assert "7 " in vistas.veredicto_del_offset(otra)["texto"]
        assert str(MUT_MENCIONES) not in vistas.veredicto_del_offset(otra)["texto"]

    def test_la_concordancia_sale_del_dato(self) -> None:
        """«1 menciones caen» se lee como un error del panel, y quien lo lee
        deja de confiar en la cifra que lo acompaña."""
        una = dict(MUT_FILA, menciones=1)
        una["cada_offset_apunta_a_su_mencion"] = resumir_invariante(una)
        assert "1 mención cae" in vistas.veredicto_del_offset(una)["texto"]

    def test_el_rotulo_nombra_la_COLUMNA_que_la_consulta_compara(self) -> None:
        """La condición dura: **lo que el chip afirma tiene que poder
        comprobarse leyendo la consulta que lo calcula.**

        `pos_char` es el nombre de la columna que la consulta compara contra
        la mención. Con ese nombre en el rótulo, cualquiera puede ir a
        `store.validar_invariante_de_menciones`, leer el `SUBSTR` y decidir
        si lo que el panel afirma es verdad. Sin él no puede.
        """
        v = vistas.veredicto_del_offset(MUT_FILA)
        assert "pos_char" in v["texto"], (
            f"el rótulo no nombra la columna que se comparó: {v['texto']!r}")

    @pytest.mark.parametrize(
        "ancha",
        ["la invariante se cumple", "la medición es sólida", "todo está bien",
         "sin problemas", "el panel es confiable"],
    )
    def test_el_rotulo_NO_afirma_nada_que_no_se_pueda_comprobar(
        self, ancha: str
    ) -> None:
        """La frase ancha es peor que el rojo que este cambio vino a sacar.

        El veredicto dejó de exigir `con_sintaxis_de_markdown == 0`. Si el
        chip pasara a decir «la invariante se cumple» a secas, estaría
        afirmando algo MÁS ancho de lo que se comprobó, que es exactamente
        lo que no se puede publicar.
        """
        entero = json.dumps(vistas.veredicto_del_offset(MUT_FILA),
                            ensure_ascii=False).lower()
        assert ancha not in entero, (
            f"el chip afirma «{ancha}», que no se puede comprobar leyendo la "
            f"consulta: {entero}")

    def test_el_alcance_dice_lo_que_el_chip_NO_comprueba(self) -> None:
        """Un chip que afirma sin decir sobre qué predicado invita a leerlo
        más ancho de lo que es. Lo que dejó de cubrirse tiene que estar
        escrito, y tiene que nombrar dónde vive ahora esa protección."""
        detalle = vistas.veredicto_del_offset(MUT_FILA)["detalle"]
        assert "NO dice" in detalle, detalle
        assert "test_el_render_emite_cada_mencion_viva_de_una_pieza" in detalle, (
            "el alcance no nombra dónde vive hoy la protección del render: "
            f"{detalle}")

    def test_una_violacion_se_dice_como_hallazgo_del_DATO(self) -> None:
        mala = dict(MUT_FILA, offset_que_no_apunta_a_la_mencion=12)
        mala["cada_offset_apunta_a_su_mencion"] = resumir_invariante(mala)
        v = vistas.veredicto_del_offset(mala)
        assert v["ok"] is False
        assert "12 de" in v["texto"] and "NO cae" in v["texto"], v

    def test_una_medicion_que_no_concluye_NO_se_dice_como_violacion(self) -> None:
        """Son dos respuestas distintas y confundirlas publica un rojo que
        señala al lugar equivocado: «no se cumple» es un hallazgo sobre el
        dato, «no se pudo comprobar» lo es sobre la medición, y el trabajo
        que hay que hacer en cada caso es de otra persona."""
        vacia = dict(MUT_FILA, menciones=0)
        vacia["cada_offset_apunta_a_su_mencion"] = resumir_invariante(vacia)
        v = vistas.veredicto_del_offset(vacia)
        assert v["ok"] is False
        assert "no se pudo comprobar" in v["texto"], v
        assert "no se miró ninguna mención" in v["texto"], v

        roto = dict(MUT_FILA, control_offset_detectado=0)
        roto["cada_offset_apunta_a_su_mencion"] = resumir_invariante(roto)
        assert "control de offset" in vistas.veredicto_del_offset(roto)["texto"]

    def test_sin_medicion_no_hay_chip(self) -> None:
        """Un chip vacío en la cabecera se lee como «verificado»."""
        assert vistas.veredicto_del_offset({}) is None
        assert vistas.veredicto_del_offset({"menciones": 3}) is None


# ── 2 · El payload lo publica ─────────────────────────────────────────────


class TestLaValidacionPublicaElVeredicto:
    def test_el_veredicto_viaja_con_su_rotulo(self) -> None:
        d = _cliente().get("/api/validacion").json()["invariante_de_menciones"]
        assert d["cada_offset_apunta_a_su_mencion"] is True
        assert str(MUT_MENCIONES) in d["veredicto"]["texto"], d["veredicto"]

    def test_una_cuenta_de_fuera_de_artool_no_recibe_el_veredicto(self) -> None:
        """El chip nombra una columna interna: es un aviso para el equipo.
        Una cuenta de fuera con acceso al panel no lo recibe (el front, sin
        veredicto, no dibuja el chip)."""
        app = create_panel_app(
            PanelStoreEstatico(DATOS), logos=CatalogoLogos(),
            token_verifier=lambda _t: {"email": "cliente@ejemplo.com",
                                       "email_verified": True},
            resolutor=_ResolutorPanel())
        c = TestClient(app)
        c.headers.update({"Authorization": "Bearer x"})
        r = c.get("/api/validacion")
        assert r.status_code == 200
        assert r.json()["invariante_de_menciones"]["veredicto"] is None
        assert "pos_char" not in r.text

    def test_el_nombre_del_veredicto_dejo_de_ser_generico(self) -> None:
        """`invariante_se_cumple` empaquetaba dos propiedades distintas. Al
        salir una, el nombre tenía que dejar de ser genérico o el panel
        publicaría más de lo que comprobó."""
        d = _cliente().get("/api/validacion").json()["invariante_de_menciones"]
        assert "invariante_se_cumple" not in d, (
            "volvió el nombre genérico: un consumidor que lea esa clave va a "
            "creer que el panel comprobó más de lo que comprueba")

    def test_la_cifra_del_markdown_SIGUE_publicada_aunque_no_dictamine(
        self,
    ) -> None:
        """Lo que salió es su peso en el veredicto, no la medición. Que siga
        viajando es lo que permite mirarla sin que tumbe la pantalla."""
        d = _cliente().get("/api/validacion").json()["invariante_de_menciones"]
        assert d["con_sintaxis_de_markdown"] == 326
        assert d["cada_offset_apunta_a_su_mencion"] is True

    def test_el_front_no_compone_el_rotulo(self) -> None:
        """La misma regla que el chip de resaltado omitido: dos sitios
        componiendo la misma frase es cómo el rótulo termina afirmando algo
        distinto de lo que se midió."""
        js = (Path("segunlaia/api/panel/static/app.js")).read_text(encoding="utf-8")
        for pedazo in ("pos_char de", "menciones cae", "no se pudo comprobar"):
            assert pedazo not in js, (
                f"el front compone el rótulo del veredicto ({pedazo!r}): "
                "tiene que recibirlo del servidor")


# ── 3 · VISTO EN CHROME ───────────────────────────────────────────────────


def _falta(que: str):
    msg = (
        f"No se pudo MIRAR la pantalla: falta {que}. Que el chip se vea y que "
        "la validación no se pida antes del contenido lo deciden la cascada y "
        "el navegador, así que no hay sustituto por texto: esto es «no pude "
        "mirar», no «está bien». PANEL_VEREDICTO=exigir lo convierte en fallo."
    )
    if EXIGIR:
        pytest.fail(msg)
    pytest.skip(msg)


@contextmanager
def _servidor(app):
    cfg = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error")
    server = uvicorn.Server(cfg)
    hilo = threading.Thread(target=server.run, daemon=True)
    hilo.start()
    try:
        limite = time.monotonic() + 30
        while time.monotonic() < limite:
            if server.started and server.servers:
                break
            time.sleep(0.05)
        else:  # pragma: no cover - solo si uvicorn no arranca
            raise RuntimeError("uvicorn no arrancó")
        # Puerto 0: lo elige el sistema operativo. Nada de puertos fijos —en
        # esta máquina hay paneles servidos a mano que no se pueden pisar.
        yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}/panel"
    finally:
        server.should_exit = True
        hilo.join(timeout=20)


@pytest.fixture(scope="module")
def visto() -> dict:
    if not shutil.which("node"):
        _falta("`node` en el PATH")
    if not _chrome():
        _falta("un Chrome/Chromium instalado")
    with _servidor(_app()) as url:
        proc = correr(
            ["node", str(ARNES), url, _chrome()],
            cwd=RAIZ, capture_output=True, text=True, timeout=180,
        )
    if proc.returncode != 0:
        raise AssertionError(
            f"el arnés no pudo mirar la pantalla:\n{proc.stderr[-3000:]}")
    return json.loads(proc.stdout)


class TestElChipEnElNavegador:
    """El chip sigue llegando al DOM con la cifra del servidor, pero desde el
    rediseño de «Según la IA» la cabecera NO lo pinta: queda como en el
    diseño."""

    def test_el_arnes_miro_algo(self, visto: dict) -> None:
        """Control del arnés: nace verde y tiene que nacer verde. Sin
        encabezado leído, todo lo de abajo mediría el aire."""
        assert visto["corrida"], visto
        assert visto["veredicto"] is not None, visto

    def test_el_chip_no_se_ve(self, visto: dict) -> None:
        v = visto["veredicto"]
        assert v["seVe"] is False, v

    def test_dice_la_cifra_que_el_SERVIDOR_midio(self, visto: dict) -> None:
        v = visto["veredicto"]
        assert str(MUT_MENCIONES) in (v["texto"] or ""), (
            f"el chip pintado no trae la cifra medida: {v['texto']!r}")
        assert "pos_char" in (v["texto"] or ""), v

    def test_y_NO_dice_que_la_invariante_se_cumple(self, visto: dict) -> None:
        """La condición que hace o rompe esto: el chip no puede afirmar algo
        más ancho de lo que comprobó."""
        texto = (visto["veredicto"]["texto"] or "").lower()
        assert "la invariante se cumple" not in texto, texto
        assert "todo está bien" not in texto, texto

    def test_el_alcance_esta_a_un_hover_y_tambien_para_quien_escucha(
        self, visto: dict
    ) -> None:
        """El `title` no existe para un lector de pantalla, y el alcance es
        justamente lo que impide leer el chip más ancho de lo que es."""
        v = visto["veredicto"]
        assert "NO dice" in (v["title"] or ""), v
        assert "NO dice" in (v["aria"] or ""), v
        assert v["cursor"] == "help", (
            f"nada señala que haya más texto a un hover: {v['cursor']!r}")

    def test_una_medicion_concluyente_NO_se_pinta_como_aviso(
        self, visto: dict
    ) -> None:
        """Control negativo. Un aviso puesto siempre no avisa de nada."""
        assert visto["veredicto"]["aviso"] is False, visto["veredicto"]

    def test_no_compite_con_el_contenido(self, visto: dict) -> None:
        """El panel es para leer marcas y puntajes. El chip declara de qué
        se comprobó el dato; no es contenido."""
        assert visto["veredicto"]["fontPx"] < 14, visto["veredicto"]

    def test_la_validacion_NO_se_pide_antes_de_la_primera_pantalla(
        self, visto: dict
    ) -> None:
        """`/api/validacion` corre las invariantes completas contra BigQuery.
        Delante del contenido sería un round-trip caro por un rótulo de
        cabecera, y el contenido es lo que la gente vino a ver."""
        api = [r for r in visto["rutas"] if "/api/" in r]
        assert any("/api/validacion" in r for r in api), (
            f"el panel nunca pidió la validación: {api}")
        hasta = next(i for i, r in enumerate(api) if "/api/categorias/orden" in r)
        antes = api[: hasta + 1]
        assert not any("/api/validacion" in r for r in antes), (
            f"la validación se pidió antes de la primera pantalla: {api}")

    def test_tampoco_al_bajar_la_pagina(self, visto: dict) -> None:
        t = visto["trasBajar"]
        assert t["desplazamiento"] > 0, (
            f"la página no llegó a bajar, así que esto no preguntó nada: {t}")
        assert t["veredicto"]["seVe"] is False, t["veredicto"]

    def test_en_el_telefono_llega_pero_no_se_ve(self, visto: dict) -> None:
        v = visto["enTelefono"]
        assert v["seVe"] is False, v
        assert str(MUT_MENCIONES) in (v["texto"] or ""), v
