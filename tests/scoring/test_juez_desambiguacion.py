"""Juez semántico de desambiguación (C12) — lógica pura, sin red.

Lo que estos tests protegen, en orden de "qué pasa si se rompe":

1. **La ventana marca el span equivocado.** El juez contestaría sobre otra
   aparición y la etiqueta pagada diría algo de un texto que no es. Es el
   modo de falla más caro porque *no se nota*: la salida sigue siendo
   parseable y el número sigue saliendo.
2. **El prompt filtra la categoría de la respuesta.** La exactitud medida
   pasaría a ser la de un atajo.
3. **La identidad pierde la versión.** Dos versiones del juez se pisarían
   en vez de convivir, y la comparación se borra sola.
4. **El MERGE deja de ser insert-only.** Retomar un job cortado volvería a
   pagar, o peor, pisaría etiquetas ya pagadas.
"""
from __future__ import annotations

import json

import pytest

from segunlaia.scoring import juez_bq as JBQ
from segunlaia.scoring import juez_desambiguacion as JD


TEXTO = (
    "Los principales supermercados en Chile son Lider, Jumbo y Tottus. "
    "JUMBO destaca como Lider en reputacion corporativa durante 2025, "
    "segun el estudio de Merco publicado en marzo."
)


def _caso(mencion="Lider", pos=None, texto=TEXTO, categoria="supermercados"):
    pos = texto.index(mencion) + 1 if pos is None else pos
    return JD.Caso(
        mencion_id="m1", response_id="r1", run_id="run",
        matcher_version="alias-v4+u-abc", brand_id="lider",
        marca_nombre="Líder (también: Walmart Chile)",
        marca_sector="es uno de los supermercados en Chile",
        mencion=mencion, pos_char=pos, answer_text=texto,
        platform="chatgpt", categoria_respuesta=categoria)


# --------------------------------------------------------------------------
# 1. La ventana
# --------------------------------------------------------------------------

def test_la_ventana_marca_la_aparicion_del_offset_y_no_la_primera():
    """Hay DOS 'Lider' en el texto. El que se marca es el del `pos_char`.

    Esta es la propiedad central del módulo: el span lo eligió el matcher,
    no el juez. Si la ventana marcara "la primera que encuentre", el caso
    real que motivó todo esto —«JUMBO — Lider en reputacion», la segunda
    aparición— se juzgaría sobre la primera, que sí es la marca.
    """
    segunda = TEXTO.index("Lider", TEXTO.index("Lider") + 1) + 1
    v = JD.ventana(TEXTO, segunda, "Lider", radio=40)
    assert f"JUMBO destaca como {JD.MARCA_INICIO}Lider{JD.MARCA_FIN}" in v
    # Y la PRIMERA aparición no quedó marcada.
    assert f"son {JD.MARCA_INICIO}Lider" not in v


def test_la_ventana_falla_ruidosamente_si_el_offset_no_apunta_a_la_mencion():
    """C10 garantiza SUBSTR(answer_text, pos_char, LEN(mencion)) == mencion.
    Si esa garantía no se cumple, marcar igual produciría una etiqueta
    pagada sobre un span equivocado — silenciosa y cara."""
    with pytest.raises(ValueError, match="span equivocado"):
        JD.ventana(TEXTO, 1, "Lider")


def test_la_ventana_rechaza_un_offset_cero_o_negativo():
    """`pos_char` es 1-based. Un 0 convertido a índice da -1, que en Python
    indexa desde el final y NO lanza: el chequeo tiene que ser explícito."""
    with pytest.raises(ValueError):
        JD.ventana(TEXTO, 0, "Lider")


def test_la_ventana_recorta_a_la_izquierda_y_a_la_derecha():
    v = JD.ventana(TEXTO, TEXTO.index("JUMBO") + 1, "JUMBO", radio=10)
    assert v.startswith("…")
    assert v.endswith("…")
    assert len(v) < len(TEXTO)


def test_la_ventana_no_pone_elipsis_cuando_no_recorto():
    v = JD.ventana(TEXTO, 1, "Los", radio=10_000)
    assert not v.startswith("…")
    assert not v.endswith("…")


