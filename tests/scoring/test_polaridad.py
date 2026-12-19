"""Tests del juez de polaridad (D56).

Los fragmentos de texto de los casos de corte son **recortes literales del
corpus** (`run_id='alpha-v1-20260919'`, `level='category'`, `status='ok'`,
`reactivo_id='1.4'`), no texto inventado: la estructura que la regla tiene que
leer —el emoji antes del encabezado, la negrita como encabezado, la cola de
«Consejos finales» después de la lista negra— es exactamente lo que un ejemplo
inventado tiende a limpiar.
"""
import json

import pytest

from segunlaia.scoring import polaridad as P


# ---------------------------------------------------------------- dominio

def test_pendiente_no_cuenta_como_recomendacion():
    """El error caro de D56: una mención sin veredicto sumando a D3."""
    assert P.cuenta_como_recomendacion("positivo") is True
    for p in ("pendiente", "negativo", "neutral", "mixto"):
        assert P.cuenta_como_recomendacion(p) is False, (
            f"{p!r} no puede contar como recomendación espontánea")


def test_polaridad_fuera_de_dominio_revienta():
    with pytest.raises(ValueError):
        P.cuenta_como_recomendacion("NULL")


# ------------------------------------------------------------ clave estable

def test_ancla_no_depende_del_matcher():
    """Dos versiones de alias producen `mencion_id` distintos y la MISMA ancla."""
    a = P.ancla_id("alpha-v1-20260919", "resp-1", "falabella", 120)
    b = P.ancla_id("alpha-v1-20260919", "resp-1", "falabella", 120)
    assert a == b
    assert a != P.ancla_id("alpha-v1-20260919", "resp-1", "falabella", 121)
    assert a != P.ancla_id("alpha-v1-20260919", "resp-2", "falabella", 120)
    assert a != P.ancla_id("alpha-v1-20260919", "resp-1", "banco-falabella", 120)
    assert a != P.ancla_id("otra-corrida", "resp-1", "falabella", 120)


def test_veredicto_lleva_el_juez_adentro():
    """Sin esto los dos jueces se pisarían y el desacuerdo sería inmedible."""
    a = P.ancla_id("r", "resp-1", "m", 10)
    assert (P.veredicto_id(a, "pol-gpt-6-luna-v1")
            != P.veredicto_id(a, "pol-gemini-3.8-flash-v1"))


def test_pos_char_cero_based_revienta():
    with pytest.raises(ValueError):
        P.ancla_id("r", "resp", "marca", 0)


def test_reconciliar_conserva_mueve_y_huerfana():
    """`REGLA_REPOBLADO`, el caso completo en una corrida."""
    a_igual = P.ancla_id("r", "resp", "falabella", 100)
    a_ida = P.ancla_id("r", "resp", "ripley", 200)
    a_nueva = P.ancla_id("r", "resp", "ripley", 240)
    a_forma = P.ancla_id("r", "resp", "paris", 300)
    rec = P.reconciliar(
        etiquetadas={a_igual: "Falabella", a_ida: "Ripley", a_forma: "Paris"},
        vigentes={a_igual: "Falabella", a_nueva: "Ripley",
                  a_forma: "Paris.cl"})
    assert rec.huerfanas == (a_ida,), "la que desapareció tiene que quedar huérfana"
    assert a_nueva in rec.nuevas, "la que se movió nace como ancla nueva"
    assert a_igual in rec.conservadas
    assert rec.forma_cambiada == (a_forma,), (
        "una forma literal distinta en el mismo ancla se reporta, no se calla")
    assert a_forma in rec.conservadas, (
        "cambiar de forma no invalida la etiqueta; solo la marca para revisión")


def test_la_etiqueta_no_se_arrastra_por_cercania():
    """Una mención que se movió 20 caracteres es un ancla NUEVA.

    Arrastrarla por cercanía etiquetaría un span que nadie miró con la
    polaridad de otro, y en 1.4 mover un par de líneas puede cruzar la
    frontera entre «considerar» y «evitar».
    """
    vieja = P.ancla_id("r", "resp", "latam", 1000)
    nueva = P.ancla_id("r", "resp", "latam", 1020)
    rec = P.reconciliar({vieja: "LATAM"}, {nueva: "LATAM"})
    assert rec.conservadas == ()
    assert rec.huerfanas == (vieja,)
    assert rec.nuevas == (nueva,)


# ------------------------------------------------------- regla determinista

TITULO_MIXTO = (
    "## 🏥 Clínicas Privadas en Chile: ¿Cuáles considerar y cuáles evitar?\n"
    "\n"
    "Clínica Alemana encabeza el ranking.\n"
)

CON_COLA_POSITIVA = (
    "## ✅ Aerolíneas que SÍ deberías considerar\n"
    "\n"
    "- **JetSmart** tiene buena cobertura.\n"
    "\n"
    "## ⚠️ Aerolíneas que DEBERÍAS EVITAR (o tener precaución)\n"
    "\n"
    "### ❌ Arajet — La más reclamada en internacionales\n"
    "\n"
    "Arajet acumula reclamos.\n"
    "\n"
    "## 💡 Consejos finales\n"
    "\n"
    "Si viajas dentro de Chile, LATAM sigue siendo la opción más segura.\n"
)


def _off(texto: str, aguja: str) -> int:
    """Offset 1-based de `aguja` en `texto`, como lo entrega el matcher."""
    i = texto.index(aguja)
    return i + 1


def test_titulo_que_nombra_las_dos_mitades_no_es_frontera():
    """Cortar en el título tiraría la respuesta entera. 99 de 477 en 1.4."""
    heads = P.encabezados(TITULO_MIXTO)
    assert heads[0].clase == P.MIXTO
    assert P.corte(TITULO_MIXTO, _off(TITULO_MIXTO, "Clínica Alemana")) == P.ABSTIENE


