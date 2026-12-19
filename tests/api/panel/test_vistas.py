"""Las ocho restricciones del dato, ancladas en la forma del payload.

Cada test de acá corresponde a una regla que, si se rompe, produce una
pantalla que miente. No son tests de formato: son tests de lectura.
"""
from __future__ import annotations

import pytest

from segunlaia.api import rotulo_del_indice
from segunlaia.api.panel import vistas
from segunlaia.scoring import dimensiones as mapa_del_indice
from tests.api.panel.datos_panel import (
    APERTURA_DE_DOS_REACTIVOS,
    DATOS,
    RESPUESTAS_POR_MARCA,
    RESPUESTAS_POR_SUPERFICIE,
    SUPERFICIE_DE_DOS_REACTIVOS,
    SUPERFICIE_REPARTIDA,
)


def _fila(bid: str) -> dict:
    return next(f for f in DATOS["puntajes"] if f["brand_id"] == bid)


# ── 1 de N dimensiones ────────────────────────────────────────────────────
#
# El mapa del índice tiene SIETE dimensiones y el dato que el panel sirve
# **declara siete**. Durante la transición declaraba cinco —`visibilidad_marca`
# se calculó con el modelo viejo— y el rótulo decía el total que traía el dato
# sin nombrar ninguna: no por una limitación, sino porque enumerar siete
# nombres sobre un índice de cinco miente seguro.
#
# Los tests de abajo cubren las dos ramas: la de hoy, que vuelve a enumerar,
# y la de un dato que declara otro total, que se sigue callando.

TOTAL_DEL_MAPA = rotulo_del_indice.TOTAL_DEL_MAPA


def test_el_rotulo_sale_del_dato_y_no_de_un_string_fijo() -> None:
    """Es la diferencia entre un rótulo y un ancla.

    C11 pone `dimension` y `dimensiones_del_indice` en CADA fila justamente
    para que una consulta suelta sea auto-descriptiva. El rótulo los usa: si
    el dato dijera seis dimensiones, el rótulo dice seis.
    """
    r = vistas.rotulo([dict(_fila("achs"), dimensiones_del_indice=6)])
    # De las cinco que faltan, dos (Confiabilidad y Recomendación) tienen pin.
    assert r["total"] == 6 and r["faltan"] == 3
    assert "seis" in r["texto"]


def test_hoy_el_rotulo_dice_SIETE_y_vuelve_a_enumerar_las_otras_seis() -> None:
    """**El rótulo que un cliente lee ahora, y la prueba de que la guarda
    funcionaba.**

    Decía «1 de las cinco dimensiones … Las otras cuatro no están medidas»,
    sin nombrar ninguna. No era una limitación del rótulo: era
    `otras_dimensiones()` callándose porque el dato declaraba un índice de
    cinco y el mapa tiene siete, y enumerar siete nombres sobre un índice de
    cinco miente seguro.

    La tabla del índice declara 7, que es lo que el mapa dice, así que la
    guarda se apagó **sola** — sin tocar `rotulo_del_indice.py` ni este
    módulo. **Que vuelva a enumerar es la prueba de que la guarda funcionaba,
    no una regresión.**
    """
    r = vistas.rotulo(DATOS["puntajes"])
    # Confiabilidad tiene pin publicado: no figura entre las no medidas.
    sin_pin = [d.nombre for d in mapa_del_indice.DIMENSIONES[3:]]
    assert r["coherente"] and r["total"] == 7 and r["faltan"] == 4
    assert "1 de las siete dimensiones" in r["texto"]
    assert len(r["otras"]) == 4, (
        "El rótulo declara siete dimensiones y no enumera las cuatro sin "
        "medir: o el dato volvió a decir cinco, o la guarda se quedó trabada.")
    # La cabeza nombra la medida —sale de `dimension`, de la fila— y la cola
    # nombra las otras seis, en el orden del mapa y sin repetir la medida.
    assert r["otras"] == sin_pin
    assert mapa_del_indice.DIMENSIONES[0].nombre not in r["otras"]
    assert mapa_del_indice.por_clave("confiabilidad").nombre not in r["otras"]
    for d in mapa_del_indice.DIMENSIONES[3:]:
        assert d.nombre in r["texto"], (
            f"El rótulo no nombró {d.nombre!r} aunque el dato declara las "
            "mismas siete dimensiones que el mapa.")