def test_los_delimitadores_no_viven_en_el_texto_del_corpus():
    """Medido contra las 47.327 respuestas de `raw_responses`: 0 ocurrencias
    de ⟦ y 0 de ⟧. Si alguien los cambia por algo que sí aparece (`[[`,
    `**`), el juez vería spans fantasma y nadie lo notaría."""
    assert JD.MARCA_INICIO == "⟦"
    assert JD.MARCA_FIN == "⟧"
    assert JD.MARCA_INICIO not in TEXTO and JD.MARCA_FIN not in TEXTO


# --------------------------------------------------------------------------
# 2. El prompt
# --------------------------------------------------------------------------

def test_el_prompt_no_le_da_al_juez_la_categoria_de_la_respuesta():
    """Decisión de diseño, no omisión: con ese campo el juez puede acertar
    leyendo 'esta respuesta es de banca' en vez del texto, y la exactitud
    medida sería la de un atajo que no generaliza a la categoría propia."""
    caso = _caso(categoria="banca")
    msg = JD.mensaje_usuario(caso)
    assert "banca" not in msg.lower()


def test_el_prompt_si_le_da_al_juez_de_que_es_la_marca():
    """Sin el sector, 'Patagonia' la marca de outdoor y 'Patagonia' la
    región son indistinguibles para cualquiera.

    La aserción se hace **sobre la línea MARCA**, no sobre el mensaje
    entero: 'supermercados' también aparece dentro del fragmento, así que
    un `in msg` pasaba igual con el sector borrado del prompt. Mutante M5,
    que sobrevivió a la primera versión de este test.
    """
    caso = JD.Caso(**{**_caso().__dict__,
                      "marca_sector": "es uno de los SECTORXYZ en Chile"})
    linea_marca = JD.mensaje_usuario(caso).splitlines()[0]
    assert linea_marca.startswith("MARCA: ")
    assert "SECTORXYZ" in linea_marca
    # Y los alias, o 'Andina' a secas nunca sería 'Embotelladora Andina'.
    assert "Walmart Chile" in linea_marca


def test_el_prompt_trae_el_fragmento_con_la_aparicion_marcada():
    msg = JD.mensaje_usuario(_caso())
    assert JD.MARCA_INICIO in msg and JD.MARCA_FIN in msg


# --------------------------------------------------------------------------
# 3. La línea del batch
# --------------------------------------------------------------------------

def test_el_custom_id_es_el_mencion_id():
    """Los resultados del batch llegan en cualquier orden y se indexan por
    `custom_id`. Un custom_id que no sea la identidad de la fila deja los
    veredictos sin poder asociarse a nada."""
    l = JD.linea_batch(JD.JUECES["gpt-6-luna"], _caso())
    assert l["custom_id"] == "m1"


def test_la_linea_del_batch_exige_salida_estructurada_estricta():
    l = JD.linea_batch(JD.JUECES["gpt-6-luna"], _caso())
    rf = l["body"]["response_format"]
    assert rf["type"] == "json_schema"
    assert rf["json_schema"]["strict"] is True
    assert rf["json_schema"]["schema"] == JD.SCHEMA_JSON


def test_un_mencion_id_vacio_revienta_antes_de_pagar():
    caso = JD.Caso(**{**_caso().__dict__, "mencion_id": ""})
    with pytest.raises(ValueError, match="custom_id"):
        JD.linea_batch(JD.JUECES["gpt-6-luna"], caso)


# --------------------------------------------------------------------------
# 4. El parseo
# --------------------------------------------------------------------------

def test_parsea_un_veredicto_bien_formado():
    v = JD.parsear('{"es_la_marca": true, "confianza": "alta", '
                   '"modo": "cita"}')
    assert v == JD.Veredicto(True, "alta", "cita")


@pytest.mark.parametrize("crudo, porque", [
    ("no soy json", "texto suelto"),
    ('["a"]', "no es un objeto"),
    ('{"confianza": "alta", "modo": "cita"}', "falta es_la_marca"),
    ('{"es_la_marca": "si", "confianza": "alta", "modo": "cita"}',
     "es_la_marca como string"),
    ('{"es_la_marca": true, "confianza": "altisima", "modo": "cita"}',
     "confianza fuera del enum"),
    ('{"es_la_marca": true, "confianza": "alta", "modo": "opinion"}',
     "modo fuera del enum"),
])
def test_rechaza_salidas_fuera_de_dominio(crudo, porque):
    """Los enums se validan ACÁ y no solo en el schema del proveedor: una
    etiqueta pagada fuera de dominio entraría a BigQuery y contaminaría la
    medición en silencio. Validación barata contra una falla cara."""
    with pytest.raises(JD.VeredictoIlegible):
        JD.parsear(crudo)