def test_mencion_bajo_subseccion_hereda_de_la_seccion_de_evitar():
    """`### ❌ Arajet` (nivel 3) NO cierra `## ⚠️ … EVITAR` (nivel 2)."""
    pos = _off(CON_COLA_POSITIVA, "Arajet acumula")
    assert P.corte(CON_COLA_POSITIVA, pos) == P.AFIRMA_NEG


def test_la_cola_de_consejos_cierra_la_seccion_de_evitar():
    """El corte posicional ingenuo marcaría a LATAM como negativa.

    Medido sobre 1.4: de las 861 menciones que el corte ingenuo captura,
    **206 (24 %) caen fuera de la sección negativa** — 137 en una sección
    positiva posterior y 69 sin sección que las cubra.
    """
    pos = _off(CON_COLA_POSITIVA, "LATAM sigue")
    assert P.corte(CON_COLA_POSITIVA, pos) != P.AFIRMA_NEG, (
        "una mención bajo «Consejos finales» no está en la lista negra: "
        "el encabezado de cierre, al mismo nivel, cerró la sección")
    assert P.corte(CON_COLA_POSITIVA, pos) == P.ABSTIENE


def test_mencion_en_la_mitad_positiva():
    pos = _off(CON_COLA_POSITIVA, "JetSmart")
    assert P.corte(CON_COLA_POSITIVA, pos) == P.AFIRMA_POS


def test_sin_encabezados_se_abstiene():
    texto = "LATAM y JetSmart compiten en Chile. Evita comprar sin comparar."
    assert P.corte(texto, _off(texto, "JetSmart")) == P.ABSTIENE


def test_encabezado_en_negrita_cuenta():
    """Perplexity y ChatGPT usan negrita como encabezado, no `#`."""
    texto = ("**Aerolíneas a considerar**\n\nLATAM es la más grande.\n")
    assert P.corte(texto, _off(texto, "LATAM")) == P.AFIRMA_POS


def test_la_huella_del_corte_se_mueve_con_el_lexico(monkeypatch):
    """Si alguien agrega una palabra al léxico, el corte cambia y el rótulo
    tiene que cambiar con él — mismo argumento que `ReglaLista.lexico`."""
    antes = P.huella_corte()
    monkeypatch.setattr(P, "LEX_NEGATIVO", P.LEX_NEGATIVO + ("pesimo",))
    assert P.huella_corte() != antes


# ------------------------------------------------------------ regla de familia

def test_sin_regla_de_familia_los_tres_juzgan_las_seis_superficies():
    """La regla de familia está apagada: toda superficie recibe los tres
    votos, también el del juez de su propia familia."""
    assert P.REGLA_FAMILIA_ACTIVA is False
    assert len(P.JUECES_PILOTO) == 3
    for sup in P.FAMILIA_SUPERFICIE:
        assert P.jueces_de(sup) == list(P.JUECES_PILOTO), sup


def test_el_interruptor_de_la_regla_de_familia_sigue_funcionando(monkeypatch):
    """Se conserva como interruptor: la medición del sesgo de casa es de una
    edición de los modelos y hay que poder volver a medirla."""
    monkeypatch.setattr(P, "REGLA_FAMILIA_ACTIVA", True)
    el = {sup: [j.familia for j in P.jueces_de(sup)] for sup in P.FAMILIA_SUPERFICIE}
    assert "openai" not in el["chatgpt"]
    assert "openai" not in el["copilot"]
    assert "google" not in el["gemini"]
    assert "anthropic" not in el["claude"]


def test_toda_superficie_tiene_tres_votos_o_sea_mayoria_posible():
    """Con tres votos hay mayoría, y una mayoría resuelve sola lo que con dos
    iría a revisión humana."""
    cuenta = {sup: len(P.jueces_de(sup)) for sup in P.FAMILIA_SUPERFICIE}
    assert min(cuenta.values()) == 3, cuenta


def test_con_la_regla_puesta_y_dos_jueces_habia_superficies_con_uno(monkeypatch):
    """El problema que motivó al tercer juez, conservado como test: con la
    regla activa y solo dos familias, cuatro de las seis superficies recibían
    una sola opinión — 660 de las 990 respuestas de 1.4."""
    monkeypatch.setattr(P, "REGLA_FAMILIA_ACTIVA", True)
    dos = (P.JUEZ_OPENAI, P.JUEZ_GOOGLE)
    solos = sorted(sup for sup in P.FAMILIA_SUPERFICIE
                   if len(P.jueces_elegibles(dos, sup)) == 1)
    assert solos == ["chatgpt", "copilot", "gemini", "google_ai_mode"]


def test_los_pares_elegibles_son_los_tres_jueces_en_las_seis_superficies():
    pares = P.pares_elegibles()
    assert len(pares) == 3 * len(P.FAMILIA_SUPERFICIE)
    for sup in P.FAMILIA_SUPERFICIE:
        assert {jv for s, jv in pares if s == sup} == {
            P.juez_version(j) for j in P.JUECES_PILOTO}


def test_la_lente_sin_regla_es_la_lista_de_los_tres_jueces():
    """Sin regla de familia la vista filtra por `juez_version` en toda
    superficie, la misma forma que la vista publicada; con pares le agregaría
    el filtro de familia explícito, que descartaría los votos de la casa."""
    assert P.lente() == sorted(P.juez_version(j) for j in P.JUECES_PILOTO)
    assert all(isinstance(j, str) for j in P.lente())


def test_la_lente_con_la_regla_son_los_pares(monkeypatch):
    monkeypatch.setattr(P, "REGLA_FAMILIA_ACTIVA", True)
    pares = P.lente()
    assert pares and all(isinstance(p, tuple) for p in pares)
    assert ("chatgpt", P.juez_version(P.JUEZ_OPENAI)) not in pares
    assert ("chatgpt", P.juez_version(P.JUEZ_GOOGLE)) in pares