def test_el_rotulo_nombra_las_otras_en_el_orden_del_indice() -> None:
    """**El orden no es decorativo: afirma cuál es cada dimensión.**

    La lista estaba escrita a mano y empezaba por la dimensión de
    recomendación, así que leída en orden decía que la 2 era esa. Ahora el
    orden sale del único mapa, que se cruza contra la batería de reactivos
    en `tests/scoring/test_dimensiones.py`.

    Se prueba con un total que el mapa SÍ cubre: es la rama que se enciende
    sola el día que C11 escriba 7.
    """
    r = vistas.rotulo([dict(_fila("achs"),
                            dimensiones_del_indice=TOTAL_DEL_MAPA)])
    assert r["otras"] == [d.nombre for d in mapa_del_indice.DIMENSIONES[3:]]
    # Y el rótulo las dice en ese orden, no solo las trae en el payload.
    posiciones = [r["texto"].index(o) for o in r["otras"]]
    assert posiciones == sorted(posiciones), r["texto"]


def test_el_rotulo_no_se_nombra_a_si_mismo_entre_las_que_faltan() -> None:
    """La lista fija no miraba qué dimensión se estaba mostrando.

    Con otra `dimension` el rótulo seguía listando las mismas cuatro: se
    listaba a sí misma y se comía a la que faltaba de verdad. Es el error
    más visible que ese rótulo puede cometer, y ninguna lista escrita a mano
    lo podía evitar.
    """
    medida = mapa_del_indice.DIMENSIONES[3]
    fila = dict(_fila("achs"), dimension=medida.clave,
                dimensiones_del_indice=TOTAL_DEL_MAPA)
    r = vistas.rotulo([fila])
    assert medida.nombre not in r["otras"]
    # Con pin (Visibilidad, Confiabilidad, Recomendación): no figuran entre
    # las no medidas.
    assert r["otras"] == [d.nombre for d in mapa_del_indice.DIMENSIONES
                          if d is not medida
                          and d.clave not in ("visibilidad", "confiabilidad",
                                              "recomendacion_espontanea")]


def test_el_rotulo_no_nombra_dimensiones_si_la_cantidad_no_calza() -> None:
    """Una lista vieja de nombres sobre un total nuevo mentiría con
    seguridad. Mejor decir el número y no nombrarlas."""
    r = vistas.rotulo([dict(_fila("achs"), dimensiones_del_indice=9)])
    assert r["otras"] == []
    assert mapa_del_indice.DIMENSIONES[3].nombre not in r["texto"]
    assert "Las otras seis no están medidas." in r["texto"]


def test_el_rotulo_no_nombra_dimensiones_si_el_mapa_no_conoce_la_medida() -> None:
    """**El caso que la guarda vieja no cubría.**

    La guarda comparaba cantidades: cuatro nombres contra cuatro que
    faltan, y enumeraba. Si el panel empezara a mostrar una dimensión que
    el mapa no nombra, las cantidades siguen calzando y la lista se
    imprimía igual —incluyendo, con seguridad, a la que se está mirando—.
    Ahora el mapa tiene que poder decir CUÁL excluir, o no se enumera.
    """
    fila = dict(_fila("achs"), dimension="una_dimension_sin_nombre",
                dimensiones_del_indice=TOTAL_DEL_MAPA)
    r = vistas.rotulo([fila])
    assert r["otras"] == []
    assert r["faltan"] == TOTAL_DEL_MAPA - 1
    assert "Las otras seis no están medidas." in r["texto"]
    for d in mapa_del_indice.DIMENSIONES:
        assert d.nombre not in r["texto"], (
            f"El rótulo nombró {d.nombre!r} sin saber qué dimensión está "
            "mostrando.")


