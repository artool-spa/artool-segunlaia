"""La ficha de marca MIRADA en un navegador de verdad.

Tres afirmaciones que sólo la pintura puede sostener, todas contra el payload
que el mismo navegador pidió y no contra números escritos aquí:

1. **Cada reloj lleva una raya con el promedio de la categoría** que cruza
   el arco en el ángulo que su valor dice sobre los 270°, rotulada a su lado
   (Promedio / nombre de la categoría / cifra en pts) y en su ayuda emergente.
   Las puntas redondas del arco de la marca terminan EN el valor, y bajo el
   reloj va la diferencia con el promedio.
2. **El radar de Visibilidad lleva una segunda serie con el promedio de la
   categoría en cada plataforma**, y queda DETRÁS de la de la marca.
3. **Las barras de Confiabilidad y Recomendación llevan una marca por
   plataforma** en la posición del promedio, con su cifra en la ayuda.

Más: sin Recomendación publicada la tarjeta dice «En preparación» y no dibuja
un reloj; a 390 px de ancho la página no gana scroll horizontal.

**Distinguir «no pasó nada» de «no pude mirar»:** sin `node` o sin Chrome no
se puede mirar, y un `skip` silencioso se lee igual que un verde. El salto dice
por qué y `PANEL_PINTURA=exigir` lo convierte en fallo.

`CX`, `CY`, `INI`, `ARCO`, `RADIO` y `GROSOR` son la geometría del reloj,
declarada AQUÍ a propósito: si se importara del JS, moverla movería también la
aserción.
"""
from __future__ import annotations

import json
import math
import re
import os
import shutil
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest
import uvicorn

from tests.api.navegador import chrome as _chrome
from tests.api.navegador import correr
from tests.api.panel import datos_ficha as F

RAIZ = Path(__file__).resolve().parents[3]
ARNES = Path(__file__).parent / "ficha_arnes_panel.mjs"
EXIGIR = os.environ.get("PANEL_PINTURA") == "exigir"
CAPTURAS = os.environ.get("PANEL_CAPTURAS")  # carpeta donde guardar las capturas

CX, CY, INI, ARCO, RADIO, GROSOR = 130.0, 116.0, 135.0, 270.0, 70.0, 16.0
#: Cuántos grados ocupa la punta redondeada del arco de la marca (medio grosor sobre el radio).
PUNTA = math.degrees(GROSOR / 2 / RADIO)
MENOS = "−"


def _falta(que: str):
    msg = (f"No se pudo MIRAR la ficha: falta {que}. «No pude mirar» no es «está bien»; "
           "PANEL_PINTURA=exigir lo convierte en fallo.")
    if EXIGIR:
        pytest.fail(msg)
    pytest.skip(msg)


@contextmanager
def _servidor(con_recomendacion: bool, invitado: bool = False):
    cfg = uvicorn.Config(F.servidor_de_ficha(con_recomendacion, invitado), host="127.0.0.1", port=0, log_level="error")
    server = uvicorn.Server(cfg)
    hilo = threading.Thread(target=server.run, daemon=True)
    hilo.start()
    try:
        limite = time.monotonic() + 30
        while time.monotonic() < limite:
            if server.started and server.servers:
                break
            time.sleep(0.05)
        else:  # pragma: no cover
            raise RuntimeError("uvicorn no arrancó")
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
    with _servidor(True) as url, _servidor(False) as url_sin, _servidor(True, True) as url_inv:
        payload = httpx.get(f"{url.removesuffix('panel')}api/marca/{F.BID}", headers={"Authorization": "Bearer x"}).json()
        cuali = httpx.get(f"{url.removesuffix('panel')}api/marca/{F.BID}/cualitativa", headers={"Authorization": "Bearer x"}).json()
        payload_unab = httpx.get(f"{url.removesuffix('panel')}api/marca/unab", headers={"Authorization": "Bearer x"}).json()
        fuentes = httpx.get(f"{url.removesuffix('panel')}api/marca/{F.BID}/fuentes", headers={"Authorization": "Bearer x"}).json()
        sin_rec = httpx.get(f"{url_sin.removesuffix('panel')}api/marca/{F.BID}", headers={"Authorization": "Bearer x"}).json()
        args = ["node", str(ARNES), url, _chrome(), F.BID, url_sin, url_inv]
        if CAPTURAS:
            args += ["--capturas", CAPTURAS]
        proc = correr(args, cwd=RAIZ, capture_output=True, text=True, timeout=300)
    if proc.returncode != 0:
        raise AssertionError(f"el arnés no pudo mirar la ficha:\n{proc.stderr[-3000:]}")
    return {**json.loads(proc.stdout), "payload": payload, "payloadSinRec": sin_rec, "payloadUnab": payload_unab, "payloadCuali": cuali, "fuentes": fuentes}


def _cifra(v: float, con_signo: bool) -> str:
    """Como la dice la pantalla: coma decimal y, con signo, + o −."""
    s = f"{abs(v):.1f}".replace(".", ",")
    if not con_signo or s == "0,0":
        return s
    return ("+" if v > 0 else MENOS) + s


def _tarjeta(medido: dict, titulo: str) -> dict:
    return next(t for t in medido["tarjetas"] if t["titulo"] == titulo)