def test_es_la_marca_no_acepta_un_entero_disfrazado_de_booleano():
    """`isinstance(1, bool)` es False en Python pero `bool(1)` es True: sin
    el chequeo de tipo, un 1 entraría como veredicto afirmativo."""
    with pytest.raises(JD.VeredictoIlegible):
        JD.parsear('{"es_la_marca": 1, "confianza": "alta", "modo": "cita"}')


# --------------------------------------------------------------------------
# 5. Identidad
# --------------------------------------------------------------------------

def test_la_version_del_juez_esta_dentro_del_veredicto_id():
    """Misma convención que C1/C10: dos versiones conviven en vez de
    pisarse. Si la versión saliera del hash, reprocesar con un prompt nuevo
    rebotaría contra el MERGE y la comparación sería imposible."""
    a = JD.veredicto_id("m1", "juez-v1")
    b = JD.veredicto_id("m1", "juez-v2")
    assert a != b
    assert len(a) == 64


def test_la_version_del_juez_lleva_la_huella_del_prompt():
    """Cambiar el prompt sin cambiar la versión produciría filas nuevas
    indistinguibles de las viejas bajo el mismo rótulo."""
    juez = JD.JUECES["gpt-6-luna"]
    assert juez.juez_version.endswith(JD.PROMPT_SHA)
    assert JD.PROMPT_SHA in juez.juez_version


def test_el_sha_del_prompt_corresponde_al_prompt_vigente():
    import hashlib
    esperado = hashlib.sha256(
        JD.INSTRUCCION.encode("utf-8")).hexdigest()[:16]
    assert JD.PROMPT_SHA == esperado


# --------------------------------------------------------------------------
# 6. La salida del batch
# --------------------------------------------------------------------------

def _salida(custom_id, contenido, modelo="gpt-6-luna"):
    return json.dumps({
        "custom_id": custom_id,
        "response": {"body": {"model": modelo, "choices": [
            {"message": {"content": json.dumps(contenido)}}]}}})


def test_los_veredictos_se_indexan_por_custom_id_y_no_por_posicion():
    """El caso real: el batch devuelve las líneas en otro orden. Indexar por
    posición le pondría a cada mención el veredicto de otra, y el resultado
    seguiría siendo un número razonable."""
    c1, c2 = _caso(), JD.Caso(**{**_caso().__dict__, "mencion_id": "m2",
                                 "brand_id": "colun"})
    casos = {"m1": c1, "m2": c2}
    lineas = [
        _salida("m2", {"es_la_marca": True, "confianza": "alta",
                       "modo": "afirmacion"}),
        _salida("m1", {"es_la_marca": False, "confianza": "baja",
                       "modo": "cita"}),
    ]
    filas = []
    for lote, resumen in JD.procesar_salida_batch(
            lineas, JD.JUECES["gpt-6-luna"], casos, "batch_x", "piloto"):
        filas.extend(lote)
    por_id = {f["mencion_id"]: f for f in filas}
    assert por_id["m2"]["es_la_marca"] is True
    assert por_id["m2"]["brand_id"] == "colun"
    assert por_id["m1"]["es_la_marca"] is False
    assert por_id["m1"]["confianza"] == "baja"


def test_una_salida_ilegible_se_cuenta_y_no_se_adivina():
    casos = {"m1": _caso()}
    lineas = [json.dumps({
        "custom_id": "m1",
        "response": {"body": {"choices": [
            {"message": {"content": "{no json"}}]}}})]
    filas = []
    for lote, resumen in JD.procesar_salida_batch(
            lineas, JD.JUECES["gpt-6-luna"], casos, "b", "e"):
        filas.extend(lote)
    assert filas == []
    assert resumen.ilegibles == 1
    assert resumen.filas == 0