def test_si_las_filas_no_coinciden_el_rotulo_lo_declara() -> None:
    """Un panel que muestra «1 de 5» sobre datos que dicen otra cosa es peor
    que uno que dice que no sabe."""
    r = vistas.rotulo(
        [_fila("achs"), dict(_fila("mutual"), dimensiones_del_indice=4)]
    )
    assert r["coherente"] is False
    assert "no coinciden" in r["texto"]


# ── El cero medido ────────────────────────────────────────────────────────


def test_un_cero_se_declara_medido_y_no_hueco() -> None:
    """Significa que ninguna de las respuestas de su categoría la nombró. Es
    una observación. Si no se distingue de un hueco, los dos terminan en la
    misma celda vacía.

    El denominador se compara contra la constante del corpus y no contra un
    número escrito acá: ya pasó de 36 a 18 cuando el corpus pasó a un
    reactivo, y un literal habría quedado fijando la cifra vieja.
    """
    m = vistas.medida(_fila("cero"))
    assert m["valor"] == 0
    assert m["cero_medido"] is True
    assert m["sin_dato"] is False
    assert m["respuestas"] == RESPUESTAS_POR_MARCA, (
        "El denominador va al lado del cero o no dice nada")


def test_un_hueco_de_verdad_no_se_declara_medido() -> None:
    """La contraparte: si no hubiera dato, `cero_medido` no puede encenderse."""
    m = vistas.medida(dict(_fila("cero"), puntaje=None, respuestas=None))
    assert m["cero_medido"] is False
    assert m["sin_dato"] is True


def test_la_prominencia_nula_no_es_un_cero() -> None:
    """«Qué tan arriba sale cuando sale» no tiene respuesta si no salió."""
    s = vistas.superficie(
        {"plataforma": "claude", "presencia": 0.0, "prominencia": None,
         "respuestas": 3, "peso": 0.05, "peso_es_juicio": False, "puntaje": 0.0}
    )
    assert s["prominencia_no_aplica"] is True
    assert s["prominencia"] is None


# ── El puesto no sirve para seguir un cambio ──────────────────────────────


def test_la_posicion_viaja_siempre_con_el_tamano_de_su_categoria() -> None:
    """«1º» solo no dice nada; «1º de 11» sí."""
    p = vistas.posicion(_fila("achs"))
    assert p["puesto"] == 1 and p["de"] == 3


def test_la_posicion_no_tiene_donde_poner_un_delta() -> None:
    """Entre dos configuraciones, 105 de 427 marcas cambian de puesto
    moviéndose MENOS que el umbral de su categoría: cruzan la frontera de un
    grupo de empate, no se mueven. Por eso el payload no tiene el campo: no
    se puede dibujar una flecha que no existe.
    """
    p = vistas.posicion(_fila("achs"))
    prohibidos = {
        "delta", "cambio", "anterior", "previo", "variacion", "tendencia",
        "evolucion", "subio", "bajo", "flecha",
    }
    assert not (prohibidos & set(p)), f"El payload de posición trae {prohibidos & set(p)}"


def test_el_empate_viaja_resuelto_y_simetrico() -> None:
    p = vistas.posicion(_fila("uno"))
    assert p["hay_empate"] is True and p["empatada_con"] == ["dos"]
    assert "umbral" not in p, "Sin margen: el empate es de puntajes idénticos"


def test_las_bandas_agrupan_a_las_marcas_con_el_mismo_puesto() -> None:
    """Se dibuja como banda y no como lista numerada: las marcas con el mismo
    puesto (puntajes idénticos) van juntas."""
    filas = [f for f in DATOS["puntajes"] if f["category_id"] == "chica"]
    bandas = vistas.bandas_de_empate(filas)
    primera = bandas[0]
    assert primera["hay_empate"] is True
    assert [m["brand_id"] for m in primera["marcas"]] == ["uno", "dos"]
    assert bandas[1]["hay_empate"] is False
    assert "umbral" not in primera and "indistinguibles" not in primera


# ── La presencia es un conteo sobre 6, no un continuo ─────────────────────


