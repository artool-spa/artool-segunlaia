"""la mitad MOSTRAR: las tres variables, en la pantalla.

`RUN_ID`, `MATCHER_VERSION` y `ESCENARIO_PESOS` van fijadas en la
configuración de despliegue versionada (`despliegue/service.panel.yaml`, y eso lo
comprueba `test_despliegue_del_panel.py`) **y** visibles en el panel.

**Fijar impide, mostrar detecta: son complementarias.** Fijarlas en config
versionada impide que un despliegue salga apuntando a una medición distinta
de la que alguien cree. Mostrarlas en pantalla permite *detectar* que eso
igual pasó — por un `--set-env-vars` a mano, por un rollback a una revisión
vieja, por una variable que alguien cambió en la consola. Una sola de las
dos deja un hueco: la primera no avisa cuando se la saltan, la segunda no
evita nada.

De ahí sale la propiedad que este archivo persigue, y es una sola:

    lo que se dibuja es el valor EFECTIVO —el que el store tiene
    configurado— y nunca la constante de `store.py`.

Un rótulo que reimporta la constante muestra siempre lo que el código cree
y jamás lo que el servicio hace: se vería verde justo en el único caso en
que hay algo que detectar. Por eso casi ningún test de acá nombra los
valores reales del repo: se MUEVEN los tres y se mira qué los siguió hasta
la pantalla. Es la misma disciplina de `test_corrida_en_el_encabezado.py`.

**Dónde queda cada una.** `run_id` va en la línea de corrida, que ya lo
declaraba; `matcher` y `pesos` en el bloque de abajo. No se repite `run_id`
en los dos sitios a propósito: un identificador escrito dos veces en la
misma pantalla es un identificador que algún día va a decir dos cosas. Lo
que se exige acá es que **las tres** estén, no en qué nodo.

**Y se mira en Chrome, no en un DOM de juguete.** Las dos condiciones del
rótulo son de pintura: que se vea sin buscarlo —un nodo con `display: none`,
alto cero o bajo el pliegue no detecta nada— y que no compita con el
contenido. Las dos las decide la cascada, y jsdom resuelve por
especificidad sin respetar el origen de la hoja del navegador: es el verde
falso que ya dejó pasar un `[hidden]` que tapaba el panel entero.
"""
from __future__ import annotations

import json
import os
import shutil
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

import pytest
import uvicorn
from fastapi.testclient import TestClient

from segunlaia.api.panel import vistas
from segunlaia.api.panel import __main__ as entrada
from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import (
    ESCENARIO_PESOS,
    EXTRACTOR_VERSION,
    MATCHER_VERSION,
    RUN_ID,
    SUPRESIONES_VERSION,
    PanelStoreEstatico,
)
from tests.api.navegador import chrome as _chrome
from tests.api.navegador import correr
from tests.api.panel.datos_panel import DATOS


def _verificador_local(_token: str) -> dict:
    """Acepta CUALQUIER token, igual que el modo local del panel.

    No sirve el `_verificador_falso` de `datos_panel`, que exige un token
    concreto: el front en modo sin auth manda `"local"` y recibiría 401, y
    la pantalla quedaría sin datos — un rojo que no habla de este rótulo.
    """
    return {"email": "local@ejemplo.org", "email_verified": True}

RAIZ = Path(__file__).resolve().parents[3]
ARNES = Path(__file__).parent / "medicion_arnes_panel.mjs"
EXIGIR = os.environ.get("PANEL_MEDICION") == "exigir"

# Los tres valores MUTANTES. No se parecen a ninguno del repo a propósito:
# si la pantalla los trajera escritos a mano, o reimportara la constante,
# buscar el valor real daría verde igual.
#
# El del matcher pasa de `vistas.LARGO_LEGIBLE` a propósito, para que la
# pantalla tenga que abreviarlo y se pueda comprobar que el valor COMPLETO
# sigue estando a un hover. Los otros dos no lo pasan: las dos ramas tienen
# que verse en la misma pantalla.
MUT_RUN = "zarzaparrilla-v9-20310307"
MUT_MATCHER = "alias-v9+mutante-0f1e2d3c4b5a"
MUT_PESOS = "mutante-Z"

assert len(MUT_MATCHER) > vistas.LARGO_LEGIBLE, (
    "este fixture existe para ejercitar la abreviación: si deja de pasarse "
    "de largo, el caso del valor cortado queda sin mirar")
