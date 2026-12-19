"""La página de rubros, el desglose y la ficha rediseñada, MIRADOS en Chrome.

Lo que se compara es la IDENTIDAD de lo dibujado contra el dato del que sale
(la respuesta real de `/api/categorias/orden`, C27, sobre el store de prueba
de la ficha), no cuántas cosas hay: un ranking con once filas pasa igual con
las once en cualquier orden.

Sin `node` o sin Chrome no se puede mirar, y un `skip` silencioso se lee igual
que un verde: el salto dice por qué, y `PANEL_RUBROS=exigir` lo vuelve fallo.
`PANEL_RUBROS_CAPTURAS=<dir>` guarda las capturas de cada pantalla.
"""
from __future__ import annotations

import json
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
ARNES = Path(__file__).parent / "rubros_arnes_panel.mjs"
EXIGIR = os.environ.get("PANEL_RUBROS") == "exigir"
CAPTURAS = os.environ.get("PANEL_RUBROS_CAPTURAS")
MENOS = "−"


def _falta(que: str):
    msg = f"No se pudo MIRAR la página de rubros: falta {que}. PANEL_RUBROS=exigir lo convierte en fallo."
    if EXIGIR:
        pytest.fail(msg)
    pytest.skip(msg)


@contextmanager
def _servidor():
    cfg = uvicorn.Config(F.servidor_de_ficha(True), host="127.0.0.1", port=0, log_level="error")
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
        orden = httpx.get(f"{url.removesuffix('panel')}api/categorias/orden", headers={"Authorization": "Bearer x"}).json()
        args = ["node", str(ARNES), url, _chrome()]
        if CAPTURAS:
            args += ["--capturas", CAPTURAS]
        proc = correr(args, cwd=RAIZ, capture_output=True, text=True, timeout=400)
    if proc.returncode != 0:
        raise AssertionError(f"el arnés no pudo mirar los rubros:\n{proc.stderr[-3000:]}")
    return {**json.loads(proc.stdout), "orden": orden}


def _cifra(v: float | None, con_signo: bool) -> str:
    if v is None:
        return "—"
    s = f"{abs(v):.1f}".replace(".", ",")
    if not con_signo or s == "0,0":
        return s
    return ("+" if v > 0 else MENOS) + s


def _banca(visto) -> dict:
    return next(c for c in visto["orden"]["categorias"] if c["category_id"] == F.CID)


# La respuesta trae `nombres_de_dimension` (C27): la columna usa el nombre
# completo de la dimensión, el mismo de la ficha.
COLUMNAS = [("Visibilidad", "visibilidad", False),
            ("Confiabilidad", "confiabilidad", True),
            ("Recomendación espontánea", "recomendacion", True)]


# ── La lista ──────────────────────────────────────────────────────────────


def test_la_lista_trae_todos_los_rubros_de_la_A_a_la_Z(visto) -> None:
    esperados = sorted((c["nombre"] for c in visto["orden"]["categorias"]), key=str.lower)
    assert visto["lista"]["nombres"] == esperados


def test_la_lista_no_muestra_cifras_de_las_marcas(visto) -> None:
    """Un rubro al lado de otro: ningún puntaje (el de la portada es una cuenta de marcas)."""
    texto = visto["lista"]["texto"]
    for c in visto["orden"]["categorias"]:
        for m in c["marcas"]:
            for dim in ("visibilidad", "confiabilidad", "recomendacion"):
                if m[dim] not in (None, 0):
                    assert _cifra(m[dim], dim != "visibilidad") not in texto


@pytest.mark.parametrize("clave", ["pronto", "prontoSinBuscar", "pronto360"])
def test_al_final_de_la_lista_hay_dos_filas_vacias_y_el_rotulo_proximamente_mas(visto, clave) -> None:
    p = visto[clave]
    assert p["filas"] == 2, p
    assert p["rotulo"] == "Próximamente más", p
    assert p["visible"] and p["despuesDeLaLista"] and p["rotuloSobreLasFilas"], p
    assert p["sinNombre"] == ["", ""], "las filas vacías no llevan ni un nombre"