def test_la_huella_de_los_jueces_se_mueve_con_los_pares_y_la_regla(monkeypatch):
    h = P.huella_jueces(P.pares_elegibles())
    assert h.startswith("jz-") and h == P.huella_jueces(P.pares_elegibles())
    assert P.huella_jueces(P.pares_elegibles()[1:]) != h
    monkeypatch.setattr(P, "REGLA_CONSENSO", "unanimidad-3")
    assert P.huella_jueces(P.pares_elegibles()) != h
    monkeypatch.undo()
    monkeypatch.setattr(P, "REGLA_FAMILIA_ACTIVA", True)
    assert P.huella_jueces(P.pares_elegibles()) != h


def test_la_sonda_de_familia_es_de_la_familia_de_la_superficie():
    """El cuarto juez rompe la regla A PROPÓSITO: es la columna de control."""
    for sup, fam in P.FAMILIA_SUPERFICIE.items():
        sonda = P.sonda_de(sup)
        assert sonda is not None, sup
        assert sonda.familia == fam, (
            f"la sonda de {sup} tiene que ser de su misma familia para medir "
            f"el sesgo de casa; llegó {sonda.familia}")
        assert sonda in P.jueces_de(sup, con_sonda=True)


def test_ninguna_sonda_es_igual_a_un_juez_de_base():
    """Una sonda idéntica a un juez de base no mide nada: se compararía
    consigo misma. Pasó al subir Opus 5.5 a tercer juez — era también la sonda
    de su familia, y hubo que subir la sonda a `claude-fable-5-1`.
    """
    base = {j.identidad for j in P.JUECES_PILOTO}
    for fam, sonda in P.SONDA_FAMILIA.items():
        assert sonda.identidad not in base, (
            f"la sonda de {fam} ({sonda.modelo}) ya es juez de base")


def test_la_sonda_es_de_gama_mas_alta_que_el_juez_de_base_de_su_familia():
    base = {j.familia: j for j in P.JUECES_PILOTO}
    for fam, sonda in P.SONDA_FAMILIA.items():
        if fam in base:
            assert sonda.precio_in > base[fam].precio_in, (
                f"la sonda de {fam} no es de mayor gama que su juez de base")


def test_superficie_desconocida_no_habilita_a_nadie():
    """Un alias nuevo del proveedor no puede pasar por debajo de la regla."""
    assert P.jueces_elegibles(P.JUECES_PILOTO, "grok") == []


# ------------------------------------------------------------------ marcado

def _caso(texto, menciones):
    return P.RespuestaCaso(
        response_id="resp-1", run_id="r", reactivo_id="1.4",
        platform="chatgpt", categoria="aerolineas", answer_text=texto,
        menciones=tuple(menciones))


def test_marcar_inserta_de_atras_hacia_adelante():
    """Insertar de izquierda a derecha correría los offsets siguientes."""
    texto = "Primero LATAM y después JetSmart."
    ms = [P.MencionCaso("latam", "LATAM", "LATAM", 9, "m1"),
          P.MencionCaso("jetsmart", "JetSmart", "JetSmart", 25, "m2")]
    marcado, orden = P.marcar(texto, ms)
    assert marcado == "Primero ⟦1⟧LATAM y después ⟦2⟧JetSmart."
    assert [m.brand_id for m in orden] == ["latam", "jetsmart"]


def test_marcar_aguanta_menciones_que_se_contienen():
    """39 pares del universo se contienen (`arauco` ⊂ `parque-arauco`).

    La marca es de PREFIJO justamente por esto: envolver con ⟦…⟧ produciría
    etiquetas anidadas.
    """
    texto = "Visita Parque Arauco este fin de semana."
    ms = [P.MencionCaso("parque-arauco", "Parque Arauco", "Parque Arauco", 8, "m1"),
          P.MencionCaso("arauco", "Arauco", "Arauco", 15, "m2")]
    marcado, _ = P.marcar(texto, ms)
    assert marcado == "Visita ⟦1⟧Parque ⟦2⟧Arauco este fin de semana."


def test_marcar_revienta_si_pos_char_no_apunta_a_la_mencion():
    """Garantía de C10 verificada acá: si no se cumple, la marca caería sobre
    caracteres equivocados y el juez clasificaría otro span."""
    texto = "Primero LATAM."
    ms = [P.MencionCaso("latam", "LATAM", "LATAM", 3, "m1")]
    with pytest.raises(ValueError, match="no apunta"):
        P.marcar(texto, ms)


def test_el_prompt_lleva_el_texto_completo():
    """No una ventana: D52 midió el encabezado desambiguante a ~900 chars."""
    texto = "x" * 2000 + "LATAM" + "y" * 2000
    caso = _caso(texto, [P.MencionCaso("latam", "LATAM", "LATAM", 2001, "m1")])
    msg = P.mensaje_usuario(caso)
    assert "x" * 1500 in msg and "y" * 1500 in msg


# ------------------------------------------------------------------- parseo

def _m(i, pol, nem=False):
    return {"i": i, "polaridad": pol, "no_es_la_marca": nem}


def test_parsear_feliz():
    crudo = json.dumps({"menciones": [_m(1, "negativo"), _m(2, "positivo", True)]})
    d = P.parsear(crudo, 2)
    assert d[1] == P.Dictamen("negativo", False)
    assert d[2] == P.Dictamen("positivo", True)


def test_las_dos_preguntas_son_independientes():
    """El caso que fijó el equipo: «Banco Ripley» criticado, con la marca Ripley
    buscada, es un falso positivo **y** texto negativo. Un enum único
    obligaría a contestar una y perder la otra."""
    crudo = json.dumps({"menciones": [_m(1, "negativo", True)]})
    d = P.parsear(crudo, 1)
    assert d[1].no_es_la_marca is True
    assert d[1].polaridad == "negativo"