assert len(MUT_PESOS) <= vistas.LARGO_LEGIBLE
for _m, _real in ((MUT_RUN, RUN_ID), (MUT_MATCHER, MATCHER_VERSION),
                  (MUT_PESOS, ESCENARIO_PESOS)):
    assert _m != _real, "el mutante tiene que diferir del valor del repo"


class _StoreDeMentira(PanelStoreEstatico):
    """El store de BigQuery con los datos del fixture adentro.

    **La firma del constructor es la de `BigQueryPanelStore`, y eso es todo
    el punto.** Lo que se quiere ejercitar es `__main__.construir`, que es
    donde se leen las variables de entorno; swapear la clase deja esa
    lectura intacta y le saca al test la única pieza que necesitaría una
    tabla de BigQuery y una credencial.

    Los defaults son los mismos que los del store real —las constantes de
    `store.py`—, también a propósito: si algún día `construir` dejara de
    pasar uno de los tres, acá entraría la constante y la pantalla mostraría
    el valor del repo en vez del del entorno. O sea, el defecto que esto
    viene a detectar se vería como tal en vez de desaparecer.

    No se llama a `formula_version_de`: este store no consulta nada, así que
    el escenario mutante no tiene que tener fórmula fijada. Lo que
    se mide acá es el transporte del valor hasta la pantalla, no que el
    escenario sea calculable.
    """

    def __init__(
        self,
        client,
        run_id: str = RUN_ID,
        matcher_version: str = MATCHER_VERSION,
        escenario_pesos: str = ESCENARIO_PESOS,
        dimension: str = "",
        confianza_umbral: str = "",
        supresiones_version: str | None = SUPRESIONES_VERSION,
        extractor_version: str = EXTRACTOR_VERSION,
        categorias_listadas: tuple[str, ...] | None = None,
        lista=None,
    ) -> None:
        # `construir` arma un store con la lista (el sitio público) y otro
        # sin ella (los hosts con login); estos tests entran por un host con
        # login. El default no es el del store real a propósito: con
        # `CATEGORIAS_LISTADAS` el fixture no tendría ninguna categoría.
        super().__init__(DATOS, run_id=run_id,
                         categorias_listadas=categorias_listadas, lista=lista)
        self.extractor_version = extractor_version
        self.matcher_version = matcher_version
        self.escenario_pesos = escenario_pesos
        self.dimension = dimension
        self.confianza_umbral = confianza_umbral
        # El default es el de `store.py` y no una cadena vacía
        # como los dos de arriba: para esta columna `None` es un VALOR, el de
        # las filas calculadas antes de que existiera la revisión humana.
        # Con `""` la pantalla se callaría justo en el caso que hay que ver.
        self.supresiones_version = supresiones_version


@contextmanager
def _app_del_entorno(**env: str):
    """La app REAL construida por `__main__.construir`, con un entorno dado.

    Es la cadena entera menos BigQuery: `os.environ` → `construir` → store →
    `vistas.medicion` → payload → front. Las rutas de logos se pasan
    absolutas porque `construir` las resuelve contra el directorio de
    trabajo y este test no puede depender de desde dónde se lance pytest.
    """
    entorno = {
        "BRAND_LOGOS": str(RAIZ / "data" / "brand_logos.yaml"),
        "LOGOS_DIR": str(RAIZ / "assets" / "logos"),
        **env,
    }
    with mock.patch.dict(os.environ, entorno), \
            mock.patch.object(entrada, "BigQueryPanelStore", _StoreDeMentira), \
            mock.patch("google.cloud.bigquery.Client", lambda **_k: object()):
        yield entrada.construir(token_verifier=_verificador_local)


def _payload_del_entorno(**env: str) -> dict:
    with _app_del_entorno(**env) as app:
        c = TestClient(app)
        c.headers.update({"Authorization": "Bearer token-de-prueba"})
        r = c.get("/api/categorias")
        assert r.status_code == 200, r.text
        return r.json()


# ── 1 · La frase, sin el transporte ───────────────────────────────────────