@pytest.mark.parametrize("clave", ["pronto", "pronto360"])
def test_las_filas_vacias_no_se_leen_ni_se_enfocan_ni_se_pulsan(visto, clave) -> None:
    p = visto[clave]
    assert p["escondidas"] == "true", p
    assert p["enfocables"] == 0, p
    assert p["eventos"] == ["none", "none"], p
    assert p["rotuloTag"] == "P", "el rótulo no es un botón"
    assert not p["desborda"], p


def test_buscar_esconde_las_filas_vacias_y_al_limpiar_vuelven(visto) -> None:
    assert visto["prontoBuscando"]["visible"] is False
    assert visto["prontoSinBuscar"]["visible"] is True


def test_el_buscador_encuentra_el_rubro_por_una_de_sus_marcas(visto) -> None:
    assert visto["buscarMarca"]["nombres"] == ["Banca"]
    assert f"1 de {len(visto['orden']['categorias'])} rubros coinciden" in visto["buscarMarca"]["conteo"]


def test_outfit_se_carga_del_propio_panel_y_se_usa(visto) -> None:
    f = visto["fuentes"]
    assert "Outfit" in f["cargadas"], f
    assert f["recursos"] and all(r.split("/")[2].startswith("127.0.0.1") for r in f["recursos"]), f["recursos"]
    assert any(r.endswith("/static/outfit.woff2") for r in f["recursos"]), f["recursos"]
    assert f["familiaRubro"].startswith('"Outfit"') or f["familiaRubro"].startswith("Outfit"), f["familiaRubro"]


def test_el_universo_lo_cuenta_el_servidor(visto) -> None:
    """Con `universo` en la respuesta, el título lo dice con esas cifras."""
    assert visto["conUniverso"]["titulo"] == "Medimos 437 marcas en 55 rubros. Los primeros datos ya están aquí."


def test_la_respuesta_real_trae_universo_y_el_titulo_dice_esa_cifra(visto) -> None:
    """La respuesta real trae `universo` (C27): el título lleva las cifras de
    ESE campo —las que calculó el servidor—, nunca una escrita a mano. Entre
    las piezas hay un espacio además de los `<br>`: en el teléfono el título
    va en cuatro líneas fijas y en pantallas anchas en dos."""
    u = visto["orden"]["universo"]
    m, r = u["marcas"], u["rubros"]
    assert m > 0 and r > 0, u
    esperado = (f"Medimos {m} {'marca' if m == 1 else 'marcas'} en {r} {'rubro' if r == 1 else 'rubros'}. "
                "Los primeros datos ya están aquí.")
    assert visto["lista"]["titulo"] == esperado, visto["lista"]["titulo"]


def test_sin_universo_o_a_medias_no_hay_ninguna_cifra_en_el_titulo(visto) -> None:
    """Con `universo` a medias o sin el campo (los dos casos `sinUniverso` del
    arnés) no se escribe ninguna cifra: ni 437 ni 55 ni otra."""
    assert len(visto["sinUniverso"]) == 2, visto["sinUniverso"]
    for titulo in visto["sinUniverso"]:
        assert titulo == "Los primeros datos ya están aquí.", titulo
        assert not any(c.isdigit() for c in titulo)


def test_el_nombre_de_la_recomendacion_viene_del_servidor(visto) -> None:
    c = visto["conUniverso"]
    assert c["columnas"][2] == "Recomendación espontánea", c["columnas"]
    assert "recomendación espontánea" in c["bajada"], c["bajada"]


def test_la_bajada_de_la_portada_nombra_las_metricas_en_el_orden_de_las_tarjetas(visto) -> None:
    """Visibilidad, confiabilidad y recomendación espontánea, como las tarjetas."""
    assert visto["conUniverso"]["bajada"].endswith(
        "en visibilidad, confiabilidad y recomendación espontánea."), visto["conUniverso"]["bajada"]


def test_primer_clic_marca_y_segundo_entra(visto) -> None:
    assert visto["primerClic"] == {"hash": "#/categorias", "marcada": ["banca"]}
    assert visto["segundoClic"] == "#/categoria/banca"


def test_con_el_teclado_enter_entra_de_una(visto) -> None:
    assert visto["conTeclado"] == f"#/categoria/{F.UCID}"