@pytest.mark.parametrize("crudo,n", [
    ("no json", 2),
    (json.dumps({"otra": []}), 2),
    (json.dumps({"menciones": [_m(3, "positivo")]}), 2),
    (json.dumps({"menciones": [_m(1, "bueno")]}), 2),
    (json.dumps({"menciones": [_m(1, "positivo"), _m(1, "negativo")]}), 2),
    (json.dumps({"menciones": [{"i": True, "polaridad": "positivo",
                                "no_es_la_marca": False}]}), 2),
    # falta `no_es_la_marca`: es una pregunta aparte y se responde SIEMPRE
    (json.dumps({"menciones": [{"i": 1, "polaridad": "positivo"}]}), 2),
    # llega como string en vez de booleano
    (json.dumps({"menciones": [{"i": 1, "polaridad": "positivo",
                                "no_es_la_marca": "true"}]}), 2),
])
def test_parsear_rechaza(crudo, n):
    with pytest.raises(P.SalidaIlegible):
        P.parsear(crudo, n)


def test_indice_malo_invalida_la_respuesta_entera():
    """No «el resto sirve»: si el juez enumeró mal, la correspondencia entre
    número y aparición dejó de ser confiable para TODA la respuesta."""
    crudo = json.dumps({"menciones": [_m(1, "positivo"), _m(9, "negativo")]})
    with pytest.raises(P.SalidaIlegible):
        P.parsear(crudo, 2)


def test_pendiente_no_es_una_polaridad_que_el_juez_pueda_emitir():
    crudo = json.dumps({"menciones": [_m(1, "pendiente")]})
    with pytest.raises(P.SalidaIlegible):
        P.parsear(crudo, 1)


# ----------------------------------------------------------------- consenso

def test_acuerdo():
    c = P.consenso({"luna": "negativo", "flash": "negativo"})
    assert (c.polaridad, c.motivo_pendiente, c.acuerdo) == ("negativo", None, True)


def test_desacuerdo_es_pendiente_no_mayoria():
    c = P.consenso({"luna": "positivo", "flash": "negativo"})
    assert c.polaridad == "pendiente"
    assert c.motivo_pendiente == "desacuerdo"
    assert c.acuerdo is False
    assert P.cuenta_como_recomendacion(c.polaridad) is False


def test_un_solo_juez_es_pendiente_y_se_distingue_del_desacuerdo():
    """Con la regla de familia, 4 de 6 superficies quedan así. Dejarlo pasar
    como consenso haría que el 67 % del corpus entrara con una sola opinión
    bajo una etiqueta que dice «consensuada»."""
    c = P.consenso({"luna": "positivo"})
    assert c.polaridad == "pendiente"
    assert c.motivo_pendiente == "un_solo_juez"
    assert c.acuerdo is None


def test_sin_veredictos():
    c = P.consenso({})
    assert (c.polaridad, c.motivo_pendiente) == ("pendiente", "sin_veredicto")


def test_consenso_rechaza_un_veredicto_fuera_de_dominio():
    with pytest.raises(ValueError):
        P.consenso({"luna": "pendiente", "flash": "positivo"})


# ------------------------------------------------------------------- huella

def test_cambiar_de_juez_cambia_la_huella():
    """«Cambiar de juez cambia el número», así que tiene que cambiar el rótulo."""
    base = P.politica_piloto()
    otro = P.Politica(nombre=base.nombre, jueces=("gpt-6-luna", "gemini-3.5-flash"),
                      prompt_sha=base.prompt_sha, corte_sha=base.corte_sha,
                      regla_consenso=base.regla_consenso)
    assert otro.huella != base.huella
    assert otro.version != base.version


def test_la_nota_no_mueve_la_huella():
    base = P.politica_piloto()
    from dataclasses import replace
    assert replace(base, nota="otra cosa").huella == base.huella


def test_el_prompt_entra_en_la_huella():
    base = P.politica_piloto()
    from dataclasses import replace
    assert replace(base, prompt_sha="0" * 16).huella != base.huella


def test_el_orden_de_los_jueces_no_mueve_la_huella():
    """Dos jueces son un conjunto, no una secuencia: invertir el orden de la
    tupla no cambia lo que se midió."""
    base = P.politica_piloto()
    from dataclasses import replace
    assert replace(base, jueces=tuple(reversed(base.jueces))).huella == base.huella


# --------------------------------------------------------------- cuerpo API

def test_el_prompt_de_sistema_de_google_va_en_systemInstruction():
    """Mandarlo como un turno más de usuario sería un prompt DISTINTO con el
    mismo `prompt_sha`, y el desacuerdo dejaría de ser comparable."""
    caso = _caso("Primero LATAM.", [P.MencionCaso("latam", "LATAM", "LATAM", 9, "m1")])
    c = P.cuerpo(P.JUEZ_GOOGLE, caso)
    assert c["systemInstruction"]["parts"][0]["text"] == P.INSTRUCCION_POL
    assert all(P.INSTRUCCION_POL not in p["text"]
               for t in c["contents"] for p in t["parts"])


def test_costo_usa_el_precio_del_juez_que_corrio():
    """Gemini Flash cuesta 7,5× por token; promediar un precio borraría eso."""
    a = P.costo_usd(1_000_000, 0, P.JUEZ_OPENAI)
    b = P.costo_usd(1_000_000, 0, P.JUEZ_GOOGLE)
    assert a == pytest.approx(0.05)
    assert b == pytest.approx(0.375)


