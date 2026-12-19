"""El movimiento de los gráficos de la ficha, MIRADO en un navegador de verdad.

Contra la app real del panel con el store de Banca (`datos_ficha`), como
invitado. Las series de cada gráfico (reloj y su cifra, franja, radar, barras
por plataforma, fuentes por tipo y por plataforma, sitios más citados, la
cartera) se mueven al entrar y al cambiar la comparación. Lo que se asevera:

1. Al terminar, cada gráfico es EXACTAMENTE el de sin movimiento: atributos de
   dibujo, estilos, cajas en pantalla y texto, en cuatro situaciones (sin
   comparar, con `?vs=`, con cartera y al quitar la comparación).
2. Con `prefers-reduced-motion: reduce` el estado final es inmediato.
3. Con movimiento, lo primero que se ve no es lo último (sin esto, el punto 1
   no probaría nada) y una serie que cambia parte de su valor anterior.
4. Cinco cambios seguidos terminan en el estado correcto, sin nada colgado.
5. A 390 px no hay scroll horizontal mientras algo se mueve.
6. Cambiar de tema cruza los colores solo si hay movimiento.

**Distinguir «no pasó nada» de «no pude mirar»:** sin `node` o sin Chrome el
test se salta diciendo por qué; `PANEL_PINTURA=exigir` lo vuelve fallo.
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

from tests.api.navegador import chrome as _chrome
from tests.api.navegador import correr
from tests.api.panel import datos_ficha as F

RAIZ = Path(__file__).resolve().parents[3]
ARNES = Path(__file__).parent / "animaciones_arnes_panel.mjs"
EXIGIR = os.environ.get("PANEL_PINTURA") == "exigir"
VS = "bci"
OTRA_VS = "santander-chile"
CARTERA = ["santander-chile", "bancoestado"]
SITUACIONES = ("sin", "vs", "cartera", "quitar")


def _falta(que: str):
    msg = (f"No se pudo MIRAR el movimiento de la ficha: falta {que}. «No pude mirar» no es "
           "«está bien»; PANEL_PINTURA=exigir lo convierte en fallo.")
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
        args = ["node", str(ARNES), url, _chrome(), F.BID, VS, OTRA_VS, ",".join(CARTERA)]
        proc = correr(args, cwd=RAIZ, capture_output=True, text=True, timeout=600)
    if proc.returncode != 0:
        raise AssertionError(f"el arnés no pudo mirar el movimiento:\n{proc.stderr[-3000:]}")
    return json.loads(proc.stdout)


def _diferencia(a: dict | None, b: dict | None) -> str | None:
    """La primera diferencia entre dos fotos de la ficha, dicha para leerla."""
    if a is None or b is None:
        return f"falta una foto: {a is None=} {b is None=}"
    if a["clase"] != b["clase"]:
        return f"clase de la ficha: {a['clase']!r} ≠ {b['clase']!r}"
    if len(a["nodos"]) != len(b["nodos"]):
        return f"cantidad de nodos: {len(a['nodos'])} ≠ {len(b['nodos'])}"
    for i, (x, y) in enumerate(zip(a["nodos"], b["nodos"])):
        if x != y:
            campos = [k for k in x if x[k] != y.get(k)]
            return (f"nodo {i} <{x['tag']} class={x['clase']!r} mueve={x['mueve']!r}>: "
                    + "; ".join(f"{k}: {x[k]!r} ≠ {y[k]!r}" for k in campos))
    if a["texto"] != b["texto"]:
        k = next((i for i, (p, q) in enumerate(zip(a["texto"], b["texto"])) if p != q), min(len(a["texto"]), len(b["texto"])))
        return f"texto distinto desde {a['texto'][max(0, k - 40):k + 40]!r}"
    return None


# ── 1 · Al terminar, lo mismo que sin movimiento ─────────────────────────


@pytest.mark.parametrize("sit", SITUACIONES)
def test_al_terminar_cada_grafico_es_identico_al_de_sin_movimiento(visto, sit: str) -> None:
    s = visto["situaciones"][sit]
    assert s["conMov"]["quieto"], f"{sit}: el movimiento no terminó (quedó algo moviéndose)"
    assert s["conMov"]["hash"] == s["sinMov"]["hash"]
    dif = _diferencia(s["conMov"]["final"], s["sinMov"]["final"])
    assert dif is None, (
        f"{sit}: al terminar de moverse, la ficha no es la de sin movimiento — el movimiento "
        f"cambió una cifra o una geometría: {dif}")


def test_la_foto_mira_las_series_que_se_mueven(visto) -> None:
    """Si la foto no viera los nodos que se mueven, el test de arriba sería verde en vacío."""
    nodos = visto["situaciones"]["cartera"]["sinMov"]["final"]["nodos"]
    claves = {n["mueve"].split("|")[0] for n in nodos if n["mueve"]}
    assert {"reloj", "franja", "radar", "barras", "fuentes", "cartera"} <= claves, claves


# ── 2 · Sin movimiento, el final es inmediato ────────────────────────────


@pytest.mark.parametrize("sit", SITUACIONES)
def test_sin_movimiento_el_estado_final_es_inmediato(visto, sit: str) -> None:
    s = visto["situaciones"][sit]["sinMov"]
    assert not s["vio"], f"{sit}: con prefers-reduced-motion la página dijo que algo se movía"
    dif = _diferencia(s["temprano"], s["final"])
    assert dif is None, f"{sit}: sin movimiento, lo primero que se ve no es el estado final: {dif}"


# ── 3 · Con movimiento, sí se mueve, y desde donde estaba ────────────────


@pytest.mark.parametrize("sit", ("sin", "vs", "cartera"))
def test_con_movimiento_lo_primero_que_se_ve_no_es_el_final(visto, sit: str) -> None:
    s = visto["situaciones"][sit]["conMov"]
    assert s["vio"], f"{sit}: la página nunca dijo que algo se movía"
    assert _diferencia(s["temprano"], s["final"]) is not None, (
        f"{sit}: con movimiento, la primera imagen ya era la final: no hubo movimiento")


# Se pintan con el índice (las barras de la cartera también: su transición CSS
# arranca ahí) y se miran en ese instante; las fuentes llegan aparte y cada
# serie suya se mira en lo primero que se pintó de ella (`primeras`: al empezar
# el segundo cuadro desde que se insertó, medido en cuadros y no en reloj).
FAMILIAS_DEL_INDICE = {"reloj-arco", "reloj-cifra", "franja", "radar", "barras", "cartera-barras"}
FAMILIAS_QUE_LLEGAN_APARTE = {"fuentes-tipo", "fuentes-sup", "cartera-fuentes"}
# Solo sin comparar: con comparación, los sitios se ocultan.
FAMILIAS_SOLO_DE_LA_MARCA = {"fuentes-sitio"}


def _familias_que_se_movieron(temprano: dict, final: dict) -> set[str]:
    """Las familias de series (`reloj|…`, `fuentes|…`; las barras de la cartera
    por su clase) con al menos un nodo DIBUJADO distinto (atributos, estilo o
    texto) entre la primera foto y la última. La caja no cuenta: lo que llega
    después arriba (la cartera) corre el índice sin que nada se mueva."""
    dibujo = lambda n: (n["attrs"], n["estilo"], n["txt"])  # noqa: E731
    def familia(n):
        if not n["mueve"]:
            # Sin clave propia: las barras de la cartera (CSS) y el polígono de
            # cada serie del radar (la clave la lleva su grupo).
            clases = n["clase"].split()
            return "cartera-barras" if "c-barra" in clases else "radar" if "arana-area" in clases else None
        k = n["mueve"].split("|")
        if k[0] == "reloj":
            return "reloj-cifra" if k[2] == "cifra" else "reloj-promedio" if k[2] == "promedio" else "reloj-arco"
        if k[0] in ("fuentes", "cartera"):
            return f"{k[0]}-{k[1].replace('-comparada', '')}"
        return k[0]
    final_por_clave = {}
    for n in final["nodos"]:
        k = n["mueve"] or (n["clase"] if familia(n) else None)
        if k:
            final_por_clave.setdefault(k, []).append(n)
    vistas = set()
    for n in temprano["nodos"]:
        f = familia(n)
        k = n["mueve"] or (n["clase"] if f else None)
        if f and k in final_por_clave and all(dibujo(n) != dibujo(m) for m in final_por_clave[k]):
            vistas.add(f)
    return vistas


def test_con_movimiento_cada_grafico_entra_moviendose(visto) -> None:
    """Cada familia por separado: un gráfico que dejó de moverse no queda
    escondido detrás de los que sí se mueven."""
    s = visto["situaciones"]["cartera"]["conMov"]
    indice = _familias_que_se_movieron(s["tempranoIndice"], s["final"])
    assert FAMILIAS_DEL_INDICE <= indice, f"del índice no entraron moviéndose: {FAMILIAS_DEL_INDICE - indice}"
    resto = _familias_que_se_movieron({"nodos": s["primeras"]}, s["final"])
    assert FAMILIAS_QUE_LLEGAN_APARTE <= resto, f"no entraron moviéndose: {FAMILIAS_QUE_LLEGAN_APARTE - resto}"
    sin = visto["situaciones"]["sin"]["conMov"]
    solas = _familias_que_se_movieron({"nodos": sin["primeras"]}, sin["final"])
    assert FAMILIAS_SOLO_DE_LA_MARCA <= solas, f"sin comparar, no entraron moviéndose: {FAMILIAS_SOLO_DE_LA_MARCA - solas}"


def test_al_cambiar_de_comparada_su_serie_parte_del_valor_anterior(visto) -> None:
    c = visto["cambio"]
    assert c["clave"] == "reloj|vis|comparada"
    assert c["antes"] != c["final"], "las dos marcas comparadas deberían tener valores distintos"
    assert c["primero"] == c["antes"], (
        "al cambiar de marca comparada, el arco nuevo debe nacer donde estaba el anterior "
        f"y no redibujarse desde cero: nació en {c['primero']!r}, estaba en {c['antes']!r}")
    medio = [m for m in c["muestras"] if m not in (c["antes"], c["final"])]
    assert medio, "entre el valor anterior y el nuevo no se vio ningún paso intermedio: saltó"


def test_al_sumar_la_cartera_la_cuna_va_de_un_promedio_al_otro(visto) -> None:
    c = visto["cuna"]
    assert c["clave"] == "reloj|vis|promedio" and c["antes"] != c["final"], c
    assert c["primero"] == c["antes"], f"la cuña saltó: nació en {c['primero']!r}, estaba en {c['antes']!r}"
    assert [m for m in c["muestras"] if m not in (c["antes"], c["final"])], "la cuña no pasó por ningún punto intermedio"


#: Más separados que esto, dos cuadros no dicen cuándo terminó el movimiento.
CUADROS_MAS_SEPARADOS = 1000


def _termino_en(cuadros: list[int], minimo: int, maximo: int, que: str) -> None:
    """`cuadros` = [último cuadro en que iba en camino, cuadro en que quedó quieto], en ms
    de tiempo de cuadro desde el primero. La duración de la página cae entre los dos: tiene
    que poder caer en [minimo, maximo]. Medido en cuadros, un cuadro lento no la alarga."""
    en_camino, quieto = cuadros
    assert quieto, f"{que}: nunca se vio moverse"
    assert quieto - en_camino <= CUADROS_MAS_SEPARADOS, (
        f"{que}: entre {en_camino} y {quieto} ms no se pintó ningún cuadro: no alcanzó a mirar cuándo terminó")
    assert en_camino < maximo and quieto >= minimo, (
        f"{que}: terminó entre los {en_camino} y los {quieto} ms de cuadro, fuera de [{minimo}, {maximo}]")


def test_la_comparada_entra_en_dos_segundos_y_la_marca_en_la_duracion_comun(visto) -> None:
    """La serie de la comparada se mueve en 2 s; el resto, en 600 ms. Se mide en
    tiempo de cuadro (el que usa la página) cuándo quedó quieto cada arco del primer reloj."""
    d = visto["duraciones"]
    assert d and d["listo"], d
    _termino_en(d["comparada"], 1700, 2400, "la comparada")
    assert d["propia"][1], "la marca de la ficha nunca se vio moverse"
    assert d["propia"][0] < 900, f"la marca de la ficha seguía en camino a los {d['propia'][0]} ms de cuadro"


def test_el_filtro_de_fuentes_mueve_las_barras_en_dos_segundos(visto) -> None:
    _termino_en(visto["filtroFuentes"]["cuadros"], 1700, 2400, "las barras por plataforma")


def test_un_cambio_a_mitad_de_otro_sigue_desde_donde_iba(visto) -> None:
    c = visto["interrumpido"]
    assert c["viejoAlSalir"] is not None and c["primero"] == c["viejoAlSalir"], (
        "el arco nuevo debe partir de lo que mostraba el anterior en ese instante "
        f"(iba en {c['viejoAlSalir']!r}), no de su destino: partió en {c['primero']!r}")


@pytest.mark.parametrize("caso", ("carteraFuentes",))
def test_lo_que_ya_estaba_no_se_vuelve_a_descubrir(visto, caso: str) -> None:
    c = visto[caso]
    assert c["antes"] == "" and c["primero"] is not None, f"{caso}: no se vio la barra antes y después: {c}"
    assert c["primero"] == "", (
        f"{caso}: una barra que ya estaba en pantalla volvió a aparecer desde cero (recorte {c['primero']!r})")


# ── 4 · Cambios seguidos ─────────────────────────────────────────────────


def test_cinco_cambios_seguidos_terminan_en_el_estado_correcto(visto) -> None:
    s = visto["seguidos"]
    ref = visto["situaciones"]["vs"]["sinMov"]
    assert s["hash"] == ref["hash"]
    assert s["quieto"] and s["enCurso"] == {"series": 0, "cuadro": 0, "animaciones": 0, "bandera": None}, s["enCurso"]
    dif = _diferencia(s["final"], ref["final"])
    assert dif is None, f"tras cinco cambios seguidos la ficha no quedó como la comparación pedida: {dif}"


# ── 5 · Teléfono ─────────────────────────────────────────────────────────


def test_a_390_px_no_hay_scroll_horizontal_mientras_se_mueve(visto) -> None:
    xs = visto["angosta"]
    assert any(x["moviendo"] for x in xs), "no se alcanzó a mirar mientras se movía"
    malos = [x for x in xs if x["pagina"] > x["ventana"]]
    assert not malos, f"scroll horizontal durante el movimiento: {malos[:3]}"


# ── 6 · El tema ──────────────────────────────────────────────────────────


def test_al_cambiar_de_tema_los_colores_se_cruzan(visto) -> None:
    t = visto["temaConMov"]
    assert t["durante"]["clase"] and "background-color" in t["durante"]["transicion"]
    assert t["vio"] and not t["despues"], "el cruce de colores tiene que terminar"


def test_sin_movimiento_el_tema_cambia_de_una_vez(visto) -> None:
    t = visto["temaSinMov"]
    assert not t["durante"]["clase"] and not t["vio"]


# ── 7 · Las fuentes de la marca no se vuelven a pedir ni a pintar ─────────


@pytest.mark.parametrize("caso", ("fuentesAlCambiarLaComparada", "fuentesAlSumarLaCartera"))
def test_las_fuentes_de_la_marca_siguen_en_pantalla_al_cambiar_la_comparacion(visto, caso: str) -> None:
    c = visto[caso]
    assert c is not None, f"{caso}: no había barra de la marca que seguir"
    assert c["mismoNodo"], f"{caso}: la barra de la marca se volvió a pintar (otro nodo): la sección se rehízo"
    assert not c["cargando"], f"{caso}: la sección mostró «Cargando…»: se borró mientras llegaba lo nuevo"
    assert set(c["recortes"]) == {""}, f"{caso}: la barra de la marca se volvió a descubrir desde cero: {sorted(set(c['recortes']))}"
    propias = [u for u in c["pedidas"] if u.split("?")[0] == f"/api/marca/{F.BID}/fuentes"]
    assert not propias, f"{caso}: se volvieron a pedir las fuentes de la marca: {propias}"


def test_al_cambiar_la_comparada_la_seccion_de_fuentes_no_se_encoge_mientras_llega(visto) -> None:
    """El alto puede pasar del de una comparada al de otra (cada una cita en
    distintas plataformas), pero nunca bajar de los dos: sin hueco intermedio."""
    h = visto["fuentesAlCambiarLaComparada"]["alturas"]
    assert min(h) >= min(h[0], h[-1]), f"la sección se encogió mientras llegaba la comparada: {h}"
    cambios = [b for a, b in zip(h, h[1:]) if a != b]
    assert len(cambios) <= 1, f"el alto cambió más de una vez: {h}"


# ── 8 · El chip de una marca: el logo o el nombre, una vez ───────────────


def test_cada_chip_muestra_la_marca_una_sola_vez(visto) -> None:
    chips = visto["situaciones"]["cartera"]["conMov"]["chips"]
    assert len(chips) >= 4, chips
    for c in chips:
        veces = c["imagenes"] + c["monogramas"] + (1 if c["texto"] else 0)
        assert veces == 1, f"el chip muestra la marca {veces} veces (logo, monograma y nombre): {c}"


# ── 9 · Mientras se compara, solo lo que compara ─────────────────────────

# Lo que se oculta con `?vs=` o con cartera (los títulos que dejan de verse).
# Con los datos de `datos_ficha`; la lista es la que revisa el equipo.
OCULTO_AL_COMPARAR = [
    "Menciones juzgadas", "Menciones juzgadas",  # Confiabilidad y Recomendación
    "Ver las cifras por plataforma",
    "Sitios más citados",
    "Ver los 25 más citados",
    "Sitios y cuentas oficiales registrados", "Marcas del grupo",
    "Lo que dicen las IA",
    "Cómo describen a la marca", "Qué es", "De quién es", "Qué ofrece", "En qué coinciden",
    # ¿Conviene?: solo el panel de la primera mirada está a la vista.
    "¿Conviene?", "En qué coinciden", "A favor", "En contra", "Antes de decidir",
    # Los puntos de atributos no llevan títulos por columna; la de defectos está vacía en el dato y lo dice.
    "Atributos y defectos", "Defectos",
    "Ficha según las IA", "Canales de contacto que da cada IA",
    # Una tarjeta de canales por cada una de las cinco IA.
    *["Sitio", "Teléfonos", "Correos", "Otros"] * 5,
    "Lo que respondió la IA",
]
CARTERA_TITULOS = ["Frente a su competencia directa", "Visibilidad", "Confiabilidad", "Recomendación espontánea", "Fuentes citadas"]


def _sin(lista: list[str], quitar: list[str]) -> list[str]:
    fuera = list(quitar)
    out = []
    for x in lista:
        if x in fuera:
            fuera.remove(x)
        else:
            out.append(x)
    assert not fuera, f"no estaba a la vista sin comparar: {fuera}"
    return out


@pytest.mark.parametrize("modo", ("sinMov", "conMov"))
def test_inventario_de_lo_visible_con_y_sin_comparacion(visto, modo: str) -> None:
    S = visto["situaciones"]
    sin = S["sin"][modo]["inventario"]
    esperado = _sin(sin, OCULTO_AL_COMPARAR)
    assert S["vs"][modo]["inventario"] == esperado, (
        f"con ?vs= se ve otra cosa de lo previsto:\n  se ve: {S['vs'][modo]['inventario']}\n  previsto: {esperado}")
    cartera = S["cartera"][modo]["inventario"]
    # Con cartera se ven solo la cabecera y los cuatro paneles de la cartera.
    assert cartera == esperado[:1] + CARTERA_TITULOS, f"con cartera se ve otra cosa de lo previsto: {cartera}"
    assert S["quitar"][modo]["inventario"] == sin, "al quitar la comparación no volvió todo lo que se ve sin comparar"


def test_sitios_mas_citados_se_oculta_al_comparar_y_vuelve_al_quitar(visto) -> None:
    S = visto["situaciones"]
    assert "Sitios más citados" in S["sin"]["conMov"]["inventario"]
    assert "Sitios más citados" not in S["vs"]["conMov"]["inventario"]
    assert "Sitios más citados" not in S["cartera"]["conMov"]["inventario"]
    assert "Sitios más citados" in S["quitar"]["conMov"]["inventario"]


def test_al_quitar_la_comparacion_no_se_vuelve_a_pedir_nada_de_la_marca(visto) -> None:
    for modo in ("sinMov", "conMov"):
        p = visto["situaciones"]["quitar"][modo]["pedidasAlQuitar"]
        assert p is not None
        mias = [u for u in p if u.startswith(f"/api/marca/{F.BID}/") or u.split("?")[0] == f"/api/marca/{F.BID}"]
        assert not mias, f"{modo}: al quitar la comparación se volvió a pedir: {mias}"
