"""Verificación literal de la cita (C19): la hace el código, nunca el modelo."""
from segunlaia.cualitativa import citas
from apoyo_cualitativa import respuestas_de_ejemplo, una  # noqa: F401


def _invariante(texto, v):
    assert texto[v.pos_char - 1: v.pos_char - 1 + v.largo] == v.cita


def test_exacta_en_una_respuesta(una):
    r = una("2.2", "gemini")
    frag = r.answer_text[300:420].strip()
    v = citas.verificar(r.answer_text, frag)
    assert v.verificacion == citas.EXACTA
    assert v.pos_char == r.answer_text.index(frag) + 1 and v.largo == len(frag)
    _invariante(r.answer_text, v)


def test_normalizada_devuelve_el_tramo_original_con_formato():
    texto = "Intro.\n\nEl **Banco de Chile** es  una de las “principales” instituciones."
    v = citas.verificar(texto, 'El Banco de Chile es una de las "principales" instituciones.')
    assert v.verificacion == citas.NORMALIZADA
    assert v.cita == "El **Banco de Chile** es  una de las “principales” instituciones."
    _invariante(texto, v)


def test_normalizada_en_una_respuesta_sin_asteriscos(respuestas_de_ejemplo):
    r = next(x for x in respuestas_de_ejemplo if "**" in x.answer_text)
    i = r.answer_text.index("**")
    tramo = r.answer_text[max(0, i - 40): i + 60]
    v = citas.verificar(r.answer_text, tramo.replace("**", ""))
    assert v.verificacion in (citas.NORMALIZADA, citas.EXACTA)
    _invariante(r.answer_text, v)
    assert v.cita.replace("**", "").strip() == tramo.replace("**", "").strip()


def test_parafrasis_es_no_encontrada():
    v = citas.verificar("El banco fue fundado en 1893.", "El banco se fundó en 1893.")
    assert v.verificacion == citas.NO_ENCONTRADA
    assert v.pos_char is None and v.largo is None
    assert v.cita == "El banco se fundó en 1893."


def test_numero_cambiado_es_no_encontrada():
    v = citas.verificar("Multa de UF 617,98 en 2025.", "Multa de UF 617,99 en 2025.")
    assert v.verificacion == citas.NO_ENCONTRADA


def test_elipsis_en_los_bordes_se_ignora():
    v = citas.verificar("uno dos tres cuatro", "...dos tres…")
    assert v.verificacion == citas.EXACTA and v.cita == "dos tres" and v.pos_char == 5


def test_dos_apariciones_toma_la_primera():
    v = citas.verificar("abc X abc", "abc")
    assert v.pos_char == 1


def test_cita_vacia_no_se_encuentra():
    assert citas.verificar("texto", "   ").verificacion == citas.NO_ENCONTRADA
    assert citas.verificar("texto", "").verificacion == citas.NO_ENCONTRADA


def test_espacio_no_puede_unir_palabras_separadas_por_formato():
    # «ab» no está en «a b»: colapsar espacios no debe borrar el espacio
    assert citas.verificar("a b", "ab").verificacion == citas.NO_ENCONTRADA


def test_cita_al_inicio_del_texto():
    v = citas.verificar("Banco de Chile es un banco.", "Banco de Chile")
    assert v.verificacion == citas.EXACTA and v.pos_char == 1


def test_salto_de_linea_cuenta_como_espacio():
    texto = "Fortalezas:\n\n- Solidez\nfinanciera alta."
    v = citas.verificar(texto, "Solidez financiera alta.")
    assert v.verificacion == citas.NORMALIZADA and v.cita == "Solidez\nfinanciera alta."
    _invariante(texto, v)


# ------------------------------------------------- reglas cv2 (casos del piloto)

def test_version_del_verificador():
    assert citas.VERSION == "cv2"


def test_escape_unicode_escrito_como_texto():
    texto = "Quejas: **Intermitencias del servicio por aplicación** y problemas."
    v = citas.verificar(texto, "**Intermitencias del servicio por aplicaci\\u00f3n**")
    assert v.verificacion == citas.EXACTA and v.cita == "**Intermitencias del servicio por aplicación**"
    _invariante(texto, v)


def test_barra_de_escape_del_markdown_en_el_texto():
    texto = r"La CMF sancionó al banco con UF 617,98 \(equivalente a $24 millones\) por la falta."
    v = citas.verificar(texto, "con UF 617,98 (equivalente a $24 millones) por la falta")
    assert v.verificacion == citas.NORMALIZADA
    assert v.cita == r"con UF 617,98 \(equivalente a $24 millones\) por la falta"
    _invariante(texto, v)


def test_primera_letra_en_minuscula():
    texto = "Fondo.\n\nEl 26 de mayo de 2025, la CMF informó la multa."
    v = citas.verificar(texto, "el 26 de mayo de 2025, la CMF informó la multa.")
    assert v.verificacion == citas.NORMALIZADA and v.cita.startswith("El 26")
    _invariante(texto, v)


def test_marcas_pegadas_al_final():
    texto = "Ha tenido períodos con acreditaciones de duración limitada. Otra cosa."
    for cola in ("</cita>", "</_>", "]}", "}},{", "\\", "</br>"):
        v = citas.verificar(texto, "Ha tenido períodos con acreditaciones de duración limitada." + cola)
        assert v.verificacion == citas.EXACTA, cola
        _invariante(texto, v)


def test_corchete_de_referencia_balanceado_no_se_corta():
    texto = "revisaban denuncias por lucro.[2][5][11] Fin."
    v = citas.verificar(texto, "revisaban denuncias por lucro.[2][5][11]")
    assert v.verificacion == citas.EXACTA and v.cita.endswith("[11]")


def test_codificacion_rota_sigue_sin_encontrarse():
    v = citas.verificar("Es una institución de educación superior.", "Es una instituciĂłn de educaciĂłn superior.")
    assert v.verificacion == citas.NO_ENCONTRADA


def test_la_cita_tal_cual_gana_sobre_la_limpia():
    # si la cita literal existe con su barra final, no se recorta
    texto = "ruta C:\\datos\\ y más"
    v = citas.verificar(texto, "ruta C:\\datos\\")
    assert v.verificacion == citas.EXACTA and v.cita == "ruta C:\\datos\\"


def test_corchete_balanceado_se_conserva_al_limpiar_una_marca_final():
    texto = "revisaban denuncias por lucro.[2][5][11] Fin."
    v = citas.verificar(texto, "revisaban denuncias por lucro.[2][5][11]</cita>")
    assert v.verificacion == citas.EXACTA and v.cita == "revisaban denuncias por lucro.[2][5][11]"