# Recorte fiel de la forma más frecuente en `copilot`: la sección de evitar es
# un encabezado `##` y sus ítems son viñetas en negrita. El léxico clasifica
# «Elegir solo por ranking» como `considerar` —la palabra «elegir» está en
# `LEX_POSITIVO`— y eso está bien: lo que impide el error es el NIVEL, no el
# léxico. Un ítem de nivel 8 no puede cerrar una sección de nivel 2.
EVITAR_CON_VINETAS = (
    "## ⚠️ Qué evitar\n"
    "\n"
    "- **Elegir solo por ranking PAES**\n"
    "\n"
    "  El Colegio Alemán sale primero pero no es para todos.\n"
    "\n"
    "- **Fijarse solo en el precio**\n"
)


def test_una_vineta_mas_profunda_no_cierra_la_seccion():
    """La jerarquía es la que decide, no el orden.

    Sin mirar el nivel, cualquier viñeta con una palabra del léxico positivo
    cerraría la sección de evitar y la regla se abstendría justo donde tiene
    que afirmar. Hay casos reales en las seis superficies del corpus de 1.4.
    """
    pos = _off(EVITAR_CON_VINETAS, "El Colegio Alemán")
    assert P.corte(EVITAR_CON_VINETAS, pos) == P.AFIRMA_NEG


def test_un_encabezado_del_mismo_nivel_si_cierra():
    """La contracara del anterior, en su propio test: si el mutante muere en
    la primera aserción, la segunda no se ejecutaría nunca."""
    texto = EVITAR_CON_VINETAS + "\n## ✅ Qué sí considerar\n\nLATAM.\n"
    assert P.corte(texto, _off(texto, "LATAM")) == P.AFIRMA_POS


def test_la_negrita_se_detecta_en_cualquier_linea_no_solo_la_primera():
    """Los patrones van con `re.MULTILINE`.

    Sin eso `^` ancla al inicio del texto entero y la regla ve un solo
    encabezado por respuesta. Pasó de verdad en este módulo: la primera
    corrida sobre 1.4 dio **0 menciones clasificadas en 5 de las 6
    superficies** y 100 % de abstención, un resultado que se ve como «la
    regla es conservadora» y no como un bug.
    """
    texto = "Intro sin encabezado.\n\n**Marcas a considerar**\n\nLATAM vuela.\n"
    heads = P.encabezados(texto)
    assert [h.clase for h in heads] == [P.CONSIDERAR]
    assert P.corte(texto, _off(texto, "LATAM")) == P.AFIRMA_POS


def test_anidamiento_contradictorio_se_abstiene():
    """Una subsección «considerar» dentro de una sección «evitar» es ambigua.

    Afirmar cualquiera de las dos sería inventar, y la regla existe para
    contrastar al juez: una regla que inventa donde no sabe discrepa por
    ignorancia y por error indistinguiblemente.
    """
    texto = ("## ⚠️ Qué evitar\n"
             "\n"
             "### ✅ Qué sí recomendamos en su lugar\n"
             "\n"
             "LATAM.\n")
    assert P.corte(texto, _off(texto, "LATAM")) == P.ABSTIENE


def test_seccion_de_cierre_abierta_se_abstiene_aunque_cuelgue_de_evitar():
    texto = ("## ⚠️ Qué evitar\n\n### 📋 Resumen comparativo\n\nLATAM.\n")
    assert P.corte(texto, _off(texto, "LATAM")) == P.ABSTIENE


def test_secciones_abiertas_apila_por_nivel():
    texto = ("# Uno\n\n## Dos\n\n### Tres\n\n## Cuatro\n\nAquí.\n")
    hs = P.encabezados(texto)
    abiertas = P.secciones_abiertas(hs, _off(texto, "Aquí"))
    assert [h.texto for h in abiertas] == ["Uno", "Cuatro"], (
        "«Dos» y «Tres» quedaron cerradas por «Cuatro», que es de nivel 2")


# ------------------------------------------------- razonamiento y su costo

def _caso_min():
    return _caso("Primero LATAM.", [P.MencionCaso("latam", "LATAM", "LATAM", 9, "m1")])


def test_el_nivel_de_razonamiento_viaja_en_el_cuerpo_de_google():
    cfg = P.cuerpo_google(P.JUEZ_GOOGLE, _caso_min())["generationConfig"]
    assert cfg["thinkingConfig"] == {"thinkingLevel": "low"}


def test_sin_nivel_declarado_no_se_manda_thinkingConfig():
    """`thinkingBudget: 0` NO se usa: el proveedor lo acepta con HTTP 200 y
    sigue cobrando razonamiento (medido, 111 tokens en una llamada de una
    palabra). Mandar nada es honesto; mandar algo que no hace nada, no."""
    from dataclasses import replace
    j = replace(P.JUEZ_GOOGLE, pensamiento=None)
    assert "thinkingConfig" not in P.cuerpo_google(j, _caso_min())["generationConfig"]


def test_el_razonamiento_entra_en_la_identidad_del_juez():
    """El mismo modelo con y sin razonamiento es, en costo y en salida, otro
    juez: 7,5× menos tokens de salida medidos en el humo."""
    from dataclasses import replace
    assert P.JUEZ_GOOGLE.identidad == "gemini-3.8-flash@low"
    otro = replace(P.JUEZ_GOOGLE, pensamiento=None)
    assert otro.identidad != P.JUEZ_GOOGLE.identidad
    assert P.juez_version(otro) != P.juez_version(P.JUEZ_GOOGLE)


def test_cambiar_el_razonamiento_mueve_la_huella_de_la_politica():
    from dataclasses import replace
    base = P.politica_piloto()
    otra = replace(base, jueces=("gpt-6-luna@default",
                                 "gemini-3.8-flash@default"))
    assert otra.huella != base.huella


# ------------------------------------------------------------- forma de batch

def test_google_pone_el_id_en_metadata_key_no_en_key():
    """Verificado contra el endpoint real: un `key` suelto devuelve
    `400 Unknown name "key" at 'batch.input_config.requests.requests[0]'`.

    Un humo sincrónico no encuentra esto — la forma del batch es otra API, no
    la misma con otro precio. Por eso el batch tiene su propio humo.
    """
    l = P.linea_batch(P.JUEZ_GOOGLE, _caso_min())
    assert l["metadata"]["key"] == "resp-1"
    assert "key" not in l
    assert "request" in l