class TestLaFraseSeArmaEnElServidor:
    def test_los_tres_campos_viajan_con_su_rotulo_y_su_valor(self) -> None:
        m = vistas.medicion("mat-1", "pes-1", "sup-3+abcdef012345")
        assert [c["clave"] for c in m["campos"]] == [
            "matcher_version", "escenario_pesos", "supresiones_version"]
        assert [c["valor"] for c in m["campos"]] == [
            "mat-1", "pes-1", "sup-3+abcdef012345"]
        assert m["faltan"] == []

    def test_sin_supresiones_siguen_viajando_los_otros_dos(self) -> None:
        """Un store que no sabe declarar la versión —el estático del modo
        demo— no puede tumbar las dos que sí sabe declarar."""
        m = vistas.medicion("mat-1", "pes-1")
        assert [c["clave"] for c in m["campos"]] == [
            "matcher_version", "escenario_pesos"]
        assert m["faltan"] == ["supresiones_version"]

    def test_un_valor_corto_no_se_abrevia(self) -> None:
        c = vistas.medicion("x" * vistas.LARGO_LEGIBLE, "D")["campos"][0]
        assert c["breve"] == c["valor"]
        assert c["abreviado"] is False

    def test_un_valor_largo_se_abrevia_PERO_el_completo_viaja_igual(self) -> None:
        """Truncar sin salida al valor entero convierte el rótulo en un
        adorno: diría que hay una versión sin dejar comprobar cuál."""
        largo = "alias-v4+u-" + "9" * 40
        c = vistas.medicion(largo, "D")["campos"][0]
        assert c["abreviado"] is True
        assert len(c["breve"]) < len(largo)
        assert c["valor"] == largo, "el valor completo no sobrevivió"

    def test_se_abrevia_por_el_MEDIO_y_no_por_la_cola(self) -> None:
        """Dos matchers de la misma familia difieren en la COLA —el prefijo
        dice de qué familia es y el hash es lo que cambia—. Cortando la cola,
        dos versiones distintas se verían idénticas en pantalla: justo el
        falso verde que este rótulo viene a evitar."""
        # Los dos comparten TODO el prefijo y difieren solo en el hash del
        # final, como dos matchers de la misma familia. Con un prefijo corto
        # el fixture miente: cualquier corte —por la cola incluida— los
        # distinguiría, y el test daría verde con la abreviación rota. Pasó
        # en la primera versión de este archivo, y el mutante de la cola
        # sobrevivió.
        comun = "alias-v4+universo-20260919-0a1b2c3d"
        assert len(comun) > vistas.LARGO_LEGIBLE, comun
        a = vistas.medicion(comun + "a" * 8, "D")["campos"][0]["breve"]
        b = vistas.medicion(comun + "b" * 8, "D")["campos"][0]["breve"]
        assert a != b, (
            f"dos matchers distintos se abrevian igual ({a!r}): el rótulo "
            "mostraría el valor equivocado como si fuera el esperado")

    def test_lo_que_el_store_no_sabe_declarar_no_se_inventa(self) -> None:
        m = vistas.medicion(None, "")
        assert m["campos"] == []
        assert m["faltan"] == [
            "matcher_version", "escenario_pesos", "supresiones_version"]
        assert m["texto"] is None, (
            "un hueco con forma de identificador se lee como «esto es la "
            f"versión»: {m!r}")

    def test_el_texto_lleva_el_valor_entero_y_no_el_abreviado(self) -> None:
        """Es la frase que se compara contra lo que dice la configuración
        del despliegue: abreviada no serviría para eso."""
        largo = "alias-v4+u-" + "9" * 40
        assert largo in vistas.medicion(largo, "D")["texto"]


# ── 2 · Que el payload siga al STORE y no a la constante ──────────────────