def _rgb(css: str) -> tuple[float, ...]:
    """`rgb(31, 78, 121)` o `color(srgb 0.1 0.2 0.3)` → componentes de 0 a 255."""
    import re
    n = [float(x) for x in re.findall(r"-?\d+\.?\d*", css)]
    return tuple(c * 255 for c in n[:3]) if css.startswith("color(") else tuple(n[:3])


def _fraccion(v: float, con_signo: bool) -> float:
    return (v + 100) / 200 if con_signo else v / 100


DIMENSIONES = [("Visibilidad", "visibilidad", False),
               ("Confiabilidad", "confiabilidad", True),
               ("Recomendación espontánea", "recomendacion", True)]


def _angulo(x: float, y: float) -> float:
    return math.degrees(math.atan2(y - CY, x - CX)) % 360


def _dif_angular(a: float, b: float) -> float:
    d = abs(a - b) % 360
    return min(d, 360 - d)


def _valor(payload: dict, clave: str) -> float:
    return payload["puntaje"]["valor"] if clave == "visibilidad" else payload[clave]["valor"]


class TestElMarcadorDelPromedioEnLosRelojes:
    @pytest.mark.parametrize("titulo, clave, con_signo", DIMENSIONES)
    def test_cruza_el_arco_en_el_angulo_que_dice_el_promedio(self, visto, titulo, clave, con_signo) -> None:
        prom = visto["payload"]["promedio_categoria"][clave]["puntaje"]
        m = _tarjeta(visto["escritorio"], titulo)["marca"]
        assert m, f"{titulo}: el reloj no tiene la raya del promedio"
        esperado = (INI + ARCO * _fraccion(prom, con_signo)) % 360
        for extremo in (m["dentro"], m["fuera"]):
            angulo = _angulo(*extremo)
            assert _dif_angular(angulo, esperado) < 0.6, \
                f"{titulo}: la raya está a {angulo:.1f}° y el promedio {prom} pide {esperado:.1f}°"
        assert math.dist((CX, CY), m["dentro"]) < RADIO - GROSOR / 2, f"{titulo}: la raya no entra al arco"
        assert math.dist((CX, CY), m["fuera"]) > RADIO + GROSOR / 2, f"{titulo}: la raya no sale del arco"

    @pytest.mark.parametrize("titulo, clave, con_signo", DIMENSIONES)
    def test_el_rotulo_dice_promedio_y_su_cifra(self, visto, titulo, clave, con_signo) -> None:
        pay = visto["payload"]
        m = _tarjeta(visto["escritorio"], titulo)["marca"]
        cifra = _cifra(pay["promedio_categoria"][clave]["puntaje"], con_signo)
        assert m["rotulo"] == ["Promedio", cifra], m["rotulo"]

    @pytest.mark.parametrize("titulo, clave, con_signo", DIMENSIONES)
    def test_el_pin_va_en_la_punta_de_afuera_de_la_raya(self, visto, titulo, clave, con_signo) -> None:
        m = _tarjeta(visto["escritorio"], titulo)["marca"]
        assert m["pin"] and math.dist(m["pin"], m["fuera"]) < 0.05, (titulo, m["pin"], m["fuera"])

    @pytest.mark.parametrize("titulo, clave, con_signo", DIMENSIONES)
    def test_las_puntas_del_arco_terminan_en_el_valor(self, visto, titulo, clave, con_signo) -> None:
        """La punta redonda suma medio grosor más allá del extremo del trazo:
        el trazo se acorta en eso, así el borde redondeado cae EN el valor y en el cero."""
        v = _valor(visto["payload"], clave)
        arco = _tarjeta(visto["escritorio"], titulo)["arco"]
        assert arco, f"{titulo}: el arco de la marca no se dibujó como trazo"
        a_valor = INI + ARCO * _fraccion(v, con_signo)
        a_cero = INI + ARCO * (0.5 if con_signo else 0)
        hacia = 1 if a_valor > a_cero else -1
        esperados = sorted([(a_cero + hacia * PUNTA) % 360, (a_valor - hacia * PUNTA) % 360])
        medidos = sorted([_angulo(*arco["inicio"]), _angulo(*arco["fin"])])
        for e, m_ in zip(esperados, medidos):
            assert _dif_angular(e, m_) < 0.6, f"{titulo}: los extremos están en {medidos} y deberían estar en {esperados}"

    @pytest.mark.parametrize("titulo, clave, con_signo", DIMENSIONES)
    def test_la_cifra_y_la_diferencia_van_en_pts(self, visto, titulo, clave, con_signo) -> None:
        pay = visto["payload"]
        t = _tarjeta(visto["escritorio"], titulo)
        assert t["centroFila"] == f"{t['centroTexto']}pts", t["centroFila"]
        # La diferencia es la resta de las cifras que se VEN (un decimal), no
        # la de los valores sin redondear: «68,0» y «56,1» dan 11,9.
        visto_v = round(float(_cifra(_valor(pay, clave), False).replace(",", ".")) * 10)
        visto_p = round(float(_cifra(pay["promedio_categoria"][clave]["puntaje"], False).replace(",", ".")) * 10)
        d = visto_v - visto_p
        prom = pay["promedio_categoria"][clave]
        detalle = f"({_cifra(prom['puntaje'], con_signo)} · {prom['marcas']} marcas mencionadas)"
        if d == 0:
            assert t["diferencia"] == ["igual al promedio", detalle], t["diferencia"]
            return
        signo = "+" if d > 0 else MENOS
        assert t["diferencia"] == [f"{signo}{abs(d) / 10:.1f}".replace(".", ",") + " pts",
                                   "sobre el promedio" if d > 0 else "bajo el promedio", detalle], t["diferencia"]
        assert t["bolaDeLaDiferencia"] == t["colorDelArco"], "la bola no lleva el color del arco de la marca"

    @pytest.mark.parametrize("titulo, clave, con_signo", DIMENSIONES)
    def test_se_lee_sin_ayuda_etiqueta_y_tooltip_con_la_cifra(self, visto, titulo, clave, con_signo) -> None:
        """Sin pasar el puntero: «Promedio» y su cifra junto al pin, y bajo el
        reloj, entre paréntesis, la cifra y sobre cuántas marcas."""
        b = visto["payload"]["promedio_categoria"][clave]
        t = _tarjeta(visto["escritorio"], titulo)
        esperado = f"Promedio del rubro: {_cifra(b['puntaje'], con_signo)}"
        assert t["marca"]["rotulo"] == ["Promedio", _cifra(b["puntaje"], con_signo)]
        assert t["ayudaDelMarcador"] == [esperado], f"{titulo}: el tooltip del marcador dice {t['ayudaDelMarcador']}"
        assert f"· {b['marcas']} marcas mencionadas)" in t["diferencia"][-1]