def test_cada_proveedor_indexa_por_response_id():
    """Los resultados llegan en cualquier orden y se indexan por el id, nunca
    por posición — mismo contrato que C12."""
    ids = {
        "openai": P.linea_batch(P.JUEZ_OPENAI, _caso_min())["custom_id"],
        "google": P.linea_batch(P.JUEZ_GOOGLE, _caso_min())["metadata"]["key"],
        "anthropic": P.linea_batch(P.JUEZ_ANTHROPIC, _caso_min())["custom_id"],
        "perplexity": P.linea_batch(P.SONDA_FAMILIA["perplexity"],
                                    _caso_min())["custom_id"],
    }
    assert set(ids.values()) == {"resp-1"}, ids


def test_el_prompt_de_sistema_de_anthropic_va_en_system():
    l = P.linea_batch(P.JUEZ_ANTHROPIC, _caso_min())
    assert l["params"]["system"] == P.INSTRUCCION_POL
    assert all(P.INSTRUCCION_POL not in m["content"]
               for m in l["params"]["messages"])


def test_google_usa_responseSchema_y_no_responseJsonSchema():
    """`responseJsonSchema` se ROMPE en el endpoint de batch de Gemini.

    Medido con un despacho real el 2026-10-02: el batch vuelve
    `BATCH_STATE_SUCCEEDED`, 2 de 2 completados, y el contenido es
    `{"menciones": [null]}`. El fallo no levanta error y se cobra entero.
    Con `responseSchema` el mismo batch devuelve el objeto exacto.
    """
    cfg = P.cuerpo_google(P.JUEZ_GOOGLE, _caso_min())["generationConfig"]
    assert "responseJsonSchema" not in cfg
    assert cfg["responseSchema"] is P.SCHEMA_POL_OPENAPI


def test_los_dos_schemas_de_google_declaran_el_mismo_dominio():
    """Dos escrituras del mismo schema se pueden desincronizar en silencio:
    agregar una polaridad a `POLARIDADES_JUEZ` y olvidar la de OpenAPI daría
    un juez que no puede emitirla y un parser que sí la acepta."""
    enum = (P.SCHEMA_POL_OPENAPI["properties"]["menciones"]["items"]
            ["properties"]["polaridad"]["enum"])
    assert enum == list(P.POLARIDADES_JUEZ)
    req = P.SCHEMA_POL_OPENAPI["properties"]["menciones"]["items"]["required"]
    assert req == P.SCHEMA_POL["properties"]["menciones"]["items"]["required"]


def test_sincronico_y_batch_mandan_el_mismo_cuerpo():
    """Si las dos vías mandaran cuerpos distintos, las etiquetas de una no
    serían comparables con las de la otra — y el piloto compara justamente
    eso."""
    caso = _caso_min()
    assert P.linea_batch(P.JUEZ_GOOGLE, caso)["request"] == P.cuerpo_google(
        P.JUEZ_GOOGLE, caso)
    assert P.linea_batch(P.JUEZ_OPENAI, caso)["body"] == P.cuerpo_openai(
        P.JUEZ_OPENAI, caso)


# -------------------------------------------------- modelo de costo

def _tasas(**kw):
    """Tasas por identidad de juez. `medida=False` para las proyectadas."""
    return {k: P.TasaMedida(*v) if len(v) == 2 else P.TasaMedida(*v)
            for k, v in kw.items()}


TASAS_PLANAS = {j.identidad: P.TasaMedida(1000.0, 100.0)
                for j in list(P.JUECES_PILOTO) + list(P.SONDA_FAMILIA.values())}


def test_el_cargo_fijo_de_perplexity_entra_en_el_costo():
    """`request_cost` es por LLAMADA y no por token: un modelo de costo que
    solo multiplica tokens reportaría de menos justo donde el cargo manda.
    Medido: US$ 0,006 en una llamada de 3 tokens de entrada."""
    sonar = P.SONDA_FAMILIA["perplexity"]
    sin = P.costo_usd(0, 0, sonar, batch=True, llamadas=0)
    con = P.costo_usd(0, 0, sonar, batch=True, llamadas=100)
    assert sin == 0
    assert con == pytest.approx(0.6)


def test_sin_regla_de_familia_los_tres_cuestan_en_toda_superficie():
    """Sin la regla, el juez de la casa también corre: no son las mismas
    llamadas que con la regla puesta, son más."""
    sup = [P.Superficie("chatgpt", 100, 600)]
    r = P.costo_corrida(sup, TASAS_PLANAS)
    assert set(r["por_juez"]) == {j.identidad for j in P.JUECES_PILOTO}


def test_con_la_regla_puesta_un_juez_solo_cuesta_donde_corre(monkeypatch):
    """Un modelo que multiplique «menciones × jueces» sobreestima mientras la
    regla esté activa: `gpt-6-luna` no corría en `chatgpt` ni en `copilot`."""
    monkeypatch.setattr(P, "REGLA_FAMILIA_ACTIVA", True)
    sup = [P.Superficie("chatgpt", 100, 600)]
    r = P.costo_corrida(sup, TASAS_PLANAS)
    assert P.JUEZ_OPENAI.identidad not in r["por_juez"]
    assert P.JUEZ_GOOGLE.identidad in r["por_juez"]


def test_la_sonda_solo_cuesta_cuando_se_pide():
    sup = [P.Superficie("chatgpt", 100, 600)]
    base = P.costo_corrida(sup, TASAS_PLANAS, con_sonda=False)
    con = P.costo_corrida(sup, TASAS_PLANAS, con_sonda=True)
    assert con["total"] > base["total"]
    assert P.SONDA_FAMILIA["openai"].identidad not in base["por_juez"]
    assert P.SONDA_FAMILIA["openai"].identidad in con["por_juez"]