def test_la_presencia_viaja_como_CONTEO_y_no_como_porcentaje() -> None:
    """Toma pocos valores, porque cada superficie aporta pocas respuestas —
    hoy 3: 1 reactivo × 3 repeticiones. Un porcentaje suelto sugiere una
    precisión que no existe.

    El denominador sale del DATO y no de una constante de este test: el
    número cambió de 6 a 3 con el corpus, y un literal acá habría fijado el
    viejo.
    """
    gemini = DATOS["superficies"]["mutual"][2]
    s = vistas.superficie(gemini)
    assert s["respuestas"] == gemini["respuestas"] == RESPUESTAS_POR_SUPERFICIE
    assert s["apariciones"] == round(gemini["presencia"] * s["respuestas"] / 100)


@pytest.mark.parametrize(
    "presencia,esperado",
    [(0.0, 0), (33.3, 1), (66.7, 2), (100.0, 3)],
)
def test_los_valores_posibles_dan_un_conteo_entero(
    presencia: float, esperado: int
) -> None:
    """Con 3 respuestas por superficie, `presencia` solo puede tomar CUATRO
    valores. Eran siete sobre 6 respuestas."""
    s = vistas.superficie(
        {"plataforma": "x", "presencia": presencia,
         "respuestas": RESPUESTAS_POR_SUPERFICIE,
         "prominencia": 1.0, "peso": 0.1, "peso_es_juicio": False, "puntaje": 1.0}
    )
    assert s["apariciones"] == esperado


def test_con_UN_solo_reactivo_nada_se_declara_concentrado() -> None:
    """**Lo que el corpus nuevo apaga, y que no es una regresión.**

    «Concentrada en un reactivo» dice que todas las apariciones cayeron en
    una de las preguntas y ninguna en las otras. Con un solo reactivo no hay
    otra pregunta en la que no aparecer, así que la afirmación no tiene
    contenido — y `superficie()` lo resuelve sola, sin que nadie le declare
    cuántos reactivos hay.
    """
    for i in range(len(DATOS["superficies"]["mutual"])):
        s = vistas.superficie(
            DATOS["superficies"]["mutual"][i], DATOS["apertura"]["mutual"]
        )
        assert s["concentrada_en_un_reactivo"] in (False, None), (
            f"{s['plataforma']} se declaró concentrada con un solo reactivo "
            "en el corpus: no hay otra pregunta en la que no aparecer.")
        assert s["texto_concentrada"] is None


def test_con_DOS_reactivos_la_concentracion_se_sigue_detectando() -> None:
    """La rama que D1 ya no alcanza, y que el código tiene que conservar.

    `superficie()` no sabe qué dimensión está armando. La próxima que el
    panel sirva puede declarar dos reactivos, y entonces vuelve a hacer
    falta: en las celdas que están a media asta, las apariciones suelen
    estar todas en una pregunta —el modelo NO duda, es consistente— y
    dibujar eso como «la nombra la mitad de las veces» es falso.

    Si esta rama se perdiera, el único síntoma sería que la aclaración deja
    de salir, que no se parece a un error.
    """
    s = vistas.superficie(
        SUPERFICIE_DE_DOS_REACTIVOS, APERTURA_DE_DOS_REACTIVOS
    )
    assert s["concentrada_en_un_reactivo"] is True
    assert [(a["reactivo_id"], a["apariciones"]) for a in s["por_reactivo"]] == [
        ("1.1", 3), ("1.3", 0)
    ]
    # La frase la deriva el servidor, con el conteo adentro: el front decía
    # «las dos preguntas» escrito a mano.
    assert s["texto_concentrada"] == "concentrada en una pregunta"
    assert "de las dos" in s["detalle_concentrada"]


def test_un_reparto_parejo_no_se_declara_concentrado() -> None:
    """La contraparte: si `concentrada` fuera siempre True no diría nada."""
    s = vistas.superficie(SUPERFICIE_REPARTIDA, APERTURA_DE_DOS_REACTIVOS)
    assert s["concentrada_en_un_reactivo"] is False
    assert s["texto_concentrada"] is None


def test_una_celda_en_cero_no_se_declara_concentrada() -> None:
    """Cero apariciones no están «concentradas» en ningún lado."""
    s = vistas.superficie(
        DATOS["superficies"]["mutual"][3], DATOS["apertura"]["mutual"]
    )
    assert s["concentrada_en_un_reactivo"] is None