class TestElPayloadSigueAlStoreEfectivo:
    def _payload(self, **attrs) -> dict:
        store = PanelStoreEstatico(DATOS, run_id=attrs.pop("run_id", MUT_RUN))
        for k, v in attrs.items():
            setattr(store, k, v)
        c = TestClient(create_panel_app(
            store, logos=CatalogoLogos(), token_verifier=_verificador_local))
        c.headers.update({"Authorization": "Bearer token-de-prueba"})
        return c.get("/api/categorias").json()

    def test_mover_el_matcher_del_store_mueve_el_payload(self) -> None:
        d = self._payload(matcher_version=MUT_MATCHER, escenario_pesos=MUT_PESOS)
        assert MUT_MATCHER in d["medicion"]["texto"], d["medicion"]

    def test_mover_el_escenario_del_store_mueve_el_payload(self) -> None:
        d = self._payload(matcher_version=MUT_MATCHER, escenario_pesos=MUT_PESOS)
        assert MUT_PESOS in d["medicion"]["texto"], d["medicion"]

    def test_la_constante_del_repo_NO_aparece_cuando_el_store_dice_otra_cosa(
        self,
    ) -> None:
        """El test que distingue «derivado» de «reimportado». Un rótulo que
        lee la constante da verde en el test de arriba igual —el valor nuevo
        estaría en el payload— solo si además se cuela el viejo."""
        d = self._payload(matcher_version=MUT_MATCHER, escenario_pesos=MUT_PESOS)
        entero = json.dumps(d["medicion"], ensure_ascii=False)
        for constante in (MATCHER_VERSION, ESCENARIO_PESOS):
            assert constante not in entero, (
                f"la constante {constante!r} de `store.py` se coló en el "
                f"rótulo con el store diciendo otra cosa: {entero}")

    def test_un_store_que_no_sabe_declararlas_no_tumba_la_vista(self) -> None:
        """El store estático del modo demo no tiene esos campos. La vista se
        calla; lo que no puede es caerse, porque el dato es el ranking y no
        la etiqueta de arriba."""
        d = self._payload()
        assert d["medicion"]["campos"] == []
        assert len(d["categorias"]) == 2

    def test_la_medicion_viaja_en_la_llamada_que_el_arranque_YA_hacia(self) -> None:
        """Igual que la procedencia: colgarla de una llamada propia pondría
        un round-trip bloqueante delante de la primera pantalla."""
        d = self._payload(matcher_version=MUT_MATCHER, escenario_pesos=MUT_PESOS)
        assert d["medicion"]["texto"]


# ── 3 · EL MUTANTE: la variable de entorno llega hasta el payload ─────────


class TestLaVariableDeEntornoLeGanaALaConstante:
    """La cadena entera desde `os.environ`, que es donde la pisa un
    `--set-env-vars` a mano o una revisión vieja.

    Es la mitad que el YAML de despliegue no puede comprobar: ese archivo
    dice qué *debería* estar puesto; esto dice qué se muestra cuando lo
    puesto es otra cosa.
    """

    def test_el_escenario_del_entorno_es_el_que_se_muestra(self) -> None:
        d = _payload_del_entorno(ESCENARIO_PESOS=MUT_PESOS)
        assert MUT_PESOS in d["medicion"]["texto"], (
            "la pantalla no muestra el ESCENARIO_PESOS del entorno: "
            f"{d['medicion']}")

    def test_y_NO_se_muestra_la_constante_del_repo(self) -> None:
        d = _payload_del_entorno(ESCENARIO_PESOS=MUT_PESOS)
        campo = [c for c in d["medicion"]["campos"]
                 if c["clave"] == "escenario_pesos"][0]
        assert campo["valor"] != ESCENARIO_PESOS, (
            f"el rótulo muestra la constante {ESCENARIO_PESOS!r} con el "
            f"entorno diciendo {MUT_PESOS!r}: es el falso verde que fijar la medición "
            "viene a evitar")

    def test_el_matcher_del_entorno_es_el_que_se_muestra(self) -> None:
        d = _payload_del_entorno(MATCHER_VERSION=MUT_MATCHER)
        assert MUT_MATCHER in d["medicion"]["texto"], d["medicion"]

    def test_la_corrida_del_entorno_es_la_que_se_muestra(self) -> None:
        d = _payload_del_entorno(RUN_ID=MUT_RUN)
        assert MUT_RUN in d["corrida"]["texto"], d["corrida"]

    def test_sin_variables_en_el_entorno_manda_la_constante(self) -> None:
        """El default tiene que seguir funcionando: es cómo se mira el panel
        en local. Lo que se prohíbe es que un DESPLIEGUE lo herede, y
        eso se cierra en `despliegue/service.panel.yaml`, no acá."""
        with mock.patch.dict(os.environ, {}, clear=False):
            for v in ("RUN_ID", "MATCHER_VERSION", "ESCENARIO_PESOS"):
                os.environ.pop(v, None)
            d = _payload_del_entorno()
        assert ESCENARIO_PESOS in d["medicion"]["texto"]
        assert MATCHER_VERSION in d["medicion"]["texto"]
        assert RUN_ID in d["corrida"]["texto"]


# ── 3b · El pin que sirve el panel llega a la pantalla ────────────────────