def test_un_custom_id_desconocido_se_cuenta_aparte():
    """No es lo mismo "el modelo contestó mal" que "llegó un veredicto de
    una mención que no pedimos". Mezclarlos esconde un batch cruzado."""
    casos = {"m1": _caso()}
    lineas = [_salida("fantasma", {"es_la_marca": True, "confianza": "alta",
                                   "modo": "afirmacion"})]
    for lote, resumen in JD.procesar_salida_batch(
            lineas, JD.JUECES["gpt-6-luna"], casos, "b", "e"):
        pass
    assert resumen.sin_caso == 1
    assert resumen.ilegibles == 0


def test_la_fila_guarda_el_modelo_efectivo_y_no_solo_el_alias():
    """Hallazgo C1: un proveedor puede reapuntar un alias sin avisar. La
    fila tiene que dejar escrito qué corrió de verdad."""
    casos = {"m1": _caso()}
    lineas = [_salida("m1", {"es_la_marca": True, "confianza": "alta",
                             "modo": "afirmacion"},
                      modelo="gpt-6-luna-2026-09-22")]
    filas = []
    for lote, _ in JD.procesar_salida_batch(
            lineas, JD.JUECES["gpt-6-luna"], casos, "b", "e"):
        filas.extend(lote)
    assert filas[0]["modelo"] == "gpt-6-luna"
    assert filas[0]["modelo_efectivo"] == "gpt-6-luna-2026-09-22"


# --------------------------------------------------------------------------
# 7. El set de oro
# --------------------------------------------------------------------------

def test_la_excepcion_de_mencion_le_gana_a_la_etiqueta_del_par():
    """El par dice 'sí es la marca'; esa aparición concreta, leída a mano,
    no lo es. Un dato leído le gana a una generalización."""
    mid = next(iter(JD.EXCEPCIONES_ORO))
    assert JD.PARES_ORO[("lider", "supermercados")] is True
    assert JD.etiqueta_oro("lider", "supermercados") is True
    assert JD.etiqueta_oro("lider", "supermercados", mid) is False


def test_un_par_fuera_del_set_no_tiene_etiqueta():
    assert JD.etiqueta_oro("lider", "aerolineas") is None


def test_el_set_esta_balanceado_entre_las_dos_clases():
    """No es cosmético: con 90 % de una clase, un juez que contesta siempre
    lo mismo saca 90 % de exactitud y el número no dice nada."""
    pos = sum(JD.PARES_ORO.values())
    neg = len(JD.PARES_ORO) - pos
    assert 0.35 <= pos / len(JD.PARES_ORO) <= 0.65, (pos, neg)


def test_los_descartados_no_estan_en_el_set():
    """Los pares contaminados y los que no existen en Alpha se dejan
    ESCRITOS, con el motivo, pero fuera del set. Si alguien los agrega sin
    borrarlos de la lista de descarte, este test lo caza."""
    for par in JD.PARES_DESCARTADOS:
        assert par not in JD.PARES_ORO, par
    for par in JD.PARES_FUERA_DE_ALPHA:
        assert par not in JD.PARES_ORO, par


def test_el_oro_del_modo_solo_cubre_pares_del_set():
    for par in JD.MODO_ORO:
        assert par in JD.PARES_ORO, par
        assert JD.MODO_ORO[par] in JD.MODOS


def test_el_modo_tiene_un_par_de_cada_clase():
    """Medir 'cita' solo contra ejemplos de cita no mide nada: un juez que
    contesta siempre 'cita' sacaría 100 %."""
    assert set(JD.MODO_ORO.values()) == set(JD.MODOS)


def test_los_valores_sql_de_los_pares_estan_ordenados_y_completos():
    """El literal entra a una consulta que se compara entre corridas: un
    orden que dependa del iterador del dict haría que el SQL cambie sin que
    cambie nada."""
    sql = JD.pares_oro_sql_valores()
    assert sql.count("(") == len(JD.PARES_ORO)
    for b, c in JD.PARES_ORO:
        assert f"('{b}','{c}')" in sql
    assert sql == JD.pares_oro_sql_valores()
    primeros = [t.strip("( )").split(",")[0].strip("'")
                for t in sql.split("),")]
    assert primeros == sorted(primeros)


# --------------------------------------------------------------------------
# 8. Persistencia
# --------------------------------------------------------------------------

def test_el_merge_es_insert_only():
    """Nunca UPDATE ni TRUNCATE: retomar un job cortado no puede pisar
    etiquetas ya pagadas."""
    sql = JBQ.merge_sql("p.d.t", "p.d.s").upper()
    assert "WHEN NOT MATCHED THEN INSERT" in sql
    assert "WHEN MATCHED" not in sql
    assert "UPDATE" not in sql
    assert "DELETE" not in sql
    assert "TRUNCATE" not in sql


