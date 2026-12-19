"""El comparador de la ficha MIRADO en un navegador de verdad (C22 §8).

Contra la app real del panel con el store de Banca (`datos_ficha`), entrando
como **invitado**: lo que el comparador muestra a quien no es de la organización.

1. `?vs=` suma la segunda serie a cada gráfico (reloj, franja, radar, barras
   y fuentes) y atenúa el promedio de la categoría.
2. `&cartera=` muestra los cuatro paneles contra el promedio de solo esas
   marcas, y ese promedio pasa a ser la referencia de toda la ficha.
3. Una `vs` o una marca de cartera inválida, de otra categoría o la propia se
   ignoran sin romper la ficha y salen de la dirección.
4. Con clics: comparar, armar la cartera, quitar una marca y Atrás.
5. Nunca se pide la zona cualitativa de otra marca y no aparece nada privado.
6. A 390 px, en los dos temas, sin scroll horizontal.

**Distinguir «no pasó nada» de «no pude mirar»:** sin `node` o sin Chrome el
test se salta diciendo por qué; `PANEL_PINTURA=exigir` lo vuelve fallo.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import pytest
import uvicorn

from tests.api.navegador import chrome as _chrome
from tests.api.navegador import correr
from tests.api.panel import datos_ficha as F

RAIZ = Path(__file__).resolve().parents[3]
ARNES = Path(__file__).parent / "comparador_arnes_panel.mjs"
EXIGIR = os.environ.get("PANEL_PINTURA") == "exigir"
VS = "bci"
CARTERA = ["santander-chile", "bancoestado"]
#: Casi empatada con la marca en Visibilidad: sus rótulos de la franja chocarían.
VS_CERCANA = "bancoestado"


def _falta(que: str):
    msg = (f"No se pudo MIRAR el comparador: falta {que}. «No pude mirar» no es «está bien»; "
           "PANEL_PINTURA=exigir lo convierte en fallo.")
    if EXIGIR:
        pytest.fail(msg)
    pytest.skip(msg)


@contextmanager
def _servidor():
    cfg = uvicorn.Config(F.servidor_de_ficha(True, invitado=True), host="127.0.0.1", port=0, log_level="error")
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
    with _servidor() as url:
        args = ["node", str(ARNES), url, _chrome(), F.BID, VS, ",".join(CARTERA), F.UID, VS_CERCANA]
        if os.environ.get("PANEL_CAPTURAS"):
            args += ["--capturas", os.environ["PANEL_CAPTURAS"]]
        proc = correr(args, cwd=RAIZ, capture_output=True, text=True, timeout=600,
                              env={**os.environ, "COMPARADOR_ESPERA": "40"})
    if proc.returncode != 0:
        raise AssertionError(f"el arnés no pudo mirar el comparador:\n{proc.stderr[-3000:]}")
    return json.loads(proc.stdout)


def _card(m: dict, titulo: str) -> dict:
    return next(t for t in m["tarjetas"] if t["titulo"] == titulo)


TITULOS = ("Visibilidad", "Confiabilidad", "Recomendación espontánea")


# ── 1 · Sin comparar, la ficha de siempre ────────────────────────────────


def test_sin_comparar_no_hay_segunda_serie_ni_cartera(visto) -> None:
    m = visto["sinComparar"]["escritorio"]
    assert m["hash"] == f"#/marca/{F.BID}"
    assert "comparando" not in m["clase"].split()
    assert all(t["arcosComparada"] == 0 and t["barrasComparadas"] == 0 for t in m["tarjetas"])
    assert m["radarSeries"] == ["arana-serie arana-tenue", "arana-serie arana-propia"]
    assert m["cartera"] is None and m["fuentesSeries"] == []
    assert [i["on"] for i in m["interruptores"]] == ["false"], "solo el interruptor de comparar, apagado"


# ── 2 · Con ?vs= ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("titulo", TITULOS)
def test_cada_reloj_suma_el_arco_de_la_comparada_y_su_leyenda(visto, titulo) -> None:
    t = _card(visto["conVs"]["escritorio"], titulo)
    assert t["arcosComparada"] == 1 and t["arcosPropia"] == 1
    assert t["leyendaSeries"] and "Bci" in t["leyendaSeries"] and "Banco de Chile" in t["leyendaSeries"]
    assert t["franjaComparada"] == 1, "la franja de la categoría marca a la comparada"


@pytest.mark.parametrize("titulo,dimension,signo", [("Visibilidad", "visibilidad", ""), ("Confiabilidad", "confiabilidad", "+")])
def test_la_leyenda_del_reloj_dice_la_cifra_de_cada_marca(visto, titulo, dimension, signo) -> None:
    """Las cifras salen del ranking del store de la ficha, a un decimal con coma."""
    pts = {r["id"]: r["puntaje"] for r in F._ranking(dimension)}
    cifra = lambda v: signo + f"{v:.1f}".replace(".", ",")
    esperada = f"Banco de Chile {cifra(pts[F.BID])}Bci {cifra(pts[VS])}"
    assert _card(visto["conVs"]["escritorio"], titulo)["leyendaSeries"] == esperada


@pytest.mark.parametrize("titulo", TITULOS[1:])
def test_cada_barra_por_plataforma_suma_la_de_la_comparada(visto, titulo) -> None:
    t = _card(visto["conVs"]["escritorio"], titulo)
    assert t["barras"] > 0 and t["barrasComparadas"] == t["barras"]
    assert t["barrasConValor"] == t["barras"], "la comparada tiene dato en todas las plataformas del fixture"


@pytest.mark.parametrize("titulo", TITULOS)
def test_la_frase_de_comparacion_nombra_la_dimension_con_el_titulo_de_la_tarjeta(visto, titulo) -> None:
    """El nombre de la dimensión no se escribe en el front: sale del título."""
    f = _card(visto["conVs"]["escritorio"], titulo)["fraseComparacion"]
    dim = titulo[0].lower() + titulo[1:]
    assert f and (f"pts en {dim}." in f or f"puntaje de {dim}." in f), f


@pytest.mark.parametrize("titulo", TITULOS[1:])
def test_las_barras_dicen_quien_es_quien_y_la_comparada_va_del_mismo_grosor(visto, titulo) -> None:
    t = _card(visto["conVs"]["escritorio"], titulo)
    assert t["quienEsQuien"] == ["Banco de Chile", "Bci"], t["quienEsQuien"]
    assert t["altos"] and len(t["altos"]) == 2 and t["altos"][0] == t["altos"][1], t["altos"]
    assert t["globoBarra"] == ["Banco de Chile", "Bci", "Promedio del rubro"], t["globoBarra"]
    assert "barra delgada" not in visto["conVs"]["escritorio"]["texto"]


@pytest.mark.parametrize("estado", ["sinComparar", "conVs"])
def test_cada_barra_redondea_solo_el_extremo_lejos_del_cero(visto, estado) -> None:
    for titulo in TITULOS[1:]:
        for e in _card(visto[estado]["escritorio"], titulo)["esquinas"]:
            assert e["radio"] == ("4px 0px 0px 4px" if e["izq"] else "0px 4px 4px 0px"), (titulo, e)


def test_el_radar_pone_la_comparada_entre_la_referencia_y_la_marca(visto) -> None:
    m = visto["conVs"]["escritorio"]
    """Comparando, el radar lleva dos series: la comparada detrás de la marca.
    El promedio no se dibuja (ni en la leyenda, la tabla o el globo)."""
    assert m["radarSeries"] == ["arana-serie arana-comparada", "arana-serie arana-propia"]
    assert "Bci" in m["radarTabla"] and not any("Promedio" in t for t in m["radarTabla"]), m["radarTabla"]


def test_el_globo_del_radar_da_la_marca_y_la_comparada_en_cada_plataforma(visto) -> None:
    g = visto["conVs"]["escritorio"]["radarGlobo"]
    assert g and g["titulos"] == 0, "un <title> en el radar tapa el globo con el del navegador"
    assert g["ejes"] and all(e["visible"] and e["resalte"] for e in g["ejes"]), g
    for e in g["ejes"]:
        assert e["nombres"] == ["Banco de Chile", "Bci"], e
        assert "null" not in e["texto"] and "undefined" not in e["texto"], e
    assert g["ocultoAlSalir"]


def test_las_fuentes_suman_la_barra_de_la_comparada(visto) -> None:
    m = visto["conVs"]["escritorio"]
    assert m["fuentesSeries"] == ["Banco de Chile", "Bci"]
    assert m["fuentesPlataformaComparada"] > 0


def test_por_plataforma_comparando_la_plataforma_va_una_vez_y_una_linea_por_marca(visto) -> None:
    """Cada plataforma una sola vez a la izquierda; a su lado la marca arriba
    y la comparada abajo. Sin citas de la comparada ahí, la línea lo dice."""
    g = visto["conVs"]["escritorio"]["fuentesGrupos"]
    assert g, "comparando, «Por plataforma» no se agrupa por plataforma"
    assert len({x["plat"] for x in g}) == len(g)
    for x in g:
        assert [l["quien"] for l in x["lineas"]] == ["Banco de Chile", "Bci"], x
        assert x["lineas"][0]["barra"], x
        c = x["lineas"][1]
        assert c["barra"] or c["sin"] == "Sin citas en esta plataforma", x


def test_con_vs_el_reloj_no_dibuja_el_promedio_de_la_categoria(visto) -> None:
    """Comparando dos marcas sin cartera, el promedio sale del reloj y de su
    leyenda: tres referencias confundían y su rótulo no cabía."""
    for titulo in TITULOS:
        sin = _card(visto["sinComparar"]["escritorio"], titulo)
        con = _card(visto["conVs"]["escritorio"], titulo)
        assert sin["opacidadCuna"] is not None and sin["rotuloPromedio"], titulo
        assert con["opacidadCuna"] is None and con["rotuloPromedio"] == [], (titulo, con["rotuloPromedio"])
        assert con["leyendaPromedio"] is None or "Promedio del rubro:" not in con["leyendaPromedio"], titulo


@pytest.mark.parametrize("titulo", TITULOS)
def test_el_arco_de_la_comparada_va_por_fuera_con_su_rotulo(visto, titulo) -> None:
    """La comparada va pegada por fuera del arco de la marca (radio 70 + 8 de
    medio grosor + 2 de aire + 3,5 de su medio grosor), rotulada con su nombre
    y su cifra en pts; el nombre de la marca de la ficha va sobre la cifra."""
    t = _card(visto["conVs"]["escritorio"], titulo)
    assert t["radioComparada"] == pytest.approx(83.5, abs=0.01), t["radios"]
    assert max(t["radios"]) == t["radioComparada"], "la comparada no es el arco de afuera"
    assert t["rotuloComparada"][0] == "Bci" and t["rotuloComparada"][-1].endswith(" pts"), t["rotuloComparada"]
    assert t["nombrePropia"] == "Banco de Chile"
    assert _card(visto["sinComparar"]["escritorio"], titulo)["nombrePropia"] is None


@pytest.mark.parametrize("estado", ["conVs", "conCartera"])
def test_ningun_dato_se_pinta_en_morado(visto, estado) -> None:
    """La comparada y la cartera no tienen color propio: nada pintado en la
    ficha (datos ni controles) lleva tono morado."""
    m = visto[estado]["escritorio"]
    assert m["morados"] == [], m["morados"]


def test_el_arco_de_la_comparada_es_el_color_de_la_marca_al_50(visto) -> None:
    """En Visibilidad las dos marcas van en el mismo azul; la comparada, al 50 %."""
    a = visto["conVs"]["escritorio"]["arcos"]
    assert a["propia"] and a["comparada"], a
    assert a["comparada"]["trazo"] == a["propia"]["trazo"], a
    assert float(a["comparada"]["opacidad"]) == 0.5 and float(a["propia"]["opacidad"]) == 1.0, a


def _alfa(css: str) -> float:
    n = re.findall(r"-?\d+\.?\d*", css)
    return float(n[3]) if len(n) > 3 else 1.0


def test_en_la_cartera_la_propia_va_a_color_pleno_y_las_demas_al_50(visto) -> None:
    c = visto["conCartera"]["escritorio"]["cartera"]
    for p in c["paneles"][:3]:
        for f in p["filas"]:
            if not f["fondo"]:
                continue
            esperado = 1.0 if f["marca"] == F.BID else 0.5
            assert _alfa(f["fondo"]) == pytest.approx(esperado, abs=0.01), (p["titulo"], f["marca"], f["fondo"])


#: Dónde se mira la franja con dos rótulos: la comparada de siempre (lejos de
#: la marca) y una casi empatada, en escritorio y en el teléfono.
FRANJAS = [("conVs", "escritorio", "Bci"), ("vsCercana", "escritorio", "BancoEstado"),
           ("vsCercana", "movil", "BancoEstado")]


def test_con_la_comparada_cercana_los_rotulos_de_la_franja_si_chocarian(visto) -> None:
    """Sin esto los dos de abajo pasan sin mirar nada: si los rótulos quedan
    lejos, nunca hubo que apartarlos. Los círculos casi coinciden, así que
    en una misma línea los textos se montarían."""
    for pantalla in ("escritorio", "movil"):
        t = _card(visto["vsCercana"][pantalla], "Visibilidad")
        rot, rayas = t["rotulosFranja"], t["rayasFranja"]
        assert all(x["x1"] > x["x0"] for x in rot), (pantalla, rot)
        medio = (rot[0]["x1"] - rot[0]["x0"] + rot[1]["x1"] - rot[1]["x0"]) / 2
        assert abs(rayas[0]["x"] - rayas[1]["x"]) < medio, (pantalla, rot, rayas)


@pytest.mark.parametrize("titulo", TITULOS)
@pytest.mark.parametrize("estado,pantalla,comparada", FRANJAS)
def test_la_franja_rotula_a_las_dos_marcas_sin_que_se_monten(visto, titulo, estado, pantalla, comparada) -> None:
    r = _card(visto[estado][pantalla], titulo)["rotulosFranja"]
    assert [x["t"] for x in r] == ["Banco de Chile", comparada], r
    a, b = r
    se_montan = a["x0"] < b["x1"] and b["x0"] < a["x1"] and a["y0"] < b["y1"] and b["y0"] < a["y1"]
    assert not se_montan, r


@pytest.mark.parametrize("titulo", TITULOS)
@pytest.mark.parametrize("estado,pantalla,comparada", FRANJAS)
def test_la_rayita_de_cada_rotulo_de_la_franja_no_cruza_el_otro_rotulo(visto, titulo, estado, pantalla, comparada) -> None:
    t = _card(visto[estado][pantalla], titulo)
    rot, rayas = t["rotulosFranja"], t["rayasFranja"]
    assert len(rot) == len(rayas) == 2, (rot, rayas)
    for i, raya in enumerate(rayas):
        otro = rot[1 - i]
        cruza = otro["x0"] < raya["x"] < otro["x1"] and raya["y0"] < otro["y1"] and otro["y0"] < raya["y1"]
        assert not cruza, (titulo, rot[i]["t"], raya, otro)


def test_la_direccion_con_vs_se_conserva_al_recargar(visto) -> None:
    m = visto["conVs"]["escritorio"]
    assert m["hash"] == f"#/marca/{F.BID}?vs={VS}"
    assert "comparando" in m["clase"].split()


# ── 3 · La cartera ───────────────────────────────────────────────────────


def test_la_cartera_muestra_los_cuatro_paneles_con_sus_marcas(visto) -> None:
    c = visto["conCartera"]["escritorio"]["cartera"]
    assert c["chips"] == [F.BID, VS, *CARTERA]
    assert [p["titulo"] for p in c["paneles"]] == [*TITULOS, "Fuentes citadas"]
    for p in c["paneles"]:
        assert sorted(f["marca"] for f in p["filas"]) == sorted([F.BID, VS, *CARTERA])


def test_el_promedio_de_la_cartera_en_pantalla_es_el_de_esas_cuatro_marcas(visto) -> None:
    p = visto["conCartera"]["escritorio"]["cartera"]["paneles"][0]
    # Visibilidad del fixture: 55,4853 + 83,452 + 77,6053 + 55,4653 = 272,0079;
    # / 4 = 68,001975 → «68,0».
    assert p["promedio"] == "68,0"


def test_la_bajada_de_la_cartera_no_habla_de_toda_la_ficha(visto) -> None:
    """Con cartera se ven solo sus paneles: la bajada no promete «toda la ficha»."""
    b = visto["conCartera"]["escritorio"]["cartera"]["bajada"]
    assert b.endswith("El promedio de referencia es el de solo estas marcas."), b
    assert "toda la ficha" not in b


def test_el_promedio_de_la_cartera_es_una_raya_que_cruza_todas_las_barras(visto) -> None:
    for p in visto["conCartera"]["escritorio"]["cartera"]["paneles"][:3]:
        assert p["rayasDePromedio"] == 1, p["titulo"]
        assert p["rotuloPromedio"].startswith("Promedio de tu selección") and p["rotuloPromedio"].endswith(" pts"), p["rotuloPromedio"]
        r = p["rayaSobrePista"]
        assert abs(r["medido"] - r["pedido"]) < 1.0 and r["cruza"], (p["titulo"], r)


def test_en_la_cartera_la_marca_y_la_comparada_llevan_el_nombre_del_color_de_su_barra(visto) -> None:
    for p in visto["conCartera"]["escritorio"]["cartera"]["paneles"][:3]:
        n = {x["marca"]: x for x in p["nombres"]}
        assert n[F.BID]["color"] == n[F.BID]["barra"], (p["titulo"], n[F.BID])
        assert n[VS]["color"] != n[CARTERA[0]]["color"], (p["titulo"], n[VS], n[CARTERA[0]])
    # En Visibilidad las dos van en el mismo azul: el nombre de la comparada,
    # a color pleno, es el mismo que el de la marca.
    v = {x["marca"]: x for x in visto["conCartera"]["escritorio"]["cartera"]["paneles"][0]["nombres"]}
    assert v[VS]["color"] == v[F.BID]["color"], (v[VS], v[F.BID])


def test_con_cartera_la_referencia_de_la_ficha_es_la_de_la_cartera(visto) -> None:
    m = visto["conCartera"]["escritorio"]
    for titulo in TITULOS:
        t = _card(m, titulo)
        assert t["rotuloPromedio"][:1] == ["Promedio"], t["rotuloPromedio"]
        assert float(t["opacidadCuna"]) == 1.0, "con cartera el promedio no se atenúa: es la referencia"
    assert m["fuentesSeries"] == ["Banco de Chile", "Bci", "Promedio de tu selección"]
    assert m["cartera"]["paneles"][3]["promedioFuentes"], "el panel de fuentes trae el reparto de la cartera"


# ── 4 · Lo inválido se ignora ────────────────────────────────────────────


@pytest.mark.parametrize("clave", ["vsNoExiste", "vsOtraCategoria", "vsLaMisma", "carteraSinVs"])
def test_una_comparacion_invalida_se_ignora_y_sale_de_la_direccion(visto, clave) -> None:
    m = visto["invalidas"][clave]
    assert m is not None, "la ficha no se pintó"
    assert m["hash"] == f"#/marca/{F.BID}"
    assert m["clase"] == "ficha"
    assert len(m["tarjetas"]) == 3, "la ficha sigue entera"


def test_en_la_cartera_solo_quedan_las_marcas_validas(visto) -> None:
    m = visto["invalidas"]["carteraMezclada"]
    assert m["hash"] == f"#/marca/{F.BID}?vs={VS}&cartera={CARTERA[0]}"
    assert m["cartera"]["chips"] == [F.BID, VS, CARTERA[0]]


# ── 5 · Con clics ────────────────────────────────────────────────────────


def test_el_boton_abre_el_selector_con_la_propia_marca_fija(visto) -> None:
    c = visto["clics"]
    assert c["modalAbierto"] is True
    assert VS in c["opciones"]
    # La marca de la ficha va arriba del diálogo, fuera de las opciones: no se puede quitar.
    assert c["propia"] is None and F.BID not in c["opciones"], c
    assert c["base"], "falta la marca de la ficha arriba del diálogo"


def test_elegir_una_marca_la_compara_y_la_publica(visto) -> None:
    c = visto["clics"]
    assert c["modalCerrado"] is True
    assert c["trasElegir"]["hash"] == f"#/marca/{F.BID}?vs={VS}"
    assert "comparando" in c["trasElegir"]["clase"].split()


def test_armar_quitar_y_volver_atras(visto) -> None:
    c = visto["clics"]
    assert c["trasCartera"]["hash"] == f"#/marca/{F.BID}?vs={VS}&cartera={','.join(CARTERA)}"
    assert c["trasQuitar"]["hash"] == f"#/marca/{F.BID}?vs={VS}&cartera={CARTERA[1]}"
    assert c["trasAtras"]["hash"] == c["trasCartera"]["hash"]
    assert c["trasAtras"]["cartera"]["chips"] == [F.BID, VS, *CARTERA]


def test_pasar_por_una_marca_la_resalta_en_los_cuatro_paneles(visto) -> None:
    r = visto["clics"]["resaltado"]
    assert r["resaltada"] == VS
    assert r["filas"] == 4


# ── 6 · Nada privado, nada de otra marca ─────────────────────────────────


def _estados(visto) -> list[dict]:
    out = []
    for k in ("sinComparar", "conVs", "conCartera"):
        out += [visto[k]["escritorio"], visto[k]["movil"]]
    out += list(visto["invalidas"].values())
    out += [visto["clics"][k] for k in ("trasElegir", "trasCartera", "trasQuitar", "trasAtras")]
    return out


def test_solo_se_pide_la_zona_cualitativa_de_la_marca_de_la_ficha(visto) -> None:
    pedidas = {u for m in _estados(visto) for u in m["pedidas"] if "/cualitativa" in u}
    assert pedidas, "la ficha tenía que pedir la suya"
    ajenas = [u for u in pedidas if not u.startswith(f"/api/marca/{F.BID}/cualitativa")]
    assert not ajenas, f"se pidió la zona cualitativa de otra marca: {ajenas}"


def test_un_invitado_no_ve_nada_privado_con_el_comparador(visto) -> None:
    for m in _estados(visto):
        assert "Zona privada" not in m["texto"]


# ── 7 · Teléfono y temas ─────────────────────────────────────────────────


@pytest.mark.parametrize("estado", ["sinComparar", "conVs", "conCartera"])
@pytest.mark.parametrize("vista", ["movil", "movilOscuro"])
def test_a_390_px_no_hay_scroll_horizontal(visto, estado, vista) -> None:
    m = visto[estado][vista]
    assert m["ancho"]["pagina"] <= m["ancho"]["ventana"], m["ancho"]
    assert not m["desbordes"], f"{estado}/{vista}: se sale del ancho: {m['desbordes']}"


def test_en_el_telefono_las_barras_de_la_cartera_van_debajo_y_a_todo_el_ancho(visto) -> None:
    """A 390 px no hay sitio para logo, nombre, barra y cifra en una línea: la
    barra baja a su propia fila y ocupa el ancho entero."""
    for p in visto["conCartera"]["movil"]["cartera"]["paneles"]:
        assert p["pistaSobreFila"] and p["pistaSobreFila"] > 0.8, (p["titulo"], p["pistaSobreFila"])
    for p in visto["conCartera"]["escritorio"]["cartera"]["paneles"]:
        assert p["pistaSobreFila"] and p["pistaSobreFila"] < 0.8, (p["titulo"], p["pistaSobreFila"])


# ── 8 · Los textos que se ven ────────────────────────────────────────────

VOSEO = re.compile(
    r"\b(vos|tenés|podés|querés|elegí|agregá|quitá|sumá|compará|armá|buscá|tocá|pasá|"
    r"aplicá|cancelá|cambiá|mirá|acá|marcás|marcá|elegís)\b", re.I)


def test_ningun_texto_visible_trae_jerga_ni_voseo(visto) -> None:
    textos = [m["texto"] for m in _estados(visto)] + [visto["clics"]["textoModal"], visto["clics"]["textoModalCartera"]]
    for t in textos:
        assert not re.search(r"DEC-\d|\.py\b|\.js\b|\.css\b|brand_id|matcher", t), t[:200]
        assert not VOSEO.search(t), VOSEO.search(t).group(0)
    assert "Elige una o más marcas" in visto["clics"]["textoModalCartera"]
    assert "promedio: tu selección" in visto["clics"]["textoModalCartera"]
