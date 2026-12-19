"""De qué corrida son estas cifras y cuándo se calcularon — DERIVADO.

**Lo que había.** `app.js` escribía a mano `"batería Alpha · dimensión
Visibilidad"` en el único elemento que se llama `corrida`: sin fecha y sin
identificador. Es exactamente el string fijo que el comentario de `app.js`
prohíbe, y el riesgo es el que ese comentario describe — estas cifras ya
cambiaron dos veces en un día, por el recálculo del percentil y por la
repoblación de la tabla, y viene una tercera por la corrección del matcher.
Un encabezado escrito en prosa envejece en silencio: nada se pone rojo, la
frase sigue sonando bien, y dice algo que dejó de ser cierto.

**La propiedad que se prueba acá no es «dice alpha-v1-20260919».** Es *«si
el dato de origen cambia, el encabezado cambia; si no hay dato, el panel no
se cae ni muestra un hueco feo»*. Por eso casi ningún test de este archivo
nombra la corrida real: se mueve el dato y se mira qué lo siguió. Es la
misma disciplina que `test_nombre_del_panel.py`.

El formato de fecha se arma a mano y no con `locale`: un `es_CL` instalado o
no instalado cambiaría el texto según la máquina, y eso no es derivar del
dato, es derivar del entorno.
"""
from __future__ import annotations

import copy
import re
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel import vistas
from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.panel.datos_panel import DATOS, _verificador_falso

# Un instante que no se parece a ninguno del proyecto: si el encabezado lo
# trajera escrito a mano, buscar la fecha real daría verde igual.
OTRO_INSTANTE = datetime(2031, 3, 7, 21, 45, tzinfo=timezone.utc)
OTRA_CORRIDA = "zarzaparrilla-v9-20310307"


def _cliente(datos: dict, run_id: str) -> TestClient:
    c = TestClient(
        create_panel_app(
            PanelStoreEstatico(datos, run_id=run_id),
            logos=CatalogoLogos(),
            token_verifier=_verificador_falso,
        )
    )
    c.headers.update({"Authorization": "Bearer token-de-prueba"})
    return c


def _con(calculado_at) -> dict:
    """Los datos de siempre con otra fecha de cálculo (o sin ninguna)."""
    d = copy.deepcopy(DATOS)
    for f in d["puntajes"]:
        if calculado_at is None:
            f.pop("calculado_at", None)
        else:
            f["calculado_at"] = calculado_at
    return d


def _corrida(cliente: TestClient) -> dict:
    r = cliente.get("/api/categorias")
    assert r.status_code == 200, r.text
    cuerpo = r.json()
    assert "corrida" in cuerpo, (
        "`/api/categorias` no trae la procedencia de las cifras: el "
        f"encabezado no tiene de dónde derivarla. Llegó: {sorted(cuerpo)}")
    return cuerpo["corrida"]


# ── Que se mueva con el dato ──────────────────────────────────────────────


class TestElEncabezadoSigueAlDato:
    def test_mover_la_corrida_mueve_el_encabezado(self) -> None:
        c = _corrida(_cliente(_con(OTRO_INSTANTE), OTRA_CORRIDA))
        assert c["run_id"] == OTRA_CORRIDA
        assert OTRA_CORRIDA in c["texto"], (
            f"el encabezado no siguió al identificador de corrida: {c!r}")

    def test_mover_la_fecha_mueve_el_encabezado(self) -> None:
        c = _corrida(_cliente(_con(OTRO_INSTANTE), OTRA_CORRIDA))
        assert "7 de marzo de 2031" in c["texto"], (
            f"el encabezado no siguió a la fecha de cálculo: {c!r}")

    def test_la_fecha_va_en_la_hora_de_chile_y_no_en_UTC(self) -> None:
        """Quien lee este panel está en Chile. `calculado_at` llega en UTC y
        mostrarlo crudo corre la hora —y a veces el día— sin avisar.

        El 7 de marzo es horario de verano: UTC−3, así que las 21:45 UTC son
        las 18:45 del mismo día.
        """
        c = _corrida(_cliente(_con(OTRO_INSTANTE), OTRA_CORRIDA))
        assert "18:45" in c["texto"], (
            f"la hora no está en la hora de Chile: {c!r}")

    def test_el_texto_es_legible_y_no_un_ISO(self) -> None:
        c = _corrida(_cliente(_con(OTRO_INSTANTE), OTRA_CORRIDA))
        assert "2031-03-07" not in c["texto"], (
            f"el encabezado publica el ISO crudo: {c!r}")
        assert re.search(r"de \w+ de 2031", c["texto"]), c["texto"]

    def test_el_dato_crudo_viaja_al_lado_del_texto(self) -> None:
        """El texto es para la pantalla; el ISO es para quien automatice.
        Que vayan juntos evita que alguien tenga que volver a parsear la
        frase para saber de cuándo son las cifras."""
        c = _corrida(_cliente(_con(OTRO_INSTANTE), OTRA_CORRIDA))
        assert c["calculado_at"].startswith("2031-03-07T21:45"), c