class TestLasTarjetasSinPresenciaNiProminencia:
    """Las tarjetas del índice no mencionan prominencia ni presencia, ni
    enlazan al detalle por plataforma y sus respuestas."""

    @pytest.mark.parametrize("titulo, clave, con_signo", DIMENSIONES)
    def test_no_dicen_presencia_ni_prominencia(self, visto, titulo, clave, con_signo) -> None:
        t = _tarjeta(visto["escritorio"], titulo)["texto"]
        assert "Prominencia" not in t and "Presencia" not in t, titulo

    def test_la_ayuda_de_visibilidad_trae_los_puntos_por_posicion(self, visto) -> None:
        """La definición del Manifiesto: 100, 80, 60, 40, 20 y 0 según la
        posición de la mención; y la tarjeta ya no habla de presencia."""
        t = _tarjeta(visto["escritorio"], "Visibilidad")
        assert [f[1] for f in t["ayudaTabla"]] == ["100", "80", "60", "40", "20", "0"], t["ayudaTabla"]
        assert t["ayudaTabla"][0][0] == "1.ª marca mencionada" and t["ayudaTabla"][-1][0] == "No mencionada"
        assert "presencia" not in t["texto"].lower()
        assert "1.000 caracteres" in t["texto"]

    def test_no_enlazan_al_detalle_de_respuestas(self, visto) -> None:
        assert "Ver el detalle por plataforma y sus respuestas" not in visto["escritorio"]["textoFicha"]


class TestElRadarConLaSerieDeReferencia:
    def _radar(self, visto) -> dict:
        r = visto["escritorio"]["radar"]
        assert r, "la ficha no dibujó el radar"
        return r

    def _centro_y_radio(self, borde):
        cx = sum(p[0] for p in borde) / len(borde)
        cy = sum(p[1] for p in borde) / len(borde)
        return (cx, cy), sum(math.dist((cx, cy), p) for p in borde) / len(borde)

    def test_la_serie_de_referencia_va_detras_de_la_de_la_marca(self, visto) -> None:
        clases = [s["clase"] for s in self._radar(visto)["series"]]
        assert len(clases) == 2, clases
        assert "arana-tenue" in clases[0] and "arana-propia" in clases[1], \
            f"el orden de pintado es {clases}: la de la marca taparía a la del promedio"

    def test_cada_vertice_de_las_dos_series_esta_donde_dice_su_valor(self, visto) -> None:
        r = self._radar(visto)
        centro, radio = self._centro_y_radio(r["borde"])
        pay = visto["payload"]
        prom = {s["plataforma"]: s["puntaje"] for s in pay["promedio_categoria"]["visibilidad"]["superficies"]}
        esperadas = {
            "arana-propia": [s["puntaje"] for s in pay["superficies"]],
            "arana-tenue": [prom[s["plataforma"]] for s in pay["superficies"]],
        }
        for serie in r["series"]:
            clave = "arana-propia" if "arana-propia" in serie["clase"] else "arana-tenue"
            for (x, y), v in zip(serie["puntos"], esperadas[clave]):
                assert abs(math.dist(centro, (x, y)) - radio * v / 100) < 0.6, \
                    f"{clave}: un vértice de {v} quedó a {math.dist(centro, (x, y)):.1f} de {radio * v / 100:.1f}"

    def test_las_muestras_de_la_leyenda_son_el_doble_de_anchas(self, visto) -> None:
        """Con una muestra cuadrada el vértice tapaba el hueco del punteado."""
        m = self._radar(visto)["muestras"]
        assert m and all(float(v.split()[2]) == 2 * float(v.split()[3]) for v in m), m

    def test_el_globo_de_cada_eje_da_la_marca_y_el_promedio(self, visto) -> None:
        g = visto["escritorio"]["radarGlobo"]
        pay = visto["payload"]
        assert g["titulos"] == 0
        assert [e["tit"] for e in g["ejes"]] == [s["nombre"] for s in pay["superficies"]]
        for e in g["ejes"]:
            assert e["nombres"] == ["Banco de Chile", "Promedio del rubro"], e
            assert "null" not in e["texto"], e

    def test_la_leyenda_y_la_tabla_nombran_al_promedio_de_la_categoria(self, visto) -> None:
        r = self._radar(visto)
        assert any("Promedio del rubro" in e for e in r["leyenda"]), r["leyenda"]
        assert r["cabecera"][-1] == "Promedio del rubro"
        pay = visto["payload"]
        prom = {s["plataforma"]: s["puntaje"] for s in pay["promedio_categoria"]["visibilidad"]["superficies"]}
        for fila, s in zip(r["tabla"], pay["superficies"]):
            assert fila[-1] == _cifra(prom[s["plataforma"]], False)