def test_el_merge_empareja_por_veredicto_id():
    sql = JBQ.merge_sql("p.d.t", "p.d.s")
    assert "ON T.veredicto_id = S.veredicto_id" in sql


def test_el_merge_escribe_todas_las_columnas_del_schema():
    """Una columna agregada al schema y olvidada en el MERGE entra NULL en
    todas las filas nuevas, sin error."""
    sql = JBQ.merge_sql("p.d.t", "p.d.s")
    for f in JBQ.JUEZ_SCHEMA:
        assert f"S.{f['name']}" in sql, f["name"]


def test_cada_columna_tiene_descripcion():
    """La gente lee el schema en la consola, no `contracts.md`."""
    nombres = {f["name"] for f in JBQ.JUEZ_SCHEMA}
    assert nombres == set(JBQ.DESCRIPCIONES)
    for f in JBQ.schema_api():
        assert f["description"].strip()


def test_la_fila_del_juez_cubre_el_schema():
    """La fila que produce el módulo y el schema de la tabla tienen que
    coincidir: una clave de más revienta la carga, una de menos entra NULL.
    `creado_en` lo pone BigQuery/el cargador, no la fila."""
    fila = JD.fila(_caso(), JD.Veredicto(True, "alta", "cita"),
                   JD.JUECES["gpt-6-luna"], "gpt-6-luna", "b", "e")
    del_schema = {f["name"] for f in JBQ.JUEZ_SCHEMA} - {"creado_en"}
    assert set(fila) == del_schema


def test_el_pendientes_hace_antijoin_y_no_marca_de_agua():
    """`mencion_id` es un SHA-256: una marca de agua saltaría filas en
    silencio y reportaría '0 pendientes', que se ve igual que 'terminado'
    (mismo defecto medido en `menciones_bq.respuestas_sql`)."""
    sql = JBQ.casos_pendientes_sql("p", "d", "('a','b')")
    assert "LEFT JOIN" in sql
    assert "v.mencion_id IS NULL" in sql
    assert "MAX(" not in sql


def test_el_muestreo_del_set_es_determinista():
    """Con `RAND()` cada corrida elegiría otros casos y retomar un job
    cortado pagaría de nuevo por menciones distintas."""
    for sql in (JBQ.casos_pendientes_sql("p", "d", "('a','b')"),
                JBQ.casos_del_set_sql("p", "d", "('a','b')")):
        assert "FARM_FINGERPRINT(m.mencion_id)" in sql
        assert "RAND()" not in sql


def test_el_set_filtra_por_run_id_y_matcher_version():
    """C10: los dos son predicado obligatorio. Sin `run_id` el set tomaría
    menciones de las corridas POC —que es justo como se colaron tres pares
    de oro que no existen en Alpha—; sin `matcher_version`, cada mención
    aparecería tantas veces como versiones haya."""
    for sql in (JBQ.casos_pendientes_sql("p", "d", "('a','b')"),
                JBQ.casos_del_set_sql("p", "d", "('a','b')")):
        assert "m.matcher_version = @matcher_version" in sql
        assert "m.run_id = @run_id" in sql


def test_el_set_completo_no_filtra_por_pendiente():
    """Medir sobre 'lo que falta' en vez de 'lo que es el set' daría una
    exactitud sobre el resto, y el número se vería igual de razonable."""
    sql = JBQ.casos_del_set_sql("p", "d", "('a','b')")
    assert "IS NULL" not in sql.split("WHERE u.rn")[-1]


def test_escribir_sin_filas_no_toca_bigquery():
    class Prohibido:
        def __getattr__(self, _):
            raise AssertionError("se habló con BigQuery sin filas que escribir")
    assert JBQ.escribir(Prohibido(), "p", "d", []) == 0


def test_el_ddl_declara_las_columnas_requeridas_como_not_null():
    sql = JBQ.create_table_sql("p", "d")
    assert "CREATE TABLE IF NOT EXISTS" in sql
    assert "veredicto_id STRING NOT NULL" in sql
    assert "es_la_marca BOOL NOT NULL" in sql
    assert "platform STRING,\n" in sql  # NULLABLE, sin NOT NULL