def test_volver_a_los_rubros_de_la_cabecera_solo_donde_falta(visto) -> None:
    """La lista, el rubro y la ficha traen su propio «volver»."""
    assert visto["lista"]["volverOculto"] and visto["desglose"]["volverOculto"] and visto["ficha"]["volverOculto"]


# ── El desglose ───────────────────────────────────────────────────────────


@pytest.mark.parametrize("i, titulo, clave, signo", [(i, *c) for i, c in enumerate(COLUMNAS)])
def test_cada_ranking_va_de_mayor_a_menor_con_su_cifra(visto, i, titulo, clave, signo) -> None:
    col = visto["desglose"]["columnas"][i]
    assert col["titulo"] == titulo
    marcas = _banca(visto)["marcas"]
    con = sorted([m for m in marcas if m[clave] is not None], key=lambda m: (-m[clave], m["nombre"].lower()))
    assert [f["marca"] for f in col["filas"]][:len(con)] == [m["brand_id"] for m in con]
    assert [f["valor"] for f in col["filas"]][:len(con)] == [_cifra(m[clave], signo) for m in con]
    assert [f["laurel"] for f in col["filas"]] == [k < 3 for k in range(len(col["filas"]))]


def test_las_tarjetas_van_en_el_orden_visibilidad_confiabilidad_recomendacion(visto) -> None:
    """El orden que pidió el equipo, en el desglose de la respuesta real y en el que
    se pinta con el nombre largo de la Recomendación."""
    assert [c["titulo"] for c in visto["desglose"]["columnas"]] == [
        "Visibilidad", "Confiabilidad", "Recomendación espontánea"]
    assert visto["conUniverso"]["columnas"] == ["Visibilidad", "Confiabilidad", "Recomendación espontánea"]


def test_cada_tarjeta_cita_en_cursiva_sus_preguntas_entre_el_titulo_y_la_bajada(visto) -> None:
    """La cita sale de `preguntas` de la respuesta real (C27), una por línea,
    entre comillas y en cursiva; va después del título y antes de la bajada."""
    preguntas = _banca(visto)["preguntas"]
    for col, (_t, clave, _s) in zip(visto["desglose"]["columnas"], COLUMNAS):
        esperadas = [f"“{q['texto']}”" for q in preguntas[clave]]
        assert esperadas, clave
        assert [c["texto"] for c in col["citas"]] == esperadas
        assert all(c["estilo"] == "italic" for c in col["citas"])
        assert col["cabecera"] == ["cg-rk-titulo"] + ["cg-rk-pregunta"] * len(esperadas) + ["cg-rk-ayuda"], col["cabecera"]


def test_el_desglose_se_titula_con_el_rubro(visto) -> None:
    assert visto["desglose"]["titulo"] == "Rubro•Banca"
    assert "Volver a todos los rubros" in visto["desglose"]["texto"]


def test_elegir_una_marca_la_sigue_en_los_tres_y_abre_su_resumen(visto) -> None:
    d = visto["desgloseElegida"]
    assert d["flota"], "el panel flotante no se abrió"
    for col in d["columnas"]:
        assert [f["marca"] for f in col["filas"] if f["elegida"]] == ["bci"]
    marcas = _banca(visto)["marcas"]
    n = len(marcas)
    for _titulo, clave, _s in COLUMNAS:
        orden = sorted(marcas, key=lambda m: (-(m[clave] if m[clave] is not None else -1e9), m["nombre"].lower()))
        puesto = 1 + [m["brand_id"] for m in orden].index("bci")
        assert f"{puesto}º" in d["resumen"]
    assert f"de las {n} mencionadas" in d["resumen"]


def test_ver_mas_entra_a_la_ficha_de_la_marca(visto) -> None:
    assert visto["desdeVerMas"].startswith("#/marca/bci")


# ── La ficha ──────────────────────────────────────────────────────────────


def test_la_cabecera_de_la_ficha_lleva_el_nombre_del_panel_y_la_marca(visto) -> None:
    f = visto["ficha"]
    assert f["prefijo"] == f["nombreDelPanel"] and f["prefijo"]
    assert f["titulo"] == [f"{f['nombreDelPanel']}•{F.FX['nombre']}"]