# ── Sensibilidad y peso de juicio ─────────────────────────────────────────


def test_la_fila_de_marca_ya_no_trae_sensibilidad() -> None:
    """Sin margen de empate, «sensible al peso» no tiene unidad: el bloque
    sale entero."""
    assert not hasattr(vistas, "sensibilidad")
    assert "sensibilidad" not in vistas.fila_de_ranking(_fila("cero"))


def test_el_peso_de_juicio_se_distingue_del_medido() -> None:
    """El fixture marca `google_ai_mode` como juicio (peso 30,86 %, el de
    antes de D48): la vista distingue esa superficie de las medidas."""
    sup = [vistas.superficie(s) for s in DATOS["superficies"]["mutual"]]
    juicio = [s["plataforma"] for s in sup if s["peso_es_juicio"]]
    assert juicio == ["google_ai_mode"]


# ── El campo que se llama al revés de lo que significa ────────────────────


def test_confianza_alta_significa_riesgo_alto_y_no_al_reves() -> None:
    """`menciones.confianza` lleva `riesgo_matching`, no confianza.

    Verificado contra el dato: el YAML del universo tiene 58 marcas en
    `alto` y 233 en `bajo`, y la columna tiene exactamente 58 y 233. Los
    ejemplos lo confirman: en `alto` están «24 Horas», «ABC» y «Metro»
    —palabras corrientes del español— y en `bajo`, «ABIF» y «Accenture».

    Mostrar «confianza: alta» junto a una mención de «Metro» le diría al
    lector lo contrario de lo que pasa. Si alguien «arregla» esta
    traducción creyendo que el nombre del campo era el correcto, este test
    se pone rojo.
    """
    alto = vistas.riesgo_de_coincidencia("alto")
    assert alto["nivel"] == "alto"
    # Y la etiqueta dice QUÉ está en duda. «leer con reserva» no lo decía:
    # se podía entender como que la respuesta entera es sospechosa, cuando
    # lo dudoso es una sola cosa —que este texto hable de la marca y no de
    # la palabra—.
    assert "puede no ser la marca" in alto["texto"], alto["texto"]
    assert "nombre corriente" in alto["texto"], alto["texto"]
    assert vistas.riesgo_de_coincidencia("bajo")["texto"] is None, (
        "Un nombre distintivo no lleva advertencia: si todas la llevaran, "
        "la advertencia no diría nada."
    )


def test_un_valor_desconocido_no_inventa_un_nivel() -> None:
    assert vistas.riesgo_de_coincidencia(None)["nivel"] is None
    assert vistas.riesgo_de_coincidencia("raro")["nivel"] is None


# ── Las etiquetas que explican una cifra se DERIVAN de esa cifra ──────────
#
# Siete etiquetas estaban en pantalla sin que nada las explicara. El arreglo
# no es escribir una frase al lado de cada una: eso sería volver a poner
# prosa junto a un número, que es lo que este panel ya aprendió que
# envejece en silencio. Cada frase sale del mismo dato que la etiqueta.
#
# La prueba de que la derivación es real y no una frase fija con un hueco:
# se mueve el número y se mira si el texto se movió con él.


def test_el_peso_de_juicio_no_dice_decidido() -> None:
    """**«Decidido» decía lo contrario de lo que el campo significa.**

    En castellano se lee como *confirmado*, así que el lector salía
    creyendo que ese 30,9 % era el peso más firme de los seis cuando es el
    único que no tiene una medición detrás.
    """
    sup = [vistas.superficie(s) for s in DATOS["superficies"]["mutual"]]
    juicio = next(s for s in sup if s["peso_es_juicio"])
    assert "decidido" not in juicio["peso_texto"].lower(), juicio["peso_texto"]
    assert "no medido" in juicio["peso_texto"], juicio["peso_texto"]
    assert "a criterio" in juicio["peso_texto"], juicio["peso_texto"]
    # Y el número no se pierde: cuánto vale esa decisión es justamente lo
    # que hay que poder juzgar.
    assert "30,9%" in juicio["peso_texto"], juicio["peso_texto"]