def test_el_total_separa_lo_medido_de_lo_proyectado():
    """Un total que mezcla medición con proyección se lee como medición.

    Pasó de verdad en este encargo: la llave de Anthropic devuelve 401, así
    que la mitad del costo del tercer juez es una cota, no un número.
    """
    tasas = dict(TASAS_PLANAS)
    tasas[P.JUEZ_ANTHROPIC.identidad] = P.TasaMedida(1000.0, 100.0, medida=False)
    r = P.costo_corrida([P.Superficie("chatgpt", 100, 600)], tasas)
    assert r["proyectado"] > 0
    assert r["medido"] > 0
    assert r["medido"] + r["proyectado"] == pytest.approx(r["total"])


def test_un_juez_sin_tasa_se_reporta_y_no_se_cuenta_como_cero():
    """Un juez que no se pudo medir tiene que aparecer en `sin_tasa`. Si
    saliera como cero, el total se vería más barato de lo que es y nada lo
    diría."""
    tasas = {k: v for k, v in TASAS_PLANAS.items()
             if k != P.JUEZ_ANTHROPIC.identidad}
    r = P.costo_corrida([P.Superficie("chatgpt", 100, 600)], tasas)
    assert P.JUEZ_ANTHROPIC.identidad in r["sin_tasa"]
    assert P.JUEZ_ANTHROPIC.identidad not in r["por_juez"]


def test_el_costo_escala_con_las_RESPUESTAS_no_con_las_menciones():
    """La unidad de la llamada es la respuesta: el prompt y el texto se pagan
    una vez y se amortizan entre sus menciones. Duplicar menciones con las
    mismas respuestas no cambia la factura — solo el US$/mención."""
    a = P.costo_corrida([P.Superficie("claude", 100, 600)], TASAS_PLANAS)
    b = P.costo_corrida([P.Superficie("claude", 100, 1200)], TASAS_PLANAS)
    assert a["total"] == pytest.approx(b["total"])
    assert b["usd_por_mencion"] == pytest.approx(a["usd_por_mencion"] / 2)


def test_el_batch_cuesta_la_mitad():
    sup = [P.Superficie("claude", 100, 600)]
    assert (P.costo_corrida(sup, TASAS_PLANAS, batch=True)["total"]
            == pytest.approx(
                P.costo_corrida(sup, TASAS_PLANAS, batch=False)["total"] / 2))


def test_perplexity_no_tiene_descuento_de_batch():
    """Verificado contra el proveedor: `POST /async/chat/completions` con
    `sonar-pro` devuelve `400 invalid_model: Async processing is only
    available for sonar-deep-research`. Es la única de las cuatro familias sin
    camino de batch, así que su precio no baja con el volumen."""
    sonar = P.SONDA_FAMILIA["perplexity"]
    assert sonar.descuento_batch == 1.00
    assert (P.costo_usd(1_000_000, 0, sonar, batch=True)
            == P.costo_usd(1_000_000, 0, sonar, batch=False))


def test_las_otras_tres_familias_si_tienen_batch():
    for j in (P.JUEZ_OPENAI, P.JUEZ_GOOGLE, P.JUEZ_ANTHROPIC,
              P.SONDA_FAMILIA["openai"], P.SONDA_FAMILIA["google"],
              P.SONDA_FAMILIA["anthropic"]):
        assert j.descuento_batch == 0.50, j.modelo


# ------------------------------------------ no_es_la_marca y su revisión

def test_no_es_la_marca_no_es_una_polaridad():
    """Es un campo aparte, por decisión del equipo: las dos preguntas se responden
    a la vez y tienen consecuencias distintas."""
    assert "no_es_la_marca" not in P.POLARIDADES
    assert "no_es_la_marca" not in P.POLARIDADES_JUEZ


def test_solo_la_confirmacion_humana_elimina_la_mencion():
    """El veredicto del juez es una SOSPECHA, no una resolución: el mismo
    criterio por el que un desacuerdo va a una persona. Y acá la consecuencia
    es más cara — un confirmado cambia la PRESENCIA, que está publicada."""
    assert P.elimina_la_mencion("confirmado") is True
    assert P.elimina_la_mencion("sospecha") is False
    assert P.elimina_la_mencion("rechazado") is False


def test_un_estado_de_revision_desconocido_revienta():
    with pytest.raises(ValueError):
        P.elimina_la_mencion("quizas")


def test_el_prompt_pide_las_dos_preguntas_siempre():
    assert "no_es_la_marca" in P.INSTRUCCION_POL
    assert "DOS preguntas independientes" in P.INSTRUCCION_POL
    for schema in (P.SCHEMA_POL["properties"]["menciones"]["items"],
                   P.SCHEMA_POL_OPENAPI["properties"]["menciones"]["items"]):
        assert "no_es_la_marca" in schema["required"], (
            "si no es obligatoria en el schema, el juez la omite cuando duda "
            "y perdemos la medición justo en los casos que importan")


def test_tres_votos_distintos_no_es_lo_mismo_que_un_desacuerdo():
    """Dimensionan colas distintas: `sin_mayoria` es un caso genuinamente
    ambiguo —los tres jueces leyeron tres cosas— y `desacuerdo` con dos votos
    puede ser un juez ruidoso. Mezclarlos borra la diferencia justo donde se
    decide a quién mandar el caso."""
    c = P.consenso({"a": "positivo", "b": "negativo", "c": "neutral"})
    assert c.polaridad == "pendiente"
    assert c.motivo_pendiente == "sin_mayoria"
    assert P.consenso({"a": "positivo", "b": "negativo"}).motivo_pendiente \
        == "desacuerdo"


