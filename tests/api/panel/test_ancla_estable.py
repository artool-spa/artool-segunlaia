"""`ancla_id`: la clave del buzón, comparada contra la de scoring.

**Por qué este archivo existe.** Un hash que coincide «casi» no coincide. Si
el separador, el orden de los campos, la codificación o el formato de
`pos_char` difieren en un carácter, el buzón calcula un sha256 perfectamente
válido que **no se une con nada** — y el síntoma es idéntico al de no haber
guardado la columna: cero filas al cruzar, sin error en ninguna parte, sin
fila huérfana que alguien pueda ver. No hay forma de descubrirlo mirando el
valor: 64 hex se ven bien siempre.

**Lo único que caza eso es comparar DOS FUENTES**, no una fuente contra una
constante que alguien tecleó mirando la otra. Por eso
se importa la implementación de scoring desde su fuente
—`segunlaia/scoring/polaridad.py::ancla_id`— y **no se copia**. Si scoring
cambia la definición, estos tests se ponen rojos, que es exactamente lo que
tienen que hacer: la divergencia es el defecto.

**Lo que NO es este archivo.** No prueba que el buzón escriba la columna —de
eso se ocupa `test_feedback.py::TestElAncla`— ni toca BigQuery. Acá solo se
comparan dos funciones puras sobre los mismos valores.
"""
from __future__ import annotations

import pytest

from segunlaia.api.panel.feedback import ancla_id as ancla_del_buzon
from segunlaia.scoring.polaridad import ancla_id as ANCLA_DE_SCORING

#: De dónde sale la implementación de scoring: el mensaje de cada fallo lo
#: nombra. Si el import falla, la colección falla: nunca un `skip`, que
#: dejaría la suite verde sin que nadie comparara las dos claves.
PROCEDENCIA = "import segunlaia.scoring.polaridad"


#: Los valores sobre los que se comparan las dos implementaciones. Cada fila
#: está elegida para que una divergencia distinta la rompa:
#:
#: * las dos primeras son el caso normal, con los cuatro campos distintos
#:   entre sí — si alguien invirtiera `run_id` y `response_id`, cambian;
#: * `pos_char` va de 1 a cuatro dígitos: caza un `zfill`, un `:03d` o
#:   cualquier otro relleno que a simple vista no se note;
#: * la de `ñ`/`é` caza un `.encode()` con la codificación de la plataforma
#:   en vez de utf-8 — en ASCII puro las dos dan lo mismo y el defecto
#:   viajaría invisible hasta la primera respuesta con tilde;
#: * la del guion bajo y los guiones es la forma real de los ids de Alpha.
CASOS = [
    ("alpha-v1-20260919", "resp-0001", "mutual", 1),
    ("alpha-v1-20260919", "resp-0001", "mutual", 23),
    ("alpha-v1-20260919", "resp-9999", "achs", 7),
    ("alpha-v1-20260919", "resp-9999", "achs", 1000),
    ("run_2", "r_a-b_c", "clinica-alemana", 12345),
    ("corrida-ñoña", "respuesta-é", "la-araucana", 42),
]


@pytest.mark.parametrize("caso", CASOS, ids=lambda c: f"{c[1]}@{c[3]}")
def test_el_ancla_del_buzon_es_la_misma_que_la_de_scoring(caso):
    """La prueba de que une. Si esto es rojo, la columna no sirve.

    **Cuatro mutantes vistos fallar el 2026-10-03**, sobre
    `feedback.ancla_id` y revirtiendo después de cada uno:

    | mutante                        | casos en rojo |
    |--------------------------------|---------------|
    | separador `\\|` → `·`           | 6 de 6        |
    | `run_id` y `response_id` al revés | 6 de 6     |
    | `pos_char` → `pos_char - 1` (0-based) | 6 de 6  |
    | `encode("utf-8")` → `encode("latin-1")` | **1 de 6** |

    El último es la razón de ser del caso con `ñ` y `é`: los otros cinco
    son ASCII puro y en ASCII las dos codificaciones dan el mismo byte, así
    que sin esa fila el cambio de codificación habría pasado verde y el
    defecto habría viajado hasta la primera respuesta con tilde.
    """
    run_id, response_id, brand_id, pos_char = caso
    assert ancla_del_buzon(run_id, response_id, brand_id, pos_char) == \
        ANCLA_DE_SCORING(run_id, response_id, brand_id, pos_char), (
            "el ancla del buzón NO coincide con la de scoring "
            f"({PROCEDENCIA}). Un reporte guardado con esta clave no se une "
            "con ninguna fila al cruzar, y no da error en ninguna parte.")


def test_la_comparacion_sale_de_la_fuente_de_scoring_y_no_de_una_copia():
    """Sin esto, el test de arriba podría estar comparándose consigo mismo.

    Es el modo de falla de un test de equivalencia mal armado: si
    `_cargar_scoring` devolviera por error la función del buzón, los seis
    casos pasarían y no se habría comparado nada.
    """
    assert ANCLA_DE_SCORING is not ancla_del_buzon
    assert "polaridad" in PROCEDENCIA, PROCEDENCIA


def test_las_dos_implementaciones_rechazan_un_pos_char_0_based():
    """`pos_char` es 1-based en este código, medido sobre C10.

    No se supone: se comprueba contra la fuente de ellos. Si scoring lo
    tomara 0-based, los hashes no coincidirían nunca y el síntoma sería el
    de siempre — cero filas al cruzar.
    """
    for pos in (0, -1):
        with pytest.raises(ValueError):
            ancla_del_buzon("run", "resp", "marca", pos)
        with pytest.raises(ValueError):
            ANCLA_DE_SCORING("run", "resp", "marca", pos)


def test_correr_el_offset_en_uno_cambia_el_ancla():
    """El ancla de la mención del carácter 23 no es la del 22.

    Lo que ancla que el 1-based importe: si alguien «normalizara» restando
    uno antes de hashear, el test de equivalencia se pondría rojo, y este
    dice por qué.
    """
    a = ancla_del_buzon("run", "resp", "marca", 23)
    b = ancla_del_buzon("run", "resp", "marca", 22)
    assert a != b


def test_el_ancla_no_lleva_la_version_del_matcher_adentro():
    """Es la propiedad entera: sobrevive al repoblado.

    `mencion_id` lleva `matcher_version` en el hash a propósito y se
    regenera con cada versión de alias. El ancla se calcula sobre cuatro
    campos que son todos anteriores al matcher, así que dos versiones de
    alias que dejen la mención en el mismo offset dan el MISMO ancla —y la
    firma de la función no tiene dónde recibir la versión aunque alguien
    quisiera pasársela.
    """
    import inspect
    parametros = list(inspect.signature(ancla_del_buzon).parameters)
    assert parametros == ["run_id", "response_id", "brand_id", "pos_char"]
    assert "mencion" not in parametros, (
        "la forma literal no entra al ancla: un alias más largo que arranca "
        "en el mismo carácter deja válida la etiqueta y hay que conservarla")