def test_el_vocabulario_es_rubro_y_tu_seleccion(visto) -> None:
    f = visto["ficha"]
    assert f["ceja"][0] == "Cómo aparece frente a su rubro"
    assert not any(c.startswith("Índice") for c in f["ceja"])
    assert all(t.startswith("Su rubro · ") for t in f["miniTit"]) and f["miniTit"]
    assert "Cartera" not in visto["conDos"]["texto"] and "cartera" not in visto["conDos"]["texto"]
    assert "Tu selección" in visto["conDos"]["texto"].title() or "TU SELECCIÓN" in visto["conDos"]["texto"]


def test_un_solo_boton_para_comparar(visto) -> None:
    assert visto["ficha"]["botones"] == ["Comparar con otras marcas"]
    assert "Cartera" not in visto["ficha"]["texto"]


def test_volver_al_rubro_lleva_al_desglose(visto) -> None:
    assert visto["ficha"]["volverAlRubro"] == ["←Volver al rubro"]
    assert visto["volverAlRubro"] == f"#/categoria/{F.CID}"


def test_el_medidor_lleva_pin_etiqueta_y_la_diferencia_con_su_detalle(visto) -> None:
    f = visto["ficha"]
    assert f["pines"] == 3
    prom = F.FX["visibilidad"]
    assert f["etiquetaProm"][0][0] == "Promedio"
    n = len(_banca(visto)["marcas"])
    assert f["dif"][0].endswith(f"· {n} marcas mencionadas)"), f["dif"][0]
    assert "sobre el promedio" in f["dif"][0] or "bajo el promedio" in f["dif"][0] or "igual al promedio" in f["dif"][0]
    assert prom  # el fixture trae la visibilidad


def test_la_instruccion_de_la_escala_va_sobre_el_medidor(visto) -> None:
    assert visto["ficha"]["instrucciones"][0] == "El color va de blanco (0) a azul (100)."
    assert len(visto["ficha"]["instrucciones"]) == 3


def test_el_brillo_sube_por_el_arco_y_se_apaga_sin_movimiento(visto) -> None:
    assert visto["ficha"]["brillos"] == 3 and visto["ficha"]["brillosVisibles"] == 3
    assert {k: visto["sinMovimiento"][k] for k in ("brillos", "visibles")} == {"brillos": 3, "visibles": 0}


def test_al_entrar_el_promedio_y_la_diferencia_aparecen_despues(visto) -> None:
    """La entrada del medidor: raya, pin, etiqueta del promedio y diferencia
    se animan al aparecer. Sin movimiento, nada (el brillo es CSS y se apaga
    aparte)."""
    for clase in ("prom-pin", "prom-etq", "prom-raya", "dif"):
        assert clase in visto["entrada"], visto["entrada"]
    assert [c for c in visto["sinMovimiento"]["entrada"] if c != "progreso-brillo"] == [], visto["sinMovimiento"]["entrada"]


@pytest.mark.parametrize("zona", ["cab", "puesto", "instr", "medidor", "franja"])
def test_el_indice_alinea_cada_franja_en_las_tres_tarjetas(visto, zona) -> None:
    """A 1280 px las tres tarjetas van lado a lado: cada franja (cabecera,
    puesto, instrucción, medidor, franja del rubro) parte a la misma altura."""
    tops = visto["ficha"]["zonas"][zona]
    assert len(tops) == 3, tops
    assert max(tops) - min(tops) <= 1, (zona, tops)


def test_cada_pieza_cae_en_su_franja(visto) -> None:
    esperado = {"puesto": "puesto", "instruccion": "instr", "medidor": "medidor", "franja": "franja"}
    for p in visto["ficha"]["piezas"]:
        assert {k: p[k] for k in esperado} == esperado, p
        assert p["ayuda"] in (None, "ayuda"), p