# ── Que degrade sin dejar un hueco feo ────────────────────────────────────


class TestSinDatoNoSeCaeNiMiente:
    def test_sin_fecha_el_encabezado_no_inventa_una(self) -> None:
        c = _corrida(_cliente(_con(None), OTRA_CORRIDA))
        assert c["calculado_at"] is None
        assert c["texto"] and OTRA_CORRIDA in c["texto"], (
            "con corrida y sin fecha el encabezado todavía tiene algo "
            f"verdadero que decir: {c!r}")
        for basura in ("None", "null", "NaN", "undefined", "1970"):
            assert basura not in c["texto"], c["texto"]

    def test_sin_corrida_ni_fecha_el_texto_desaparece(self) -> None:
        """«O es correcto o desaparece». Un encabezado vacío con forma de
        encabezado es peor que ninguno: parece que falta cargar."""
        c = _corrida(_cliente(_con(None), None))
        assert c["texto"] is None, (
            f"sin nada que declarar el encabezado igual escribió: {c!r}")

    def test_la_vista_de_categorias_sigue_sirviendo_sin_procedencia(self) -> None:
        """La procedencia es un encabezado. Si falta, el panel igual carga:
        el dato es el ranking, no la etiqueta de arriba."""
        cuerpo = _cliente(_con(None), None).get("/api/categorias").json()
        assert len(cuerpo["categorias"]) == 2

    def test_una_fecha_corrupta_no_tumba_la_pantalla(self) -> None:
        """`calculado_at` lo escribe otro proceso. Si llegara una cadena que
        no es una fecha, el encabezado se calla — no revienta el endpoint
        que arma el selector de categorías."""
        c = _corrida(_cliente(_con("no soy una fecha"), OTRA_CORRIDA))
        assert OTRA_CORRIDA in (c["texto"] or "")
        assert "no soy una fecha" not in (c["texto"] or ""), c


# ── Que no cueste una segunda llamada bloqueante ──────────────────────────


def test_la_procedencia_viaja_en_una_llamada_que_el_arranque_YA_hacia() -> None:
    """`app.js` ya pedía `/api/categorias` al arrancar. La fecha asomaba por
    `/api/validacion`, que corre las invariantes completas: colgarla de ahí
    habría puesto una consulta cara —y un round-trip de más— delante de la
    primera pantalla.
    """
    cliente = _cliente(_con(OTRO_INSTANTE), OTRA_CORRIDA)
    assert cliente.get("/api/categorias").json()["corrida"]["texto"]


def test_las_categorias_no_cargan_la_fecha_en_cada_fila() -> None:
    """La procedencia es UNA, de la corrida entera. Repetida por categoría
    sería una invitación a mostrar la de la categoría que toque."""
    cats = _cliente(_con(OTRO_INSTANTE), OTRA_CORRIDA).get(
        "/api/categorias").json()["categorias"]
    for c in cats:
        assert "calculado_at" not in c, (
            f"la fecha de cálculo se publicó por categoría: {c}")


# ── La frase, sin el transporte ───────────────────────────────────────────


class TestLaFraseSeArmaEnElServidor:
    """`vistas.corrida` directo: los casos borde sin montar una app."""

    @pytest.mark.parametrize(
        "mes,nombre",
        [(1, "enero"), (3, "marzo"), (8, "agosto"), (9, "septiembre"),
         (12, "diciembre")],
    )
    def test_los_meses_van_en_espanol(self, mes: int, nombre: str) -> None:
        c = vistas.corrida("r", datetime(2026, mes, 15, 15, 0, tzinfo=timezone.utc))
        assert f"de {nombre} de 2026" in c["texto"], c["texto"]

    def test_la_hora_lleva_dos_digitos(self) -> None:
        c = vistas.corrida("r", datetime(2026, 7, 1, 12, 5, tzinfo=timezone.utc))
        assert "08:05" in c["texto"], c["texto"]

    def test_un_naive_se_lee_como_UTC_y_no_como_hora_local(self) -> None:
        """BigQuery entrega TIMESTAMP en UTC. Si el cliente lo devolviera sin
        tzinfo, asumir la hora de la máquina correría el encabezado según
        dónde corra el servidor."""
        c = vistas.corrida("r", datetime(2026, 7, 1, 12, 5))
        assert "08:05" in c["texto"], c["texto"]

    def test_sin_nada_no_hay_texto(self) -> None:
        assert vistas.corrida(None, None)["texto"] is None