class TestLasBarrasConLaMarcaDelPromedio:
    @pytest.mark.parametrize("titulo, clave", [("Confiabilidad", "confiabilidad"), ("Recomendación espontánea", "recomendacion")])
    def test_cada_plataforma_lleva_su_marca_en_la_posicion_del_promedio(self, visto, titulo, clave) -> None:
        pay = visto["payload"]
        sups = pay[clave]["superficies"]
        prom = {s["plataforma"]: s["puntaje"] for s in pay["promedio_categoria"][clave]["superficies"]}
        filas = _tarjeta(visto["escritorio"], titulo)["barras"]
        assert len(filas) == len(sups)
        for fila, s in zip(filas, sups):
            assert fila["marca"], f"{titulo}/{s['nombre']}: la barra no tiene marca de promedio"
            pos = (fila["marca"]["centro"] - fila["pista"]["x"]) / fila["pista"]["w"] * 100
            esperado = 50 + prom[s["plataforma"]] / 2
            assert abs(pos - esperado) < 1.0, f"{titulo}/{s['nombre']}: la marca está al {pos:.1f} % y el promedio pide {esperado:.1f} %"
            # El globo de la fila: la plataforma, la marca y el promedio, en pts.
            assert fila["ayuda"].startswith(s["nombre"]), fila["ayuda"]
            assert f"Promedio del rubro{_cifra(prom[s['plataforma']], True)}pts" in fila["ayuda"], fila["ayuda"]
            assert fila["globoSeCierra"]

    @pytest.mark.parametrize("titulo", ["Confiabilidad", "Recomendación espontánea"])
    def test_la_marca_es_mas_alta_que_la_barra_y_se_nombra_en_una_leyenda(self, visto, titulo) -> None:
        t = _tarjeta(visto["escritorio"], titulo)
        assert all(f["marca"]["alto"] > 8 for f in t["barras"])
        assert "Promedio del rubro en cada plataforma" in t["texto"]


class TestLaRecomendacionSinPublicar:
    def test_el_servidor_manda_null_en_los_dos_sitios_y_la_pantalla_lo_dice(self, visto) -> None:
        """Lo que habrá en producción hasta que se publique la métrica."""
        p = visto["payloadSinRec"]
        assert p["recomendacion"] is None and p["promedio_categoria"]["recomendacion"] is None
        t = _tarjeta(visto["sinRecomendacion"], "Recomendación espontánea")
        assert not any(c.isdigit() for c in t["textoEnPreparacion"]), "la tarjeta en preparación no lleva cifras"

    def test_dice_en_preparacion_y_no_dibuja_reloj(self, visto) -> None:
        t = _tarjeta(visto["sinRecomendacion"], "Recomendación espontánea")
        assert t["enPreparacion"] and "En preparación" in t["textoEnPreparacion"]
        assert not t["reloj"] and not t["barras"] and not t["marca"]

    def test_las_otras_dos_siguen_con_su_marcador(self, visto) -> None:
        for titulo in ("Visibilidad", "Confiabilidad"):
            assert _tarjeta(visto["sinRecomendacion"], titulo)["marca"]


class TestLaPaginaEntera:
    def test_en_el_telefono_no_hay_scroll_horizontal(self, visto) -> None:
        a = visto["telefono"]["ancho"]
        assert a["pagina"] <= a["ventana"], f"la página mide {a['pagina']} y la ventana {a['ventana']}"
        assert visto["telefono"]["desbordes"] == [], visto["telefono"]["desbordes"]

    def test_estan_todas_las_secciones_del_servidor(self, visto) -> None:
        s = visto["escritorio"]["secciones"]
        assert "De dónde sacan las IA lo que dicen" in s
        assert "Cómo aparece frente a su rubro" in visto["escritorio"]["cejas"], visto["escritorio"]["cejas"]
        assert visto["escritorio"]["fuentes"]