def test_el_puesto_va_bajo_la_cabecera_de_cada_tarjeta(visto) -> None:
    f = visto["ficha"]
    assert all(c == "cg-zona cg-zona-cab" for c in f["primeraZona"]), f["primeraZona"]
    assert all(p > c for p, c in zip(f["zonas"]["puesto"], f["zonas"]["cab"])), f["zonas"]
    assert all(p < m for p, m in zip(f["zonas"]["puesto"], f["zonas"]["medidor"])), f["zonas"]


def test_cada_tarjeta_lleva_cabecera_negra_con_el_puesto(visto) -> None:
    """Título, definición y puesto sobre el mismo fondo oscuro, título en blanco."""
    for c in visto["ficha"]["cabeceraNegra"]:
        assert c["fondo"] == c["fondoPuesto"] == "rgb(12, 12, 12)", c
        assert c["titulo"] == "rgb(255, 255, 255)", c


def test_el_puesto_es_un_medallero(visto) -> None:
    m = visto["ficha"]["medallas"]
    assert m, "sin medallero"
    n = len(_banca(visto)["marcas"])
    for x in m:
        assert f"de las {n} mencionadas" in x["texto"]
        assert x["label"].startswith("Puesto ") and f"de las {n} mencionadas en su rubro" in x["label"]
    puesto_vis = F.FX["visibilidad"]["puesto"]
    assert m[0]["texto"].startswith(f"{puesto_vis}º") and m[0]["laurel"] == (puesto_vis <= 3)


def test_los_botones_de_zoom_acercan_y_vuelven(visto) -> None:
    z = visto["zoom"]
    assert z["ejeCerca"] != z["ejeAntes"], "el + no acercó la franja"
    lupa = lambda xs: [b for b in xs if b["label"] in ("Alejar", "Acercar")]
    assert lupa(z["tras"]) == [{"label": "Alejar", "disabled": False}, {"label": "Acercar", "disabled": False}]
    assert z["ejeVuelta"] == z["ejeAntes"]
    assert lupa(z["final"])[0]["disabled"], "con la franja entera, − tiene que quedar apagado"
    # En pantallas anchas la franja parte en ×1 aunque la tarjeta sea angosta (lo decide la pantalla, no la pista).
    assert z["ejeAntes"].endswith("×1") and z["ejeAlejada"].endswith("×1"), z


def test_fuentes_cuadros_arriba_y_carrusel_de_tipos(visto) -> None:
    f = visto["ficha"]
    orden = f["ordenPorTipo"]
    assert orden.index("cajas-propias") < orden.index("apilada") < orden.index("cg-carrusel") < orden.index("leyenda")
    assert f["dinamico"][0] == "Por tipo de fuente" and "Por plataforma" in f["dinamico"]
    # Parte en «todas»: nada resaltado, el total y la pista para filtrar.
    assert f["carrusel"] and f["carruselOn"] == [] and f["carruselElegido"] == []
    assert f["carruselTexto"].startswith("Todas las fuentes") and "Haz clic en un tipo para filtrar" in f["carruselTexto"]
    # La flecha elige el primer tipo de la barra (filtra) y aparece «Ver todas».
    t = visto["carruselTrasFlecha"]
    assert t["elegido"] == f["tiposDeLaBarra"][:1] and "Ver todas" in t["texto"], t
    # «Ver todas» quita el filtro y vuelve al total.
    v = visto["carruselTrasTodas"]
    assert v["elegido"] == [] and v["texto"].startswith("Todas las fuentes"), v


def test_las_corporativas_van_en_tarjetas_con_cifra_y_pastilla(visto) -> None:
    c = visto["ficha"]["cajasPropias"]
    assert [x["titulo"] for x in c] == ["Corporativas propias", "Corporativas de terceros"]
    for x in c:
        assert x["color"] and x["unidad"] in ("cita", "citas") and x["pct"].endswith("%"), x
        assert x["unidad"] == ("cita" if x["cifra"] == "1" else "citas"), x


def test_la_leyenda_de_tipos_lleva_el_porcentaje_aparte(visto) -> None:
    ley = visto["ficha"]["leyPct"]
    assert ley and all(x["p"] and x["c"].endswith(" · " + x["p"]) for x in ley), ley


# ── Comparar ──────────────────────────────────────────────────────────────


