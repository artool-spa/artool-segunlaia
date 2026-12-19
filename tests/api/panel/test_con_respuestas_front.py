"""La bandera `con_respuestas` del front, sin navegador.

El panel levantado desde un paquete de datos no tiene respuestas completas, y
el servidor lo avisa en `/auth/config` (`con_respuestas: false`). Con la
bandera en falso el front no ofrece ninguna entrada a ellas; con `true` o sin
el campo, todo queda como hasta ahora. El arnés (`con_respuestas_arnes.mjs`)
carga `app.js` y `respuestas.js` tal cual se sirven sobre un DOM mínimo.

**De dónde salen los valores esperados.** De la regla (qué debe verse con cada
valor de la bandera), escritos a mano; no se calculan con el front.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[3]
ARNES = Path(__file__).parent / "con_respuestas_arnes.mjs"


def _correr(bandera: str) -> dict:
    if not shutil.which("node"):
        pytest.skip("No se pudo ejecutar el front: falta `node` en el PATH.")
    r = subprocess.run(["node", str(ARNES), bandera], cwd=RAIZ, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@pytest.fixture(scope="module")
def sin():
    return _correr("false")


@pytest.fixture(scope="module", params=["true", "ausente"])
def con(request):
    return _correr(request.param)


R = "#/marca/b1/respuestas?plataforma=chatgpt"
C = "#/marca/b1/superficie/chatgpt"


def test_sin_respuestas_las_direcciones_directas_llevan_a_la_ficha(sin):
    for h in (R, C):
        assert sin["rutas"][h] == {"vista": "marca", "canonico": "#/marca/b1"}


def test_con_respuestas_las_direcciones_siguen_igual(con):
    assert con["rutas"][R]["vista"] == "respuestas" and con["rutas"][R]["canonico"] == R
    assert con["rutas"][C]["vista"] == "celda" and con["rutas"][C]["canonico"] == C


def test_el_boton_de_cada_superficie(sin, con):
    assert sin["bloque"] == {"boton": False, "cifras": True}
    assert con["bloque"] == {"boton": True, "cifras": True}


def test_la_bandera_misma(sin, con):
    assert sin["entrada_visible"] is False and con["entrada_visible"] is True


def test_las_citas_no_llevan_boton_sin_respuestas(sin, con):
    assert sin["cita_con_ref"] == "hola" and sin["ref_de_cita"] is False
    assert sin["describe_boton"] is False and sin["ficha_boton_dato"] is False
    assert con["cita_con_ref"] == "hola Ver la respuesta completa" and con["ref_de_cita"] is True
    assert con["describe_boton"] is True and con["ficha_boton_dato"] is True
    # Una cita sin referencia nunca lleva botón, con cualquier valor.
    assert sin["cita_sin_ref"] == con["cita_sin_ref"] == "hola"


def test_las_bajadas_no_prometen_la_respuesta_completa(sin, con):
    for t in (sin["ficha_bajada"], sin["describe"]):
        assert "respuesta completa" not in t and "Selecciona" not in t
    assert "tal como los dice." in sin["ficha_bajada"]
    assert "en qué coinciden." in sin["describe"]
    assert "Selecciona un dato para ver la respuesta" in con["ficha_bajada"]
    assert "Selecciona una cita para ver la pregunta y la respuesta completa." in con["describe"]


def test_sin_telefonos_ni_correos_la_fila_no_se_pinta_si_el_paquete_los_borro(sin, con):
    assert "Teléfonos" not in sin["canal_sin_claves"] and "Correos" not in sin["canal_sin_claves"]
    assert "Sin teléfonos" not in sin["canal_sin_claves"]
    assert "Sitio x.cl" in sin["canal_sin_claves"] and "Otros" in sin["canal_sin_claves"]
    # Con la clave presente, aunque vacía, se dice que no hay: es un dato real.
    assert "Sin teléfonos" in sin["canal_con_claves_vacias"] and "Sin correos" in sin["canal_con_claves_vacias"]
    assert "Teléfonos 600 1" in sin["canal_con_datos"] and "Correos a@b.cl" in sin["canal_con_datos"]
    # Producción no cambia: con la bandera en true o ausente, sigue diciendo «Sin …».
    assert "Sin teléfonos" in con["canal_sin_claves"] and "Sin correos" in con["canal_sin_claves"]


def test_el_boton_de_la_tarjeta_de_canales_y_la_bajada_de_conviene(sin, con):
    assert sin["canal_con_ref"] is False and con["canal_con_ref"] is True
    assert "Selecciona una conclusión" not in sin["conviene"] and "respuesta completa" not in sin["conviene"]
    assert "antes de decidir. Una IA ajusta" in sin["conviene"]
    assert "Selecciona una conclusión para ver la respuesta completa." in con["conviene"]