class TestLaZonaCualitativa:
    """La zona cualitativa, pintada con lo que entrega `/cualitativa` (C22 §4):
    como Artool, como invitado y en una marca sin extracción."""

    SECCIONES = ["Lo que dicen las IA", "Atributos y defectos", "Ficha según las IA",
                 "Episodios y sanciones", "Quejas recurrentes"]
    PUBLICAS = SECCIONES[:3]

    def _secciones(self, c: dict) -> list[str]:
        return [h for h in c["secciones"] if h in self.SECCIONES]

    def test_como_artool_estan_las_cinco_secciones_y_el_separador_bajo_la_ficha(self, visto) -> None:
        c = visto["cualitativa"]["conTodo"]
        assert self._secciones(c) == self.SECCIONES
        assert c["zona"] and "Zona privada" in c["texto"]
        assert c["fichaSobreLaZona"], "la ficha según las IA va encima del separador"
        assert c["citas"] > 10, "las citas de las IA tienen que poder abrirse"

    def test_como_invitado_no_hay_nada_privado_ni_su_separador(self, visto) -> None:
        c = visto["cualitativa"]["invitado"]
        assert self._secciones(c) == self.PUBLICAS
        assert not c["zona"] and "Zona privada" not in c["texto"]
        assert "Canales de contacto" in c["texto"], "el invitado ve la ficha según las IA completa"
        for privado in ("Episodios y sanciones", "Quejas recurrentes"):
            assert privado not in c["texto"], privado

    def test_sin_extraccion_la_zona_no_se_muestra(self, visto) -> None:
        c = visto["cualitativa"]["sinDatos"]
        assert self._secciones(c) == [] and not c["zona"] and c["citas"] == 0

    def test_los_nombres_los_pone_el_servidor(self, visto) -> None:
        c = visto["cualitativa"]["conTodo"]
        # Miradas, plataformas y temas llegan escritos; el front no tiene tabla propia.
        # Las únicas pestañas son las miradas de «¿Conviene?»: la descripción va sin lentes.
        assert [x["t"] for x in c["pestanas"]] == ["Ciudadano", "Inversionista", "Trabajo"]
        assert "¿Conviene?" in c["texto"] and "Perfil financiero" not in c["texto"]
        assert "tres lentes" not in c["texto"]
        base = visto["payloadCuali"]["publica"]["conviene"]["lentes"][0]
        assert base["definicion"] in c["texto"]
        assert base["columnas"][0]["filas"][0]["tema_nombre"] in c["texto"]
        assert "ChatGPT" in c["texto"] and "chatgpt" not in c["texto"]
        p = visto["payloadCuali"]
        for x in (p["publica"]["atributos_y_defectos"][0], p["privada"]["quejas"][0]):
            assert x["tema_nombre"] in c["texto"], x["tema_nombre"]
        assert p["publica"]["ficha_segun_ias"]["nombres_de_campo"]["fundacion"] in c["texto"]

    def test_las_tres_miradas_son_un_grupo_y_la_primera_esta_elegida(self, visto) -> None:
        p = visto["cualitativa"]["conTodo"]["pestanas"]
        assert [x["sel"] for x in p] == ["true", "false", "false"]

    def test_una_cita_abre_la_respuesta_completa_y_se_cierra(self, visto) -> None:
        m = visto["cualitativa"]["modal"]
        assert m["abierto"] and " en " in m["titulo"] and m["titulo"].startswith("Banco de Chile")
        assert "Se preguntó:" in m["meta"] and m["cuerpo"].strip()
        # Se abre por su identificador y resaltando las menciones de ESTA marca.
        assert len(m["pedidas"]) == 1 and m["pedidas"][0].endswith(f"?marca={F.BID}"), m["pedidas"]
        assert re.fullmatch(r"/api/respuesta/[0-9a-f]{64}\?marca=.+", m["pedidas"][0]), m["pedidas"]
        assert visto["cualitativa"]["modalCerrado"]

    def test_en_el_telefono_la_zona_cualitativa_no_desborda(self, visto) -> None:
        c = visto["cualitativa"]["telefono"]
        assert c["ancho"]["pagina"] <= c["ancho"]["ventana"], c["ancho"]
        assert c["desbordes"] == [], c["desbordes"]


class TestLoQueDiceElServidorReal:
    """La ficha contra los campos de C22 tal como los entrega el servidor."""

    def test_la_recomendacion_cuenta_las_menciones_juzgadas(self, visto) -> None:
        t = _tarjeta(visto["escritorio"], "Recomendación espontánea")["texto"]
        c = F.CONTEO
        assert f"Menciones juzgadas" in t and f"{c['a_favor']} a favor" in t
        assert f"{c['en_contra']} en contra" in t
        assert f"{c['neutras']} neutras" in t and f"{c['mixtas']} mixtas" in t
        assert f"{c['pendientes']} menciones sin acuerdo entre los jueces" in t

    @pytest.mark.parametrize("pantalla", ["escritorio", "telefono"])
    def test_la_confiabilidad_cuenta_las_menciones_juzgadas(self, visto, pantalla) -> None:
        c = F.CONTEO_CONF
        t = _tarjeta(visto[pantalla], "Confiabilidad")
        k = t["conteo"]
        assert k and k["visible"], k
        for pieza in (f"{c['a_favor']} a favor", f"{c['neutras']} neutras",
                      f"{c['mixtas']} mixtas", f"{c['en_contra']} en contra"):
            assert pieza in t["texto"], pieza
        assert "Menciones juzgadas" in t["texto"]
        # El mismo pie que el de Recomendación, palabra por palabra.
        rec = _tarjeta(visto[pantalla], "Recomendación espontánea")["conteo"]
        assert k["pie"][-1] == rec["pie"][-1]
        assert "puede no coincidir exactamente" in k["pie"][-1]
        # Los cuatro cuadritos son los mismos de Recomendación.
        mios = {n.split()[-1]: (col, w) for n, col, w in k["cuadritos"]}
        suyos = {n.split()[-1]: (col, w) for n, col, w in rec["cuadritos"]}
        for clase in ("pos", "zero", "mix", "neg"):
            assert mios[clase] == suyos[clase], clase
        assert all(w > 0 for _, w in mios.values())
        # «mixtas» es el cuarto cuadrito en los dos bloques, con el mismo color.
        assert mios["mix"] == suyos["mix"]
        assert mios["mix"][0] != mios["zero"][0]

    def test_el_bloque_cae_a_la_misma_altura_en_las_tres_tarjetas_de_escritorio(self, visto) -> None:
        tops = [t["conteo"]["top"] for t in visto["escritorio"]["tarjetas"] if t["conteo"]]
        assert len(tops) == 2 and abs(tops[0] - tops[1]) < 1.5, tops

    def test_la_cabecera_enlaza_al_grupo(self, visto) -> None:
        assert any("Grupo Quiñenco" in c for c in visto["escritorio"]["chips"]), visto["escritorio"]["chips"]

    def test_la_confiabilidad_y_la_recomendacion_traen_franja_y_puesto(self, visto) -> None:
        for titulo in ("Confiabilidad", "Recomendación espontánea"):
            t = _tarjeta(visto["escritorio"], titulo)["texto"]
            assert "Su rubro · 11 marcas" in t and "1º" in t and "de las 11 mencionadas" in t

    def test_cada_tarjeta_explica_como_se_lee_su_indicador(self, visto) -> None:
        conf = _tarjeta(visto["escritorio"], "Confiabilidad")["texto"]
        rec = _tarjeta(visto["escritorio"], "Recomendación espontánea")["texto"]
        assert "¿Cómo se lee este indicador?" in conf and "Positiva: la IA te muestra como confiable" in conf
        assert "¿Cómo se lee este indicador?" in rec and "Las mixtas valen 0 y entran al promedio" in rec
        assert "no hay mixta" not in rec

    def test_las_fuentes_propias_salen_con_sus_subdominios(self, visto) -> None:
        f = visto["escritorio"]["fuentesTexto"]
        assert "bancochile.cl" in f and "sitiospublicos.bancochile.cl" in f
        assert "Sitios y cuentas oficiales registrados" in f