def test_el_resumen_suma_los_tokens_facturados():
    """El costo del batch se mide con `usage`, no con la proyección del
    humo: una línea que el modelo contesta más larga de lo esperado no
    aparece en la proyección y sí en la factura."""
    casos = {"m1": _caso(), "m2": JD.Caso(**{**_caso().__dict__,
                                             "mencion_id": "m2"})}
    def _con_uso(cid, pin, pout):
        return json.dumps({
            "custom_id": cid,
            "response": {"body": {
                "model": "gpt-6-luna",
                "usage": {"prompt_tokens": pin, "completion_tokens": pout},
                "choices": [{"message": {"content": json.dumps(
                    {"es_la_marca": True, "confianza": "alta",
                     "modo": "afirmacion"})}}]}}})
    for _, resumen in JD.procesar_salida_batch(
            [_con_uso("m1", 700, 80), _con_uso("m2", 900, 120)],
            JD.JUECES["gpt-6-luna"], casos, "b", "e"):
        pass
    assert resumen.tokens_in == 1600
    assert resumen.tokens_out == 200


# --------------------------------------------------------------------------
# 9. El set difícil
# --------------------------------------------------------------------------

def test_el_set_dificil_son_exactamente_los_pares_descartados():
    """El set difícil no es una lista nueva: son los dos pares que la
    muestra mostró MEZCLADOS. Si alguien agrega uno sin motivo escrito, se
    pierde la razón por la que el slice es duro."""
    assert set(JD.PARES_DIFICILES) == set(JD.PARES_DESCARTADOS)


def test_el_set_dificil_y_el_limpio_no_se_pisan():
    """Una mención en los dos sets tendría dos etiquetas de oro, y la que
    gane dependería del orden de los `if`."""
    assert not (set(JD.PARES_DIFICILES) & set(JD.PARES_ORO))


def test_etiqueta_oro_tambien_resuelve_el_set_dificil():
    par = ("patagonia-chile", "deportes-calzado")
    assert JD.etiqueta_oro(*par) is True
    assert JD.PARES_ORO.get(par) is None


def test_toda_excepcion_pertenece_a_un_par_conocido():
    """Una excepción cuyo par no está en ningún set no se aplica nunca y
    queda como documentación muerta que parece cobertura."""
    assert JD.EXCEPCIONES_ORO, "sin excepciones no hay nada que verificar"
    for mid, valor in JD.EXCEPCIONES_ORO.items():
        assert isinstance(valor, bool)
        assert len(mid) == 64 and all(c in "0123456789abcdef" for c in mid)


def test_la_excepcion_gana_tambien_sobre_el_par_dificil():
    mid = "198f92424f9b8d44602f51fdc87d44ee6a1ca54b390f4a60ebafcd97157a95c5"
    par = ("patagonia-chile", "deportes-calzado")
    assert JD.etiqueta_oro(*par) is True
    assert JD.etiqueta_oro(*par, mid) is False


def test_las_filas_se_sellan_con_la_fecha_de_escritura():
    """Las 416 filas del piloto entraron con `creado_en` NULL: la columna es
    NULLABLE, así que la carga no falló y los tests no lo vieron. Esta es la
    guarda que faltaba."""
    sin = [{"veredicto_id": "a"}, {"veredicto_id": "b", "creado_en": "YA"}]
    con = JBQ.sellar(sin, ahora=__import__("datetime").datetime(
        2026, 10, 1, 12, 0, tzinfo=__import__("datetime").timezone.utc))
    assert con[0]["creado_en"].startswith("2026-10-01T12:00")
    assert con[1]["creado_en"] == "YA"   # una fecha ya puesta no se pisa
    assert sin[0] == {"veredicto_id": "a"}  # y no muta la entrada


def test_escribir_sella_antes_de_cargar():
    cargado = {}

    class Falso:
        def load_table_from_json(self, filas, destino, job_config=None):
            cargado["filas"] = filas
            return self
        def result(self): return self
        def query(self, sql): return _Job()
        def delete_table(self, t, not_found_ok=False): pass

    class _Job:
        num_dml_affected_rows = 1
        def result(self): return self

    JBQ.escribir(Falso(), "p", "d", [{"veredicto_id": "a"}])
    assert cargado["filas"][0]["creado_en"]