def test_el_peso_medido_no_lleva_la_advertencia_pero_dice_de_donde_sale() -> None:
    """El control, y la razón por la que el caso normal no lleva etiqueta:
    marcar los cinco medidos convertiría la señal en ruido. Su origen va en
    el detalle, no en la pastilla."""
    sup = [vistas.superficie(s) for s in DATOS["superficies"]["mutual"]]
    medido = next(s for s in sup if not s["peso_es_juicio"])
    assert medido["peso_texto"] == "peso 30,9%", medido["peso_texto"]
    assert "Encuesta Descifra" in medido["peso_detalle"]
    assert "Universidad" not in medido["peso_detalle"]
    assert "no medido" not in medido["peso_detalle"]


def test_el_percentil_deja_de_ser_una_abreviatura() -> None:
    """`pct 96,9` abreviaba una palabra que además no se explica sola."""
    p = vistas.percentil(_fila("achs"))
    assert "pct" not in p["texto"], p["texto"]
    assert "83,3" in p["texto"], p["texto"]


def test_el_percentil_declara_sobre_cuantas_marcas_se_calculo() -> None:
    """La pieza que el número escondía: se calcula sobre las marcas de SU
    categoría, y en varias son tres."""
    p = vistas.percentil(_fila("achs"))
    assert "3 marcas" in p["detalle"], p["detalle"]


def test_en_una_categoria_chica_el_percentil_declara_su_grano() -> None:
    """Con 3 marcas el percentil solo puede tomar 3 valores: un puesto de
    diferencia son 33,3 puntos. El decimal promete una precisión que la
    categoría no tiene, y el aviso se DERIVA del tamaño."""
    p = vistas.percentil(_fila("achs"))
    assert "33,3 puntos" in p["detalle"], p["detalle"]


def test_en_una_categoria_grande_el_percentil_no_advierte_de_mas() -> None:
    """La contraparte: con 16 marcas el grano es fino y la advertencia
    sobra. Si saliera siempre, no distinguiría nada."""
    p = vistas.percentil(dict(_fila("achs"), categoria_marcas=16))
    assert "16 marcas" in p["detalle"], p["detalle"]
    assert "solo puede tomar" not in p["detalle"], p["detalle"]


def test_el_percentil_nunca_se_explica_sin_decir_que_NO_dice() -> None:
    """Ser primero de su categoría no dice cuánto te nombran: la
    correlación entre las dos cifras no es 1 y por eso van siempre juntas."""
    for de in (3, 16):
        p = vistas.percentil(dict(_fila("achs"), categoria_marcas=de))
        assert "no cuánto la nombran" in p["detalle"], p["detalle"]


def test_el_empate_dice_con_cuantas_QUE_y_concuerda() -> None:
    """«empatada con 1» no decía con 1 qué."""
    p = vistas.posicion(_fila("uno"))
    assert p["texto_empate"] == "empatada con 1 marca", p["texto_empate"]
    assert "mismo puntaje" in p["detalle_empate"], p["detalle_empate"]
    dos = vistas.posicion(dict(_fila("uno"), empatada_con=["dos", "tres"]))
    assert dos["texto_empate"] == "empatada con 2 marcas", dos["texto_empate"]


def test_el_empate_se_dice_IGUAL_en_todas_las_pantallas() -> None:
    """Un término que cambia de nombre según la pantalla es un término que
    nadie aprende: posición, banda y podio hablan de «el mismo puntaje»."""
    emp = vistas.posicion(_fila("uno"))["detalle_empate"]
    banda = vistas.bandas_de_empate(
        [f for f in DATOS["puntajes"] if f["category_id"] == "chica"]
    )[0]["detalle"]
    for texto in (emp, banda):
        assert "mismo puntaje" in texto, texto
        assert "margen" not in texto and "ruido" not in texto


def test_la_bajada_de_la_categoria_dice_como_se_ordena() -> None:
    filas = [f for f in DATOS["puntajes"] if f["category_id"] == "chica"]
    texto = vistas.cabecera_de_categoria(filas)
    assert "3 marcas" in texto and "exactamente el mismo" in texto, texto
    assert "margen" not in texto and "8,00" not in texto