def test_el_dialogo_es_uno_y_dice_contra_que_promedio(visto) -> None:
    assert visto["dialogoVacio"]["titulo"] == "Elige una o más marcas"
    # La marca de la ficha va arriba, fuera de las opciones: no se puede quitar.
    assert visto["dialogoVacio"]["base"] == "Banco de Chile"
    assert visto["dialogoVacio"]["propiaFija"] is None
    # Sin comparación previa y sin marcas elegidas no hay nada que aplicar ni borrar.
    assert visto["dialogoVacio"]["aplicarOculto"] is True
    assert visto["dialogoVacio"]["quitar"] == {"texto": "Borrar comparación", "apagado": True}
    assert "1 marca · promedio: todo el rubro" in visto["dialogoUna"]["pie"]
    assert visto["dialogoUna"]["aplicar"] == "Comparar"
    assert "2 marcas · promedio: tu selección" in visto["dialogoDos"]["pie"]


def test_con_dos_o_mas_el_promedio_es_de_tu_seleccion(visto) -> None:
    c = visto["conDos"]
    assert c["botones"] == ["Comparando 2 marcasCambiar"]
    assert c["referencia"] == ["promedio de tu selección"]
    assert "cartera=santander-chile" in c["hash"] and "vs=bci" in c["hash"]


def test_con_cuatro_se_ven_tres_logos_y_mas_uno(visto) -> None:
    c = visto["conCuatro"]
    assert c["botones"] == ["Comparando 4 marcasCambiar"]
    assert c["fotos"] == 3 and c["mas"] == ["+1"]


def test_con_una_se_compara_contra_esa_marca(visto) -> None:
    c = visto["conUna"]
    assert c["botones"] == ["Comparando 1 marcaCambiar"]
    assert c["referencia"] == ["promedio del rubro"]


def test_quitar_comparacion(visto) -> None:
    assert visto["dialogoQuitar"]["aplicar"] == "Aplicar" and visto["dialogoQuitar"]["aplicarOculto"] is False
    assert visto["trasQuitar"]["botones"] == ["Comparar con otras marcas"]
    assert "vs=" not in visto["trasQuitar"]["hash"]


def test_borrar_comparacion_desmarca_todo_y_espera_a_aplicar(visto) -> None:
    assert visto["dialogoConDos"]["quitar"] == {"texto": "Borrar comparación", "apagado": False}
    b = visto["dialogoBorrado"]
    assert b["marcadas"] == 0 and b["quitar"]["apagado"] is True
    assert b["aplicar"] == "Aplicar" and b["aplicarOculto"] is False


def test_el_interruptor_deja_de_comparar_sin_abrir_el_dialogo(visto) -> None:
    t = visto["trasInterruptor"]
    assert t["dialogoAbierto"] is False
    assert t["botones"] == ["Comparar con otras marcas"] and "vs=" not in t["hash"]


# ── Robustez, tema y teléfono ─────────────────────────────────────────────


def test_un_bloque_que_falla_lo_dice_y_no_se_lleva_la_ficha(visto) -> None:
    f = visto["conFalla"]
    assert f["avisos"] == ["No se pudo mostrar el índice. Recarga la página para intentarlo de nuevo."]
    assert f["carrusel"], "las fuentes se fueron con el índice"
    assert "prueba" not in " ".join(f["avisos"]), "el aviso muestra el detalle técnico"


def test_sin_scroll_horizontal_a_360(visto) -> None:
    for clave, v in visto["anchos"].items():
        if "-360-" in clave:
            assert v["scroll"] <= 360, (clave, v)


def test_el_oscuro_cambia_el_papel(visto) -> None:
    a = visto["anchos"]
    assert a["rubros-360-light"]["fila"] != a["rubros-360-dark"]["fila"]
    assert a["desglose-360-light"]["fondo"] != a["desglose-360-dark"]["fondo"]


def test_ningun_error_de_ejecucion(visto) -> None:
    """La falla provocada a propósito no sube como error: se atrapa y se avisa."""
    assert visto["errores"] == []