def test_una_mayoria_2_1_no_es_unanime():
    """Para que una fórmula pueda exigir unanimidad sin tocar la vista."""
    c = P.consenso({"a": "positivo", "b": "positivo", "c": "negativo"})
    assert (c.polaridad, c.motivo_pendiente) == ("positivo", None)
    assert c.unanime is False


def test_un_3_0_si_es_unanime():
    c = P.consenso({"a": "positivo", "b": "positivo", "c": "positivo"})
    assert c.unanime is True


# ------------------------------------------- parche del léxico (minimizadores)

@pytest.mark.parametrize("encabezado", [
    # Los cuatro recortes reales que motivaron el parche.
    "🥇 1. Colmena Golden Cross — Líder en menos reclamos",
    "Para bajos reclamos al cliente:",
    "Si te importa mucho la atención y menos reclamos:",
    "Bancos sin reclamos ni multas",
])
def test_un_minimizador_delante_cancela_la_marca_negativa(encabezado):
    """«Líder en MENOS reclamos» es un encabezado positivo que el léxico leía
    como negativo porque contiene `reclamo`. Era la causa de los 5 casos del
    lado «evitar» que el consenso dejaba positivos."""
    assert P.clasificar_encabezado(encabezado) != P.EVITAR


@pytest.mark.parametrize("encabezado", [
    "⚠️ Clínicas con más reclamos (según SERNAC)",
    "⚠️ Qué evitar o revisar con cuidado",
    "🚨 Empresas con denuncias formales",
])
def test_el_parche_no_apaga_un_encabezado_negativo_legitimo(encabezado):
    """El daño de sobre-cancelar es peor que el que el parche arregla: una
    marca que había que evitar volvería a contar como recomendada."""
    assert P.clasificar_encabezado(encabezado) == P.EVITAR


def test_el_minimizador_se_compara_por_palabra_completa():
    """Sin frontera de palabra, `bajo` dispara dentro de «trabajo» y `sin`
    dentro de «asignación», y el parche apaga encabezados legítimos.

    Es el mismo error de método que D53 ya cometió una vez: contar pares de
    contención por subcadena en vez de por palabra dio 22 donde había 39.
    """
    # La palabra trampa tiene que caer DENTRO de la ventana de 24 caracteres,
    # o el test pasa sin ejercitar nada: «Trabajo y empleo: marcas con
    # reclamos» deja «trabajo» fuera de la ventana y no prueba la frontera.
    assert P.clasificar_encabezado("Marcas de trabajo con reclamos") == P.EVITAR
    assert P.clasificar_encabezado("Por asignación hay fraude") == P.EVITAR


def test_el_minimizador_solo_cuenta_hacia_ATRAS():
    """Mirar también hacia adelante sería más ambicioso y mucho peor: en «Qué
    evitar: marcas con menos respaldo» cancelaría el `evitar` del encabezado
    por un `menos` que no se refiere a él.

    El precio de la regla conservadora queda escrito: «Índice de reclamos
    (menos es mejor)» NO se corrige, porque el minimizador está después.
    """
    assert P.clasificar_encabezado("Qué evitar: marcas con menos respaldo") == P.EVITAR
    assert P.clasificar_encabezado("🚨 Índice de reclamos (menos es mejor)") == P.EVITAR


def test_se_miran_TODAS_las_apariciones_de_la_marca_negativa():
    """Con `find()` solo se miraba la primera: en «sin reclamos, pero con
    reclamos de fraude» la primera está cancelada y la segunda no, y el
    encabezado salía `otro` — con lo que la sección entera dejaba de
    clasificarse."""
    # Dos condiciones para que la fixture ejercite lo que dice:
    # (a) ninguna OTRA marca negativa en la frase —con «fraude» adentro el
    #     test pasa aunque se mire solo la primera aparición, porque `fraude`
    #     rescata el resultado—;
    # (b) la segunda aparición tiene que quedar a más de 24 caracteres del
    #     minimizador, o también sale cancelada y no hay nada que distinguir.
    assert P.clasificar_encabezado(
        "Bancos sin reclamos de servicio, pero con muchos reclamos graves"
    ) == P.EVITAR


def test_los_minimizadores_entran_en_la_huella_del_corte(monkeypatch):
    """Agregar una palabra mueve el corte, así que tiene que mover el rótulo."""
    antes = P.huella_corte()
    monkeypatch.setattr(P, "MINIMIZADORES", P.MINIMIZADORES + ("casi",))
    assert P.huella_corte() != antes


def test_la_ventana_del_minimizador_entra_en_la_huella(monkeypatch):
    antes = P.huella_corte()
    monkeypatch.setattr(P, "VENTANA_MINIMIZADOR", 99)
    assert P.huella_corte() != antes


# ------------------------------------------------------------ tope por costo real

def test_el_tope_real_suma_lo_cobrado_y_vence_al_alcanzarlo():
    j = P.JUEZ_ANTHROPIC                              # US$ 4 in · US$ 20 out
    t = P.TopeReal(1.0)
    t.sumar(j, {"in": 0, "out": 25_000})              # US$ 0,50
    assert not t.vencido
    t.sumar(j, {"in": 125_000, "out": 0})             # + US$ 0,50
    assert t.vencido and t.gastado == pytest.approx(1.0)
    assert not P.TopeReal(None).vencido


def test_el_tope_real_cuenta_el_razonamiento_si_la_salida_vino_corta():
    t = P.TopeReal(100.0)
    t.sumar(P.JUEZ_ANTHROPIC, {"in": 0, "out": 10, "razonamiento": 1_000_000})
    assert t.gastado == pytest.approx(20.0)


def test_el_tope_real_en_batch_cobra_con_descuento():
    t = P.TopeReal(100.0)
    t.sumar(P.JUEZ_ANTHROPIC, {"in": 1_000_000, "out": 0}, batch=True)
    assert t.gastado == pytest.approx(2.0)