def test_la_bajada_de_la_categoria_concuerda_con_una_sola_marca() -> None:
    """«1 marcas» se lee como un error del panel, y quien lo lee deja de
    confiar en la cifra de al lado."""
    una = [dict(_fila("achs"), categoria_marcas=1)]
    assert vistas.cabecera_de_categoria(una).startswith("1 marca."), (
        vistas.cabecera_de_categoria(una))


def test_la_superficie_viaja_con_su_nombre_de_producto() -> None:
    """`google_ai_mode` es el identificador de la tabla, no un nombre."""
    sup = [vistas.superficie(s) for s in DATOS["superficies"]["mutual"]]
    assert [s["nombre"] for s in sup] == [
        "ChatGPT", "Google AI Mode", "Gemini", "Claude", "Copilot",
        "Perplexity"]


def test_una_superficie_sin_nombre_declarado_viaja_con_su_identificador() -> None:
    """Degrada al identificador, nunca a un hueco: una celda vacía donde va
    el nombre de la plataforma se lee como un panel roto."""
    s = vistas.superficie(
        {"plataforma": "superficie_nueva", "presencia": 0.0, "prominencia": None,
         "respuestas": 3, "peso": 0.1, "peso_es_juicio": False,
         "puntaje": 0.0})
    assert s["nombre"] == "superficie_nueva"


def test_la_fila_viaja_con_el_identificador_Y_el_nombre_de_su_categoria() -> None:
    """Los dos, no uno. El identificador es lo que la URL nombra; el nombre
    es lo que el lector entiende."""
    f = vistas.fila_de_ranking(_fila("achs"))
    assert f["category_id"] == "mutuales-seguridad"
    assert f["categoria"] == {
        "id": "mutuales-seguridad", "nombre": "Mutuales de seguridad"}


def test_el_riesgo_de_coincidencia_dice_QUE_esta_en_duda() -> None:
    """«leer con reserva» se podía entender como que la respuesta entera es
    sospechosa. Lo dudoso es una sola cosa, y bien acotada."""
    alto = vistas.riesgo_de_coincidencia("alto")
    assert "puede no ser la marca" in alto["texto"], alto["texto"]
    assert "reserva" not in alto["texto"], alto["texto"]


# ── El podio de una tarjeta de la grilla ──────────────────────────────────
#
# La forma del podio se mira en el navegador (`test_grilla_pintada.py`) y
# sobre el front ejecutado (`test_front_ejecutado.py`). Acá quedan los casos
# que el DATO DE HOY no tiene y que por lo tanto ninguna de esas dos
# baterías puede ejercitar: son los que el día que aparezcan no van a
# aparecer con un test al lado.


def _cat(puestos, umbral=5.0):
    """Una categoría con la forma de empates dada, en orden de visibilidad."""
    n = len(puestos)
    ids = [f"m{i}" for i in range(n)]
    return [
        {
            "brand_id": bid, "nombre": f"Marca {i}", "category_id": "c",
            "categoria_marcas": n, "dimension": "visibilidad",
            "dimensiones_del_indice": 5, "visibilidad": 90.0 - i,
            "presencia": 80.0, "prominencia": 70.0,
            "posicion_categoria": puesto,
            "empatada_con": [o for o, q in zip(ids, puestos)
                             if q == puesto and o != bid],
            "umbral_empate_categoria": umbral,
            "percentil_en_categoria": 50.0, "respuestas": 36,
            "sensibilidad_pesos": 1.0, "sensibilidad_alta": False,
        }
        for i, (bid, puesto) in enumerate(zip(ids, puestos))
    ]


def test_una_cabeza_empatada_que_llena_el_podio_no_deja_nada_abajo() -> None:
    """Tres marcas en el puesto 1 llenan los tres casilleros. No pasa hoy
    —las 7 categorías con la cabeza empatada tienen exactamente dos— pero
    el día que pase, poner solo dos y dejar la tercera abajo elegiría una
    al azar para degradarla."""
    p = vistas.podio(_cat([1, 1, 1, 4, 5]))
    assert p["arriba"]["tipo"] == "marcas"
    assert p["arriba"]["brand_ids"] == ["m0", "m1", "m2"]
    assert p["abajo"] == []