class TestElPinDeSupresionesLlegaAlPayload:
    """Sin variable de entorno, el panel declara el conjunto de decisiones
    con que se calculó la tabla que sirve, tal cual está en `store.py`."""

    def test_el_valor_del_pin_viaja_completo(self) -> None:
        assert SUPRESIONES_VERSION == "atr-0+e3b0c44298fc"
        m = _payload_del_entorno()["medicion"]
        campo = {c["clave"]: c for c in m["campos"]}["supresiones_version"]
        assert campo["valor"] == SUPRESIONES_VERSION, campo
        assert SUPRESIONES_VERSION in m["texto"], m["texto"]
        assert "supresiones_version" not in m["faltan"], m


# ── 4 · VISTO EN CHROME ───────────────────────────────────────────────────


def _falta(que: str):
    msg = (
        f"No se pudo MIRAR la pantalla: falta {que}. Que el rótulo se vea "
        "sin buscarlo y que no compita con el contenido lo decide la "
        "cascada, así que no hay sustituto por texto: esto es «no pude "
        "mirar», no «está bien». PANEL_MEDICION=exigir lo convierte en fallo."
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
    """Una sola mirada, con los TRES valores mutados por entorno.

    El servidor es el que arma `__main__.construir` leyendo `os.environ`:
    es la misma cadena que recorre un `--set-env-vars` puesto a mano sobre
    el servicio desplegado.
    """
    if not shutil.which("node"):
        _falta("`node` en el PATH")
    if not _chrome():
        _falta("un Chrome/Chromium instalado")
    with _app_del_entorno(
        RUN_ID=MUT_RUN, MATCHER_VERSION=MUT_MATCHER, ESCENARIO_PESOS=MUT_PESOS,
        # `NULL` pide la versión sin revisar, el caso que
        # `TestLaVersionDeSupresionesLlegaALaPANTALLA` mira en el navegador;
        # el valor que sirve el panel va en `TestElPinDeSupresionesLlegaAlPayload`.
        SUPRESIONES_VERSION="NULL",
    ) as app, _servidor(app) as url:
        proc = correr(
            ["node", str(ARNES), url, _chrome()],
            cwd=RAIZ, capture_output=True, text=True, timeout=180,
        )
    if proc.returncode != 0:
        raise AssertionError(
            f"el arnés no pudo mirar la pantalla:\n{proc.stderr[-3000:]}")
    return json.loads(proc.stdout)


class TestLaCabeceraNoLasPinta:
    """Desde el rediseño de «Según la IA» (la cabecera queda como en el
    diseño), la corrida y la medición NO se
    pintan: siguen viajando en el payload y quedando en el DOM —lo de abajo lo
    comprueba— pero la cabecera solo lleva el logo, los enlaces y el tema. La
    mitad «mostrar» queda sin pantalla; la mitad «fijar» sigue en
    `test_despliegue_del_panel.py`."""

    def test_el_arnes_miro_algo(self, visto: dict) -> None:
        """Control del arnés: sin encabezado leído, lo de abajo mediría el aire."""
        assert visto["encabezado"]["corrida"] is not None
        assert visto["encabezado"]["medicion"] is not None

    def test_las_TRES_siguen_llegando_al_DOM(self, visto: dict) -> None:
        enc = visto["encabezado"]
        texto = f"{enc['corrida']['texto']} {enc['medicion']['texto']}"
        for valor in (MUT_RUN, MUT_PESOS):
            assert valor in texto, f"{valor!r} no llegó al encabezado: {texto!r}"
        assert MUT_MATCHER in [c["title"] for c in enc["campos"]], enc["campos"]

    def test_ni_la_corrida_ni_la_medicion_se_ven(self, visto: dict) -> None:
        enc = visto["encabezado"]
        assert enc["medicion"]["seVe"] is False, enc["medicion"]
        assert enc["corrida"]["seVe"] is False, enc["corrida"]

    def test_tampoco_al_bajar_la_pagina(self, visto: dict) -> None:
        t = visto["trasBajar"]
        assert t["desplazamiento"] > 0, t
        assert t["medicion"]["seVe"] is False, t["medicion"]

    def test_tampoco_en_una_ventana_de_telefono(self, visto: dict) -> None:
        m = visto["enTelefono"]["medicion"]
        assert m["seVe"] is False, m
        assert MUT_PESOS in m["texto"], m


class TestElValorCompletoSiempreTieneSalida:
    def _campo(self, visto: dict, rotulo: str) -> dict:
        campos = {c["rotulo"]: c for c in visto["encabezado"]["campos"]}
        assert rotulo in campos, campos
        return campos[rotulo]

    def test_el_valor_largo_se_ve_abreviado(self, visto: dict) -> None:
        c = self._campo(visto, "matcher")
        assert c["abreviado"] is True, c
        assert c["visible"] != MUT_MATCHER
        assert len(c["visible"]) < len(MUT_MATCHER)

    def test_pero_el_valor_ENTERO_esta_a_un_hover(self, visto: dict) -> None:
        """Truncar y que no haya forma de ver el resto convierte el rótulo
        en decorativo."""
        c = self._campo(visto, "matcher")
        assert c["title"] == MUT_MATCHER, c
        assert c["dataValor"] == MUT_MATCHER, c

    def test_y_tambien_para_quien_escucha_la_pagina(self, visto: dict) -> None:
        """El `title` no existe para un lector de pantalla."""
        c = self._campo(visto, "matcher")
        assert MUT_MATCHER in (c["aria"] or ""), c

    def test_el_corte_se_SEÑALA_en_la_pintura(self, visto: dict) -> None:
        """Sin señal, un valor cortado se lee como el valor entero — que es
        peor que no mostrarlo. La señal se mide en lo que pintó el
        navegador, no en la regla escrita: la cascada decide."""
        c = self._campo(visto, "matcher")
        assert "underline" in (c["subrayado"] or ""), (
            f"el valor abreviado no lleva ninguna marca de que falta texto: "
            f"{c}")

    def test_el_valor_corto_NO_lleva_la_marca_de_abreviado(self, visto: dict) -> None:
        """Control negativo. Una marca puesta a todos no señala nada."""
        c = self._campo(visto, "pesos")
        assert c["abreviado"] is False, c
        assert c["visible"] == MUT_PESOS == c["title"], c

    def test_el_valor_va_en_monoespaciado(self, visto: dict) -> None:
        """Es un identificador y se compara carácter a carácter contra lo
        que dice `despliegue/service.panel.yaml`."""
        c = self._campo(visto, "matcher")
        assert "mono" in (c["fontFamily"] or "").lower(), c


class TestLaVersionDeSupresionesLlegaALaPANTALLA:
    """C11 · la cuarta variable que determina la medición.

    El valor `NULL` (pedido con `SUPRESIONES_VERSION=NULL`) es el caso
    «nadie revisó»: lo que hay que ver en el navegador, y lo que no puede
    pasar es que se quede mudo:
    `NULL` y `sup-0+…` son opuestos y la diferencia es información real sobre
    cuánta confianza merece la cifra de al lado.
    """

    def _campo(self, visto: dict) -> dict:
        campos = {c["rotulo"]: c for c in visto["encabezado"]["campos"]}
        assert "supresiones" in campos, (
            "la versión de supresiones no está en el encabezado pintado: "
            f"{sorted(campos)}")
        return campos["supresiones"]

    def test_el_caso_NULL_DICE_sin_revisar(self, visto: dict) -> None:
        c = self._campo(visto)
        assert c["visible"] == vistas.SIN_REVISAR, c

    def test_y_se_lee_de_verdad_en_el_bloque(self, visto: dict) -> None:
        texto = visto["encabezado"]["medicion"]["texto"]
        assert vistas.SIN_REVISAR in texto, texto
        assert "supresiones" in texto, texto

    def test_NO_se_pinta_como_un_identificador(self, visto: dict) -> None:
        """Lo decide la cascada, no la regla escrita. En monoespaciado al
        lado del matcher, «sin revisar» se leería como una versión que se
        llama así y que alguien podría ir a comparar contra el YAML."""
        c = self._campo(visto)
        assert "mono" not in (c["fontFamily"] or "").lower(), c
        assert c["abreviado"] is False, c

    def test_el_alcance_esta_a_un_hover_Y_para_quien_escucha(
        self, visto: dict
    ) -> None:
        """«Sin revisar» dice que nadie miró, no que haya menciones mal
        atribuidas. Sin el acote al lado, el rótulo se lee más ancho de lo
        que es."""
        c = self._campo(visto)
        assert vistas.DETALLE_SIN_REVISAR in (c["title"] or ""), c
        assert vistas.DETALLE_SIN_REVISAR in (c["aria"] or ""), c

    def test_tambien_llega_en_una_ventana_de_telefono(self, visto: dict) -> None:
        assert vistas.SIN_REVISAR in visto["enTelefono"]["medicion"]["texto"]