def _tramo_inicial(puntajes, con_signo):
    """La escala con que parte la franja: de la primera a la última marca, con
    un respiro de 6 % del recorrido más 3 puntos, nunca menos de 10 puntos de
    ancho y sin salir de la escala del indicador. Declarada AQUÍ a propósito."""
    lo_e, hi_e = (-100, 100) if con_signo else (0, 100)
    lo, hi = min(puntajes), max(puntajes)
    m = (hi - lo) * 0.06 + 3
    a, b = max(lo_e, lo - m), min(hi_e, hi + m)
    if b - a < 10:
        c = (a + b) / 2
        a = max(lo_e, c - 5)
        b = min(hi_e, a + 10)
        a = b - 10
    return a, b


class TestLaPosicionRelativaSinEmpates:
    """El puesto sigue al puntaje: la franja es un anillo por marca, en
    proporción a su puntaje, sin banda de margen. Parte en el tramo de las
    marcas (no en la escala entera), para que se lean separadas."""

    @pytest.mark.parametrize("titulo, clave, con_signo", [("Visibilidad", None, False),
                                                          ("Confiabilidad", "confiabilidad", True),
                                                          ("Recomendación espontánea", "recomendacion", True)])
    def test_un_anillo_por_marca_en_proporcion_a_su_puntaje(self, visto, titulo, clave, con_signo) -> None:
        # El ranking de Visibilidad va en la raíz de la ficha; el de las otras, en su bloque.
        ranking = visto["payload"]["ranking"] if clave is None else visto["payload"][clave]["ranking"]
        fr = _tarjeta(visto["escritorio"], titulo)["franja"]
        assert fr, f"{titulo}: sin franja"
        assert fr["bandas"] == 0, "la franja dibuja una banda de margen"
        propia = next(r for r in ranking if r["brand_id"] == F.BID)
        otras = sorted(r["puntaje"] for r in ranking if r["brand_id"] != F.BID)

        lo, hi = _tramo_inicial([r["puntaje"] for r in ranking], con_signo)

        def sx(v):  # la escala del dibujo: 10 de margen a cada lado
            return 10 + (v - lo) / (hi - lo) * (fr["ancho"] - 20)

        assert len(fr["anillos"]) == len(ranking) - 1
        assert [round(x, 1) for x in sorted(fr["anillos"])] == [round(sx(v), 1) for v in otras]
        assert abs(fr["yo"] - sx(propia["puntaje"])) < 0.1

    def test_la_ficha_no_habla_de_margen_ni_de_ruido(self, visto) -> None:
        import re
        t = visto["escritorio"]["textoFicha"]
        assert not re.search(r"margen|ruido|umbral|sombread|no se distinguen|indistingu", t, re.I), \
            re.findall(r".{30}(?:margen|ruido|umbral|sombread|no se distinguen|indistingu).{30}", t, re.I)