def test_una_cabeza_empatada_MAS_GRANDE_que_el_podio_no_elige_tres() -> None:
    """Cuatro marcas en el puesto 1 no caben en tres casilleros, así que el
    podio entero es el ícono de empate. Es la misma regla que corta abajo,
    aplicada arriba: si la banda no cabe, nadie la representa con un logo.
    """
    p = vistas.podio(_cat([1, 1, 1, 1, 5]))
    assert p["arriba"]["tipo"] == "empate"
    assert p["arriba"]["cuantas"] == 4
    assert p["arriba"]["casillas"] == 3
    assert p["cabeza_partida"] is True
    assert p["abajo"] == []


def test_el_podio_de_una_categoria_de_tres_se_llena_entero() -> None:
    """Ninguna de las 55 categorías tiene menos de tres marcas, así que el
    podio siempre se llena. Si alguna vez una tuviera dos, el podio tiene
    que quedar con dos casilleros y no inventar un tercero."""
    p = vistas.podio(_cat([1, 2, 3]))
    assert [c["brand_ids"] for c in [p["arriba"]] + p["abajo"]] == [
        ["m0"], ["m1"], ["m2"]]
    p2 = vistas.podio(_cat([1, 2]))
    assert len([p2["arriba"]] + p2["abajo"]) == 2


def test_el_podio_NO_lleva_ninguna_cifra_de_visibilidad() -> None:
    """La cara de la tarjeta no puede mostrar puntaje crudo, y la forma más
    barata de garantizarlo es que el podio no lo TENGA: nombra marcas por
    `brand_id` y la lista del dorso es la única que las describe.

    Así, además, las dos caras no pueden discrepar."""
    p = vistas.podio(_cat([1, 2, 3, 3]))
    for casillero in [p["arriba"]] + p["abajo"]:
        assert set(casillero) <= {
            "tipo", "puesto", "brand_ids", "cuantas", "casillas", "comparten",
            "texto", "detalle",
        }, casillero
        assert "puntaje" not in casillero
        assert "percentil" not in casillero


def test_la_grilla_agrupa_por_categoria_y_ordena_por_NOMBRE() -> None:
    """`combustibles-gas` y «Combustibles y gas» no ordenan igual, y lo que
    el lector recorre con la vista es el nombre."""
    filas = []
    for cid in ("universidades", "aerolineas", "banca"):
        for f in _cat([1, 2, 3]):
            filas.append(dict(f, category_id=cid,
                              brand_id=f"{cid}-{f['brand_id']}"))
    g = vistas.grilla(filas)
    assert [t["categoria"]["nombre"] for t in g] == sorted(
        t["categoria"]["nombre"] for t in g)
    assert {t["category_id"] for t in g} == {
        "universidades", "aerolineas", "banca"}
    assert all(t["marcas"] == 3 for t in g)


def test_la_grilla_ordena_cada_categoria_por_visibilidad_antes_de_armar_el_podio() -> None:
    """El podio se arma banda por banda sobre las filas EN ORDEN. Una
    categoría que llegara desordenada pondría en el primer casillero a una
    marca que no encabeza, y nada se vería raro: habría tres logos."""
    filas = _cat([1, 2, 3])
    g = vistas.grilla(list(reversed(filas)))
    assert g[0]["podio"]["arriba"]["brand_ids"] == ["m0"]
    assert [m["brand_id"] for m in g[0]["lista"]] == ["m0", "m1", "m2"]


def test_la_tarjeta_cuenta_marcas_con_su_concordancia() -> None:
    """«1 marcas» se lee como un error del panel, y quien lo lee deja de
    confiar en la cifra que lo acompaña."""
    assert vistas.tarjeta_de_categoria(_cat([1, 2, 3]))["texto_marcas"] == "3 marcas"
    assert vistas.tarjeta_de_categoria(_cat([1]))["texto_marcas"] == "1 marca"