def test_en_el_telefono_por_plataforma_se_acerca_con_botones(visto) -> None:
    z = visto["barrasZoom"]
    assert z["inicio"]["zoomVisible"] and z["inicio"]["nivel"] == "×1" and z["inicio"]["menosApagado"], z
    assert z["inicio"]["ancho"] <= z["inicio"]["vis"] + 1, "en ×1 el eje entero cabe"
    assert z["acercada"]["nivel"] == "×1,7" and z["acercada"]["ancho"] > z["inicio"]["vis"] * 1.5, z
    assert z["vuelta"]["nivel"] == "×1" and z["vuelta"]["menosApagado"], z


def test_en_el_telefono_la_franja_parte_acercada_y_se_recorre(visto) -> None:
    f = visto["franjaTelefono"]
    assert f["nivel"] == "×2,4" and f["ancho"] > f["vis"] * 2, f
    assert f["riel"] and f["pasos"] == 3, f


def test_en_el_telefono_el_carrusel_parte_en_todas_y_la_flecha_elige_el_tipo(visto) -> None:
    c = visto["carruselTelefono"]
    i, t = c["inicio"], c["trasFlecha"]
    import re
    assert re.fullmatch(r"Todas las fuentes · [\d.]+ citas · 100(,0)? %", i["texto"]), i
    assert i["enFila"] and i["nota"] == "Toca para filtrar" and not i["filtrando"], i
    # «→» desde «todas» elige el primer tipo y filtra, como un toque en la barra.
    assert t["filtrando"] and t["elegido"] == [i["primero"]], t
    assert t["nota"] == "Toca otra vez para ver todas", t


# ── Teléfono: el índice de la ficha en filas que se deslizan ──────────────


def test_en_el_telefono_cada_tarjeta_del_indice_es_una_fila_que_se_desliza(visto) -> None:
    """A 360 px cada tarjeta lleva su cabecera negra y, debajo, un carril con una
    columna por bloque (puesto, medidor, frase, franja, detalle, ayuda) que se
    recorre de lado, con el aviso «desliza»."""
    filas = visto["carrilTelefono"]
    assert len(filas) == 3, filas
    for f in filas:
        # Tras el carril solo puede venir el aviso «desliza».
        assert f["hijos"][:2] == ["cg-zona cg-zona-cab", "cg-carril"] and set(f["hijos"][2:]) <= {"cg-desliza cg-listo", "cg-desliza"}, f["hijos"]
        assert f["paneles"] and all(p.startswith("cg-panel cg-panel-") for p in f["paneles"]), f["paneles"]
        assert f["desplaza"] == "auto" and f["sobra"] > 100, f
        assert f["desliza"] is True, f


def test_en_el_telefono_el_puesto_sube_a_la_cabecera(visto) -> None:
    assert all(f["puestoArriba"] for f in visto["carrilTelefono"]), visto["carrilTelefono"]


def test_en_el_telefono_como_se_lee_va_abierto_en_columnas_con_sigue(visto) -> None:
    con = [f for f in visto["carrilTelefono"] if f["ayudaAbierta"] is not None]
    assert len(con) == 3, visto["carrilTelefono"]
    for f in con:
        assert f["ayudaAbierta"] is True and int(f["columnas"] or 0) >= 2 and f["sigue"] >= 1, f
    # El título no la cierra en el teléfono.
    assert visto["ayudaTelefonoTrasClic"] is True


def test_en_el_telefono_el_radar_va_con_su_leyenda_en_un_bloque(visto) -> None:
    assert any(f["radar"] for f in visto["carrilTelefono"]), visto["carrilTelefono"]


def test_las_fuentes_ya_no_detallan_lo_contado_como_corporativa_propia(visto) -> None:
    """La subsección sitio por sitio se quitó: ni su título ni su suma quedan en la ficha,
    y la sección de fuentes sigue cerrando con los sitios y cuentas oficiales registrados."""
    texto = visto["ficha"]["texto"]
    assert "Lo que se contó como corporativa propia" not in texto
    assert "las mismas de la barra" not in texto
    assert "Sitios y cuentas oficiales registrados" in texto
    assert visto["ficha"]["ultimaDeFuentes"] == "Sitios y cuentas oficiales registrados", visto["ficha"]["ultimaDeFuentes"]