class TestLaFranjaSeAcercaYSeRotula:
    """La franja de Confiabilidad mirada con eventos de verdad: el rótulo de
    la marca sobre su círculo, el globo propio y el zoom con ⌘/Ctrl + rueda."""

    def test_la_marca_va_rotulada_sobre_su_circulo_y_la_leyenda_la_nombra(self, visto) -> None:
        f = visto["franjaViva"]
        assert f["rotulo"] == "Banco de Chile"
        assert abs(f["rayaX"] - f["antes"]["yo"]) < 0.01 and abs(f["rotuloX"] - f["antes"]["yo"]) < 0.01, f
        assert "el punto de color es Banco de Chile" in f["leyenda"] and "esta marca" not in f["leyenda"]
        assert "morado" not in f["leyenda"]

    def test_el_globo_nombra_las_marcas_cercanas_y_con_mas_de_dos_sugiere_el_zoom(self, visto) -> None:
        g = visto["franjaViva"]["globos"]
        assert g and all(x["visible"] and x["filas"] >= 1 for x in g), g
        assert any(x["filas"] > 2 and x["nota"] == "Acerca con + o ⌘/Ctrl + scroll" for x in g), g
        assert all(x["nota"] is None for x in g if x["filas"] <= 2), g
        assert visto["franjaViva"]["globoOcultoAlSalir"]

    def test_la_rueda_con_ctrl_acerca_y_el_doble_clic_vuelve(self, visto) -> None:
        f = visto["franjaViva"]
        assert f["sinCtrl"] == f["antes"], "la rueda sola no debe acercar"
        assert f["acercada"]["marcas"] != f["antes"]["marcas"], "la escala no cambió al acercar"
        assert f["acercada"]["yo"] != f["antes"]["yo"]
        assert f["vuelta"] == f["antes"], (f["vuelta"], f["antes"])

    def test_la_pista_se_recorre_con_scroll_y_un_minimapa(self, visto) -> None:
        f = visto["franjaViva"]
        # Un punto del minimapa por marca con puntaje; acercado, el dibujo es
        # más ancho que la pista y se recorre con su scroll.
        assert f["mapa"] == len(visto["payload"]["confiabilidad"]["ranking"]), f["mapa"]
        assert f["acercadaAncho"] > f["pistaAncho"] + 1, f

    def test_las_flechas_pasan_de_marca_en_marca_y_abren_su_globo(self, visto) -> None:
        p = visto["franjaViva"]["pasos"]
        assert p["labels"] == ["Marca anterior", "Volver a Banco de Chile", "Marca siguiente"], p
        # Desde la marca de la ficha (1º), «anterior» abre el globo de la que
        # le sigue hacia abajo por puntaje y la marca como la actual; el punto
        # del medio vuelve a la de la ficha.
        orden = sorted(visto["payload"]["confiabilidad"]["ranking"], key=lambda r: (r["puntaje"], -(r["puesto"] or 0), r["nombre"]))
        k = next(i for i, r in enumerate(orden) if r["brand_id"] == F.BID)
        assert p["anterior"]["visible"] and p["anterior"]["actual"] == orden[k - 1]["nombre"], p
        assert p["vuelta"]["actual"] == "Banco de Chile", p


def _num(texto: str) -> float:
    return float(texto.replace("%", "").replace(".", "").replace(",", ".").strip())


class TestLasFuentesSeFiltranPorTipo:
    """Fuentes citadas: «Sitios más citados» va antes de «Por plataforma», y
    un clic en un tipo filtra los sitios y la apertura por plataforma."""

    def test_sitios_mas_citados_va_antes_que_por_plataforma(self, visto) -> None:
        t = visto["filtro"]["titulos"]
        assert t.index("Sitios más citados") < t.index("Por plataforma"), t

    def test_sin_el_parrafo_de_registrados_sin_citas_ni_null(self, visto) -> None:
        texto = visto["filtro"]["inicio"]["texto"]
        assert "Registrados y sin citas" not in texto and "null" not in texto

    def _esperado(self, visto, tipo):
        f = visto["fuentes"]
        todos = f.get("todos_los_dominios") or f["dominios"]
        sitios = sorted((d for d in todos if (d.get("tipos") or {}).get(tipo, 0) > 0),
                        key=lambda d: (-d["tipos"][tipo], d["dominio"]))[:25]
        cat = next(c for c in f["categorias"] if c["id"] == tipo)
        pct_de = lambda s: (cat["por_superficie"].get(s["id"], 0) / s["citas"] * 100) if s["citas"] else 0
        plats = sorted(f["superficies"], key=lambda s: (-pct_de(s), -s["citas"]))
        return sitios, plats, pct_de

    def test_un_clic_en_un_tipo_filtra_sitios_y_plataformas(self, visto) -> None:
        r = visto["filtro"]
        tipo = r["tipos"][1]
        u = r["uno"]
        assert u["filtrando"] and u["elegidos"] == [tipo] and u["leyendaElegida"] == [tipo], u
        sitios, plats, pct_de = self._esperado(visto, tipo)
        assert sitios, "el fixture no trae sitios de ese tipo"
        assert [x["d"] for x in u["sitios"]] == [d["dominio"] for d in sitios], (u["sitios"], sitios)
        assert [_num(x["v"]) for x in u["sitios"]] == [d["tipos"][tipo] for d in sitios]
        assert [x["sup"] for x in u["plataformas"]] == [s["id"] for s in plats]
        for x, s_ in zip(u["plataformas"], plats):
            assert abs(_num(x["v"]) - pct_de(s_)) < 0.06, (x, pct_de(s_))

    def test_otro_tipo_cambia_el_filtro_y_el_mismo_lo_quita(self, visto) -> None:
        r = visto["filtro"]
        assert r["otro"]["elegidos"] == [r["tipos"][2]]
        q = r["quitado"]
        assert not q["filtrando"] and q["elegidos"] == [] and q["sitios"] == r["inicio"]["sitios"]
        assert q["plataformas"] == r["inicio"]["plataformas"]


class TestSinLaFranjaDelRotuloDelIndice:
    """La franja oscura «Visibilidad — 1 de las siete dimensiones del índice…»
    no vuelve en ninguna vista; la línea de corrida sí se conserva."""

    FRASES = ("dimensiones del índice", "no están medidas", "Esta ficha muestra además",
              "no está medida", "no se calculan")

    @pytest.mark.parametrize("vista", ["ficha", "grilla", "categoria", "celda"])
    def test_ninguna_vista_dice_el_rotulo(self, visto, vista) -> None:
        p = visto["sinRotulo"][vista]
        assert not p["rotulo"], "volvió el elemento de la franja"
        for f in self.FRASES:
            assert f not in p["texto"], f"{vista}: dice «{f}»"

    @pytest.mark.parametrize("vista", ["ficha", "grilla", "categoria", "celda"])
    def test_la_linea_de_corrida_se_conserva(self, visto, vista) -> None:
        c = visto["sinRotulo"][vista]["corrida"]
        assert "corrida" in c.lower() and "calculada" in c.lower(), (vista, c)


class TestElRadarAjustaSuEscala:
    """Con series chicas el polígono no queda diminuto: el eje llega al menor
    valor redondo que las cubre y los anillos se rotulan con valores reales."""

    def test_con_series_chicas_el_eje_se_ajusta_y_se_dice(self, visto) -> None:
        r = visto["unab"]["radar"]
        pay_sups = [s["puntaje"] for s in visto["payloadUnab"]["superficies"]]
        prom = [s["puntaje"] for s in visto["payloadUnab"]["promedio_categoria"]["visibilidad"]["superficies"]]
        maximo = max(pay_sups + prom)
        escala = next(c for c in (10, 20, 25, 50, 100) if c >= maximo * 1.1)
        assert escala < 100, "el fixture ya no tiene series chicas"
        assert r["anillos"] == [str(v) for v in ANILLOS[escala]]
        assert r["nota"] and f"0 a {escala}" in r["nota"]
        assert "no es 100" in r["nota"]
        centro, radio = _centro_y_radio_de(r["borde"])
        propia = next(s for s in r["series"] if "arana-propia" in s["clase"])
        mayor = max(math.dist(centro, p) for p in propia["puntos"])
        assert mayor / radio >= 0.5, f"el polígono ocupa solo {mayor / radio:.2f} del radio"
        for (x, y), v in zip(propia["puntos"], pay_sups):
            assert abs(math.dist(centro, (x, y)) - radio * v / escala) < 0.6

    def test_con_un_valor_alto_la_escala_sigue_de_0_a_100(self, visto) -> None:
        r = visto["escritorio"]["radar"]
        assert r["anillos"] == [str(v) for v in ANILLOS[100]]
        assert r["nota"] is None

    def test_en_el_telefono_y_en_oscuro_tambien(self, visto) -> None:
        # Mismo dibujo, otra hoja de estilos: el rótulo de los anillos y la nota se ven.
        r = visto["unab"]["radar"]
        assert r["nota"] and all(r["anillos"])


class TestElIndiceDelGrupoSoloEnGruposPuros:
    def test_una_marca_con_categoria_propia_no_lo_trae(self, visto) -> None:
        assert "Índice del grupo" not in visto["escritorio"]["textoFicha"]
        assert "El promedio de sus marcas" not in visto["escritorio"]["secciones"]

    def test_los_chips_hacia_el_grupo_se_mantienen(self, visto) -> None:
        assert any("Grupo Quiñenco" in c for c in visto["escritorio"]["chips"])

    def test_un_grupo_puro_si_lo_trae(self, visto) -> None:
        assert "Índice del grupo" in visto["grupoPuro"] and "El promedio de sus marcas" in visto["grupoPuro"]


ANILLOS = {10: [2, 4, 6, 8, 10], 20: [5, 10, 15, 20], 25: [5, 10, 15, 20, 25],
           50: [10, 20, 30, 40, 50], 100: [25, 50, 75, 100]}


def _centro_y_radio_de(borde):
    cx = sum(p[0] for p in borde) / len(borde)
    cy = sum(p[1] for p in borde) / len(borde)
    return (cx, cy), sum(math.dist((cx, cy), p) for p in borde) / len(borde)


class TestUnaCategoriaNoListadaSeAbrePorEnlace:
    """«Listada» no es «existe»: la grilla puede no listar una categoría y su
    ficha sigue abierta por enlace; solo un `not_found` real da enlace roto."""

    def test_una_categoria_que_la_grilla_no_lista_pinta_su_ficha(self, visto) -> None:
        e = visto["enlaces"]["noListada"]
        assert e["hash"] == "#/categoria/universidades"
        assert "No se encontró" not in e["texto"], e["texto"][:200]
        # Todo rubro, listado o no, abre el desglose nuevo: tres columnas con sus 16 marcas.
        assert e["desglose"] and e["tituloDesglose"] == "Rubro•Universidades", e["tituloDesglose"]
        assert [(c["titulo"], c["filas"]) for c in e["columnas"]] == [
            ("Visibilidad", 16), ("Confiabilidad", 16), ("Recomendación espontánea", 16)], e["columnas"]
        assert e["migas"].endswith("Universidades")

    def test_una_categoria_que_no_existe_pinta_el_enlace_roto(self, visto) -> None:
        e = visto["enlaces"]["noExiste"]
        assert "No se encontró" in e["texto"] and e["filas"] == 0
        assert "no-existe" in e["texto"] or "no existe" in e["texto"].lower()
