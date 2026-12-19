"""Tests del matcher determinista de menciones (C10).

Sin llamadas a servicios de pago: el universo sale de `data/brands.alpha.yaml`
y los textos, de fixtures grabados o de literales escritos acá.
"""
from __future__ import annotations

import pytest

from segunlaia.config import DATA_DIR, Brand, load_alpha_brands
from segunlaia.scoring.menciones import (
    CONFIGS, MATCHER_VERSION, ConfigMatcher, MatcherAlias, asignar_orden,
    config_de_version, enmascarar_urls, es_alias_numerico, exige_mayuscula,
    mencion_id, normalizar, normalizar_con_mapa, plegar, plegar_acentos,
    rotulo_de_version, universo_de_version, version_de_config,
)
from segunlaia.universo_version import huella_universo


@pytest.fixture(scope="module")
def universo() -> list[Brand]:
    return load_alpha_brands(DATA_DIR / "brands.alpha.yaml")


@pytest.fixture(scope="module")
def matcher(universo) -> MatcherAlias:
    return MatcherAlias(universo, "alias-v4")


def marca(brand_id="x", name="X", aliases=(), riesgo="bajo") -> Brand:
    return Brand(brand_id=brand_id, name=name, aliases=list(aliases),
                 category_id="c", segmento="B2C", riesgo_matching=riesgo)


# --------------------------------------------------------------------------
# La propiedad que sostiene el contrato: la normalización preserva el largo
# --------------------------------------------------------------------------

class TestNormalizacionPreservaLargo:
    """`pos_char` sirve como offset sobre `answer_text` SOLO si esto se cumple.
    Es contrato (C10 §"Texto normalizado"), no un detalle de implementación."""

    @pytest.mark.parametrize("texto", [
        "Colún y Watt's",
        "Itaú Chile, BancoEstado y BICE",
        "Ñuñoa · añejo · ÁÉÍÓÚ · üÜ",
        "Visita https://sitiospublicos.bancochile.cl/nuestro-banco/es ahora",
        "www.falabella.com y latercera.com/negocios",
        "",
        "sin nada raro",
    ])
    def test_largo_identico(self, texto):
        assert len(normalizar(texto)) == len(texto)
        assert len(plegar_acentos(texto)) == len(texto)
        assert len(enmascarar_urls(texto)) == len(texto)

    def test_pos_char_recorta_la_evidencia_del_texto_crudo(self, matcher):
        crudo = "Según el informe, Itaú Chile y BancoEstado lideran el ranking."
        for m in matcher.menciones("r", "run", crudo):
            recorte = crudo[m.pos_char - 1:m.pos_char - 1 + len(m.mencion)]
            assert recorte == m.mencion

    def test_mencion_conserva_la_caja_original(self, matcher):
        ms = matcher.menciones("r", "run", "BANCOESTADO y bancoestado no son iguales")
        assert ms[0].mencion == "BANCOESTADO"


class TestPlegadoDeAcentos:
    def test_pliega_tildes_y_ene(self):
        assert plegar_acentos("Colún Ñuñoa Itaú") == "Colun Nunoa Itau"

    def test_matchea_con_y_sin_tilde(self, matcher):
        con = matcher.menciones("r", "run", "Itaú Chile es un banco")
        sin = matcher.menciones("r", "run", "Itau Chile es un banco")
        assert [m.brand_id for m in con] == [m.brand_id for m in sin] == ["itau-chile"]


class TestEnmascaradoDeUrls:
    def test_un_dominio_no_es_una_mencion(self, matcher):
        """El caso real medido: 2,10 % de los matches vivían solo en una URL."""
        solo_url = "Fuente: ([sitiospublicos.bancochile.cl](https://sitiospublicos.bancochile.cl/x))"
        assert matcher.menciones("r", "run", solo_url) == []

    def test_la_prosa_sobrevive_al_enmascarado(self, matcher):
        texto = "Banco de Chile lidera (https://sitiospublicos.bancochile.cl/x)."
        ms = matcher.menciones("r", "run", texto)
        assert [m.brand_id for m in ms] == ["banco-de-chile"]
        assert ms[0].veces == 1, "la ocurrencia dentro de la URL no se cuenta"

    def test_enmascara_con_espacios_no_borra(self):
        t = "ver https://x.cl fin"
        assert enmascarar_urls(t) == "ver              fin"


# --------------------------------------------------------------------------
# Límites de palabra
# --------------------------------------------------------------------------

class TestLimitesDePalabra:
    def test_metro_no_matchea_metropolitana(self, matcher):
        ms = matcher.menciones("r", "run", "La region metropolitana crece.")
        assert "metro-santiago" not in {m.brand_id for m in ms}

    def test_metro_si_matchea_solo(self, matcher):
        ms = matcher.menciones("r", "run", "El Metro funciona bien.")
        assert "metro-santiago" in {m.brand_id for m in ms}

    @pytest.mark.parametrize("texto,esperado", [
        ("Bci lidera", True),
        ("Bcial no existe", False),
        ("xBci tampoco", False),
        ("(Bci)", True),
        ("Bci, Santander", True),
    ])
    def test_guardas_a_ambos_lados(self, texto, esperado):
        m = MatcherAlias([marca("bci", "Bci")], "alias-v4")
        assert bool(m.menciones("r", "run", texto)) is esperado

    def test_variante_terminada_en_punto(self):
        """`Banco de Chile S.A.` no puede exigir letra después del punto final."""
        m = MatcherAlias([marca("bdc", "Banco de Chile", ["Banco de Chile S.A."])], "alias-v4")
        ms = m.menciones("r", "run", "Emisor: Banco de Chile S.A. Fin.")
        assert ms[0].mencion == "Banco de Chile S.A."

    def test_variante_mas_larga_gana(self):
        m = MatcherAlias([marca("ca", "Clínica Alemana de Santiago", ["Alemana"])], "alias-v4")
        ms = m.menciones("r", "run", "La Clínica Alemana de Santiago informó")
        assert ms[0].mencion == "Clínica Alemana de Santiago"


# --------------------------------------------------------------------------
# R1 / R2 — nombres ambiguos
# --------------------------------------------------------------------------

class TestR1Mayuscula:
    def test_palabra_comun_en_minuscula_no_cuenta(self, matcher):
        ms = matcher.menciones("r", "run", "el banco es líder en su mercado")
        assert "lider" not in {m.brand_id for m in ms}

    def test_la_marca_en_mayuscula_si_cuenta(self, matcher):
        ms = matcher.menciones("r", "run", "Líder y Jumbo compiten")
        assert "lider" in {m.brand_id for m in ms}

    def test_alias_de_dos_palabras_tambien_esta_cubierto(self, matcher):
        """`la red metropolitana` no es La Red. R1 no se limita a un token."""
        ms = matcher.menciones("r", "run", "opera la red metropolitana de buses")
        assert "la-red" not in {m.brand_id for m in ms}

    def test_islower_y_no_isupper_para_nombres_que_empiezan_con_digito(self, matcher):
        """`"2".isupper()` es False. Con `isupper()` la regla mataba las 10
        menciones legítimas de `24 Horas` y las 12 de `18 de Septiembre`."""
        ms = matcher.menciones("r", "run", "su noticiero insignia es 24 Horas")
        assert "24-horas" in {m.brand_id for m in ms}

    def test_excepcion_por_grafia_canonica_minuscula(self, matcher):
        """`abc` se escribe así de verdad — es la única baja legítima que la
        regla produjo en la revisión una-por-una, y por eso existe la excepción."""
        ms = matcher.menciones("r", "run", "abc (anteriormente La Polar y Abcdin)")
        assert "abc" in {m.brand_id for m in ms}

    def test_no_aplica_a_riesgo_bajo(self):
        m = MatcherAlias([marca("x", "Sodimac", riesgo="bajo")], "alias-v4")
        assert m.menciones("r", "run", "compré en sodimac ayer")

    def test_exige_mayuscula_es_puro(self):
        alto = marca(riesgo="alto")
        assert exige_mayuscula(alto, "Líder") is True
        assert exige_mayuscula(alto, "abc") is False
        assert exige_mayuscula(marca(riesgo="medio"), "Líder") is False


class TestR2AliasNumerico:
    def test_trece_no_matchea_porcentajes_ni_fechas(self, matcher):
        ms = matcher.menciones("r", "run", "creció 13 % el 13 de agosto")
        assert "canal-13" not in {m.brand_id for m in ms}

    def test_pero_canal_13_si(self, matcher):
        ms = matcher.menciones("r", "run", "Canal 13 lidera el rating")
        assert "canal-13" in {m.brand_id for m in ms}

    def test_predicado_puro(self):
        assert es_alias_numerico("13") is True
        assert es_alias_numerico("24 Horas") is False
        assert es_alias_numerico("Canal 13") is False

    def test_se_pueden_apagar_las_reglas(self, universo):
        crudo = MatcherAlias(universo, config=ConfigMatcher(
            aplicar_r1=False, aplicar_r2=False))
        ms = crudo.menciones("r", "run", "creció 13 % y es líder del mercado")
        ids = {m.brand_id for m in ms}
        assert "canal-13" in ids and "lider" in ids

    def test_apagarlas_NO_puede_rotularse_como_version_publicada(self, universo):
        """El rótulo viaja en cada fila. Una corrida de ablación rotulada
        `alias-v4` contaminaría la versión vigente con filas que salieron de
        otras reglas, y el anti-join del job las daría por hechas."""
        crudo = MatcherAlias(universo, config=ConfigMatcher(
            aplicar_r1=False, aplicar_r2=False))
        assert rotulo_de_version(crudo.matcher_version) == "exp:sinr1+sinr2"
        ms = crudo.menciones("r", "run", "creció 13 % y es líder del mercado")
        assert {m.matcher_version for m in ms} == {crudo.matcher_version}
        assert not crudo.matcher_version.startswith("alias-")


# --------------------------------------------------------------------------
# Identidad, orden y forma de las filas
# --------------------------------------------------------------------------

class TestIdentidad:
    def test_hash_estable_y_hex(self):
        a = mencion_id("resp", "bci", "Bci", "alias-v1")
        assert a == mencion_id("resp", "bci", "Bci", "alias-v1")
        assert len(a) == 64 and int(a, 16) >= 0

    def test_matcher_version_cambia_el_id(self):
        """Dos versiones conviven en la tabla. Si no cambiara, la segunda
        corrida rebotaría contra el MERGE y no se podrían comparar."""
        assert (mencion_id("r", "b", "B", "alias-v1")
                != mencion_id("r", "b", "B", "alias-v2"))

    def test_brand_id_null_se_serializa_vacio(self):
        assert mencion_id("r", None, "Zentrova", "d-v1") == mencion_id("r", "", "Zentrova", "d-v1")

    def test_campos_distintos_no_colisionan(self):
        base = mencion_id("r1", "b1", "m1", "v1")
        for otro in (mencion_id("r2", "b1", "m1", "v1"),
                     mencion_id("r1", "b2", "m1", "v1"),
                     mencion_id("r1", "b1", "m2", "v1"),
                     mencion_id("r1", "b1", "m1", "v2")):
            assert otro != base


class TestOrden:
    def test_orden_sale_del_offset_no_de_la_numeracion_de_la_ia(self, matcher):
        """La IA numera '1. Santander, 2. Bci' — el orden lo fija pos_char."""
        texto = "3. Bci  1. Santander Chile"
        ms = matcher.menciones("r", "run", texto)
        assert [m.brand_id for m in ms] == ["bci", "santander-chile"]

    def test_orden_es_1_a_n_sin_huecos(self, matcher):
        ms = matcher.menciones(
            "r", "run", "Banco de Chile, Bci, Santander Chile y BancoEstado")
        ordenes = [o for _, o in asignar_orden(ms)]
        assert ordenes == list(range(1, len(ms) + 1))

    def test_salida_ordenada_por_pos_char_y_brand_id(self):
        """C10 promete que `orden` es determinista. Dos marcas pueden empezar
        en el mismo offset cuando una variante es prefijo de la otra."""
        m = MatcherAlias([marca("zeta", "Alfa Beta"), marca("alfa", "Alfa")], "alias-v4")
        ms = m.menciones("r", "run", "Alfa Beta lidera")
        assert [x.brand_id for x in ms] == ["alfa", "zeta"]
        assert [(x.pos_char, x.brand_id) for x in ms] == sorted(
            (x.pos_char, x.brand_id) for x in ms)

    def test_determinismo_entre_procesos(self, tmp_path):
        """El bug real: `candidatas` es un set, y la iteración de un set de
        strings depende de PYTHONHASHSEED, que se aleatoriza por proceso. Dos
        corridas del job podían dar `orden` distinto. Un test dentro de un
        solo proceso NO lo ve — hay que cruzar semillas."""
        import subprocess, sys, json as _json
        guion = tmp_path / "corrida.py"
        guion.write_text(
            "from segunlaia.config import DATA_DIR, load_alpha_brands\n"
            "from segunlaia.scoring.menciones import MatcherAlias\n"
            "import json\n"
            "m = MatcherAlias(load_alpha_brands(DATA_DIR / 'brands.alpha.yaml'), 'alias-v4')\n"
            # Texto con EMPATES reales de pos_char: `BCI Seguros` hace
            # matchear a `bci` y a `bci-seguros` en el mismo offset, y
            # `Arauco Premium Outlet` a `arauco` y a `arauco-premium-outlet`.
            # Sin empates el orden lo fija `pos_char` solo, y el test pasaría
            # aunque la iteración fuera aleatoria — por la razón equivocada.
            "t = 'BCI Seguros y Arauco Premium Outlet operan en Chile.'\n"
            "print(json.dumps([[x.brand_id, x.pos_char] for x in m.menciones('r','run',t)]))\n",
            encoding="utf-8")
        raiz = DATA_DIR.parent
        salidas = set()
        # Ocho semillas y no tres: con el desempate roto salen 4 órdenes
        # distintos repartidos ~15/10/8/7 en 40 semillas, así que tres
        # semillas dejan pasar el defecto el 8 % de las veces. Un test que
        # falla una de cada doce corridas es peor que no tenerlo.
        for semilla in ("0", "1", "2", "3", "5", "8", "13", "12345"):
            out = subprocess.run(
                [sys.executable, str(guion)], capture_output=True, text=True,
                env={"PYTHONHASHSEED": semilla, "PYTHONPATH": str(raiz),
                     "PATH": "/usr/bin:/bin"},
                cwd=str(raiz), check=True)
            salidas.add(out.stdout.strip())
        assert len(salidas) == 1, f"el orden cambia con PYTHONHASHSEED: {salidas}"
        assert _json.loads(salidas.pop())


class TestFormaDeLaFila:
    def test_campos_del_contrato(self, matcher):
        ms = matcher.menciones("resp-1", "alpha-v1-20260919", "Bci y Bci otra vez")
        m = ms[0]
        assert m.response_id == "resp-1"
        assert m.run_id == "alpha-v1-20260919"
        assert rotulo_de_version(m.matcher_version) == "alias-v4"  # fixture `matcher`
        assert universo_de_version(m.matcher_version) == huella_universo(
            load_alpha_brands(DATA_DIR / "brands.alpha.yaml"))
        assert m.brand_id == "bci"
        assert m.metodo == "alias"
        assert m.pos_char == 1
        assert m.veces == 2
        assert m.confianza == "medio", "confianza hereda riesgo_matching"

    def test_texto_vacio_no_produce_filas(self, matcher):
        assert matcher.menciones("r", "run", "") == []
        assert matcher.menciones("r", "run", "   ") == []
        assert matcher.menciones("r", "run", None) == []

    def test_una_fila_por_marca_no_por_ocurrencia(self, matcher):
        ms = matcher.menciones("r", "run", "Bci, Bci, Bci")
        assert len(ms) == 1 and ms[0].veces == 3

    def test_universo_completo_carga(self, universo, matcher):
        assert len(universo) == 726  # +15 de los rubros eléctricos y +57 de diciembre
        ms = matcher.menciones("r", "run", "Banco de Chile y LATAM Airlines")
        assert {m.brand_id for m in ms} == {"banco-de-chile", "latam"}


class TestTextoNoNormalizadoAUnicodeNFC:
    """17 de las 36.945 respuestas de `alpha-v1-20260919` NO vienen en NFC
    (5 gemini, 8 google_ai_mode, 4 perplexity). Ahí `Itaú` viaja como `Itau`
    + U+0301 y `TRANSLATE`, que es 1:1, no lo pliega. Sin defensa la mención
    no se detecta, **en silencio**."""

    DESCOMPUESTO = "El banco Itaú Chile lidera el ranking."

    def test_detecta_la_forma_descompuesta(self, matcher):
        ms = matcher.menciones("r", "run", self.DESCOMPUESTO)
        assert "itau-chile" in {m.brand_id for m in ms}

    def test_misma_variante_que_la_forma_precompuesta(self, matcher):
        """No alcanza con que la marca aparezca: tiene que ganar la MISMA
        variante. Si la tolerancia solo cubriera el final del patrón,
        `Banco Itaú Chile` fallaría y la marca se detectaría igual por el
        alias corto `Itaú` — el test pasaría por la razón equivocada y el
        `mencion` reportado sería otro."""
        import unicodedata
        precom = "El banco Itaú Chile lidera el ranking."
        a = matcher.menciones("r", "run", precom)
        b = matcher.menciones("r", "run", self.DESCOMPUESTO)
        assert [m.brand_id for m in a] == [m.brand_id for m in b]
        assert ([unicodedata.normalize("NFC", m.mencion) for m in a]
                == [unicodedata.normalize("NFC", m.mencion) for m in b])
        assert a[0].mencion == "banco Itaú Chile"

    def test_acento_interior_tambien_se_detecta(self):
        """El prefiltro es una subcadena literal: con el acento ADENTRO de la
        variante (`Colu\u0301n`), `colun` no es subcadena y la candidata se
        pierde antes de llegar al patrón. En silencio."""
        m = MatcherAlias([marca("colun", "Colún")], "alias-v4")
        ms = m.menciones("r", "run", "La lechera Colu\u0301n exporta.")
        assert [x.brand_id for x in ms] == ["colun"]
        assert ms[0].pos_char == 12   # "La lechera " son 11 caracteres

    def test_pos_char_sigue_recortando_la_evidencia(self, matcher):
        """La defensa NO puede ser normalizar a NFC: componer acorta la
        cadena y rompería justo esta propiedad."""
        for m in matcher.menciones("r", "run", self.DESCOMPUESTO):
            recorte = self.DESCOMPUESTO[m.pos_char - 1:m.pos_char - 1 + len(m.mencion)]
            assert recorte == m.mencion

    def test_el_largo_se_preserva(self):
        assert len(normalizar(self.DESCOMPUESTO)) == len(self.DESCOMPUESTO)


class TestAsignarOrdenEsAutonomo:
    """`asignar_orden` es público y no puede depender de que su llamador ya
    haya ordenado: sin desempate propio, `sorted` estable devolvería el orden
    de entrada y dos corridas del job darían `orden` distinto."""

    def test_desempata_aunque_entre_desordenado(self):
        from segunlaia.scoring.menciones import Mencion

        def men(bid):
            return Mencion(response_id="r", run_id="run",
                           matcher_version="alias-v1", brand_id=bid,
                           mencion=bid, pos_char=5, veces=1, metodo="alias",
                           confianza="bajo")
        for entrada in ([men("zeta"), men("alfa")], [men("alfa"), men("zeta")]):
            assert [m.brand_id for m, _ in asignar_orden(entrada)] == ["alfa", "zeta"]

    def test_orden_arranca_en_uno(self):
        from segunlaia.scoring.menciones import Mencion
        m = Mencion("r", "run", "v", "b", "B", 3, 1, "alias", None)
        assert asignar_orden([m])[0][1] == 1


# --------------------------------------------------------------------------
# alias-v3: markdown, y el mapa de offsets que salva la invariante
# --------------------------------------------------------------------------

class TestMapaDeOffsets:
    """`normalizar_con_mapa` es el primer paso que **no** preserva el largo.
    Quitar `\\` y `**` acorta el texto, así que los offsets del texto
    matcheado ya no sirven como `pos_char`. El mapa los traduce de vuelta.

    Si el mapa se rompe, no se rompe el matcheo: se rompe `pos_char`, que es
    exactamente la invariante de C10 que nadie mira hasta que un panel
    muestra evidencia corrida."""

    def test_el_mapa_tiene_un_indice_por_caracter_de_salida(self):
        for t in ["Coca\\-Cola", "AFP **Uno**", "sin marcas", "",
                  "***todo*** __junto__", "a\\*b", "100 % \\_limpio\\_"]:
            salida, mapa = normalizar_con_mapa(t)
            assert len(mapa) == len(salida), t

    def test_el_mapa_es_estrictamente_creciente(self):
        _, mapa = normalizar_con_mapa("**Coca\\-Cola** y *Pepsi*")
        assert all(b > a for a, b in zip(mapa, mapa[1:]))

    def test_cada_indice_apunta_al_mismo_caracter_en_el_texto_plegado(self):
        """El mapa indexa el texto **plegado**, que es 1:1 con el crudo. Es lo
        que permite recortar el crudo con el offset sin desfase."""
        crudo = "El **Itaú** y Coca\\-Cola"
        salida, mapa = normalizar_con_mapa(crudo)
        plegado = plegar(enmascarar_urls(crudo))
        assert [plegado[i] for i in mapa] == list(salida)
        assert len(plegado) == len(crudo)

    def test_sin_markdown_el_mapa_es_la_identidad(self):
        t = "Banco de Chile y Falabella, sin formato."
        salida, mapa = normalizar_con_mapa(t)
        assert salida == normalizar(t)
        assert mapa == list(range(len(t)))

    @pytest.mark.parametrize("crudo, esperado", [
        ("Coca\\-Cola", "Coca-Cola"),
        ("**Coca-Cola**", "Coca-Cola"),
        ("AFP **Uno**", "AFP Uno"),
        ("Ex\\-Ante", "Ex-Ante"),
        ("__Ripley__", "Ripley"),
        ("***Entel***", "Entel"),
    ])
    def test_desescapa_y_quita_enfasis(self, crudo, esperado):
        assert normalizar_con_mapa(crudo)[0] == esperado

    def test_una_barra_que_no_escapa_nada_se_conserva(self):
        """`\\` solo desaparece cuando escapa un carácter de markdown. Una ruta
        de Windows o un LaTeX suelto tiene que sobrevivir intacto, o el mapa
        empezaría a comerse texto real."""
        assert normalizar_con_mapa("C:\\Users\\miembro-1")[0] == "C:\\Users\\miembro-1"
        assert normalizar_con_mapa("\\n literal")[0] == "\\n literal"

    def test_un_asterisco_suelto_tambien_se_va(self):
        """`*` y `**` son la misma clase: el matcher no parsea markdown, solo
        saca las marcas. Un asterisco de viñeta no aporta a un nombre."""
        assert normalizar_con_mapa("* Entel")[0] == " Entel"

    def test_guion_bajo_simple_sobrevive(self):
        """`_` simple aparece en identificadores (`run_id`, `brand_id`) mucho
        más seguido que como énfasis. Solo `__` se trata como marca."""
        assert normalizar_con_mapa("brand_id")[0] == "brand_id"


class TestMarcasPartidasPorMarkdown:
    """Las tres formas medidas en `alpha-v1-20260919` (166 fallas de v2):
    `Coca\\-Cola` 14, `Ex\\-Ante` 10, `AFP **Uno**` 1. Total 25 recuperadas."""

    #: Fragmentos recortados de respuestas reales de `alpha-v1-20260919`.
    CASOS = [
        ("coca-cola", "Prefiero Coca\\-Cola bien helada.", "Coca\\-Cola"),
        ("coca-cola", "**Sí**, prefiero Coca\\-Cola helada.", "Coca\\-Cola"),
        ("ex-ante", "Ex\\-Ante publicó el informe.", "Ex\\-Ante"),
        ("afp-uno", "La AFP **Uno** cobra menos comisión.", "AFP **Uno"),
    ]

    @pytest.mark.parametrize("brand_id, texto, literal", CASOS)
    def test_la_marca_se_detecta(self, matcher, brand_id, texto, literal):
        assert brand_id in {m.brand_id for m in matcher.menciones("r", "x", texto)}

    @pytest.mark.parametrize("brand_id, texto, literal", CASOS)
    def test_v2_no_la_detectaba(self, universo, brand_id, texto, literal):
        """Regresión al revés: fija que estos casos **eran** fallas, para que
        el test de arriba no pueda volverse vacuo si alguien ensancha un alias
        del YAML y la detección pasa a venir de otro lado."""
        assert brand_id not in {
            m.brand_id for m in
            _MatcherSinMarkdown(universo, "alias-v3").menciones("r", "x", texto)}

    @pytest.mark.parametrize("brand_id, texto, literal", CASOS)
    def test_pos_char_sigue_recortando_la_evidencia(self, matcher, brand_id,
                                                   texto, literal):
        """**La invariante de C10 sobre el texto crudo.** `mencion` sale con
        las marcas de formato adentro (`Coca\\-Cola`, no `Coca-Cola`), que es
        lo que hace que el recorte siga cerrando sin tocar el contrato."""
        m = next(x for x in matcher.menciones("r", "x", texto)
                 if x.brand_id == brand_id)
        assert m.mencion == literal
        assert texto[m.pos_char - 1:m.pos_char - 1 + len(m.mencion)] == m.mencion

    def test_pos_char_apunta_al_lugar_real_y_no_solo_a_uno_consistente(self, matcher):
        """El recorte de arriba **no alcanza**: `mencion` y `pos_char` salen
        los dos de `ini`, así que si `ini` estuviera mal el recorte cerraría
        igual, sobre el texto equivocado. Verificado con mutación — traducir
        el offset o no traducirlo sobrevivía a ese test.

        Acá el número va escrito. Hay 8 caracteres de markdown antes de la
        marca (`**Sí**, ` pliega a 9 y deja 7), así que el offset del texto
        normalizado y el del crudo **no** coinciden: es el caso que separa
        `mapa[start]` de `start`."""
        texto = "**Sí**, prefiero Coca\\-Cola helada."
        m = next(x for x in matcher.menciones("r", "x", texto)
                 if x.brand_id == "coca-cola")
        assert texto.index("Coca") == 17
        assert m.pos_char == 18            # 1-based sobre el CRUDO
        assert normalizar_con_mapa(texto)[0].index("Coca") == 13


class TestR1LeeElTextoCrudo:
    """R1 mira el carácter inicial del tramo. Con el mapa de por medio, tiene
    que mirar el del **crudo**, no el del texto sin markdown: si leyera el
    normalizado, `**cecinas PF**` y `cecinas PF` dejarían de ser el mismo
    caso, y R1 pasaría a depender del formato."""

    @pytest.mark.parametrize("version, detecta", [
        ("alias-v3", False),    # R1 vieja: el tramo empieza en minúscula
        ("alias-v4", True),     # R1 refinada: `PF` es mayúscula
    ])
    def test_el_enfasis_no_cambia_el_veredicto_de_r1(self, universo, version,
                                                     detecta):
        """Lo que fija este test es que **las dos grafías dan el mismo
        veredicto**, sea cual sea ese veredicto. El veredicto en sí cambió con
        `alias-v4` y va parametrizado: si estuviera escrito un solo valor, el
        test diría «R1 rechaza esto», que es otra cosa y ya no es cierta."""
        m = MatcherAlias(universo, version)
        veredictos = {
            "pf-alimentos" in {x.brand_id for x in m.menciones("r", "x", t)}
            for t in ["compro cecinas PF hoy", "compro **cecinas PF** hoy"]}
        assert veredictos == {detecta}

    def test_una_marca_de_riesgo_alto_en_mayuscula_pasa_con_enfasis(self, matcher):
        for t in ["El Paris de Cencosud", "El **Paris** de Cencosud"]:
            assert "paris" in {m.brand_id for m in matcher.menciones("r", "x", t)}


class TestElRotuloNoPuedeDivergirDelComportamiento:
    """R1 refinada **se adoptó en `alias-v4`**, y el rótulo sale de la config.

    Lo que estos tests defienden no es la refinación —eso lo cubre
    `TestR1RefinadaEsLaReglaDeV4`— sino que **no exista una forma de escribir
    filas rotuladas `alias-v4` con R1 vieja, ni `alias-v3` con R1 refinada.**
    El modo de falla es silencioso: la tabla queda impecable y el delta deja
    de medir lo que dice medir.
    """

    def test_la_version_vigente_es_v10(self):
        """El default pasó a `alias-v6`, luego a `alias-v7`,
        a `alias-v8`; la madre en su hija, a `alias-v9`; AI Mode sin
        fuentes, a `alias-v10`."""
        assert MATCHER_VERSION == "alias-v10"

    def test_v4_trae_r1_refinada_y_v3_no(self, universo):
        """Los dos valores van escritos, no derivados de `CONFIGS`: si se
        leyeran de la misma tabla que se quiere verificar, el test cerraría
        igual con la tabla al revés."""
        assert MatcherAlias(universo, "alias-v4").r1_refinada is True
        assert MatcherAlias(universo, "alias-v3").r1_refinada is False

    def test_el_default_es_v10_y_trae_la_refinada(self, universo):
        m = MatcherAlias(universo)
        assert rotulo_de_version(m.matcher_version) == "alias-v10"
        assert m.r1_refinada is True

    def test_no_se_puede_rotular_v4_una_config_de_v3(self, universo):
        with pytest.raises(ValueError, match="alias-v3"):
            MatcherAlias(universo, "alias-v4",
                         config=ConfigMatcher(r1_refinada=False))

    def test_no_se_puede_rotular_v3_una_config_de_v4(self, universo):
        with pytest.raises(ValueError, match="alias-v4"):
            MatcherAlias(universo, "alias-v3",
                         config=ConfigMatcher(r1_refinada=True))

    def test_r1_refinada_no_se_puede_asignar_despues(self, universo):
        """Sin esto el acople se esquiva con una línea: construir `v3` y
        prender el flag a mano."""
        m = MatcherAlias(universo, "alias-v3")
        with pytest.raises(AttributeError):
            m.r1_refinada = True

    @pytest.mark.parametrize("version", ["alias-v2", "alias-v14", "v4", "",
                                         "exp:", "exp:sinr3", "exp:r1refinada+sinr1"])
    def test_un_rotulo_que_no_se_entiende_levanta(self, universo, version):
        """Incluye `alias-v2`: esta clase **no** lo sabe producir (se
        distingue por la normalización), así que pedirlo tiene que levantar y
        no devolver `v3` con el rótulo viejo. Y `exp:r1refinada+sinr1`, que
        es la misma config que `exp:sinr1+r1refinada` escrita en otro orden:
        dos rótulos para una config romperían el anti-join del job."""
        with pytest.raises(ValueError):
            MatcherAlias(universo, version)

    def test_el_rotulo_viaja_en_la_fila_que_se_escribe(self, universo):
        """El acople sirve si llega hasta la fila: es `Mencion.matcher_version`
        lo que entra al hash de identidad y a la tabla."""
        t = "Si buscas comprar cecinas PF en Jumbo, hay razones sólidas."
        m4 = MatcherAlias(universo, "alias-v4")
        v4 = m4.menciones("r", "x", t)
        assert {m.brand_id for m in v4} == {"jumbo", "pf-alimentos"}
        assert {m.matcher_version for m in v4} == {m4.matcher_version}
        assert rotulo_de_version(m4.matcher_version) == "alias-v4"
        # `jumbo` está en las dos para que el conjunto de rótulos de `v3` NO
        # salga vacío: un `== {"alias-v3"}` contra un conjunto vacío falla,
        # pero un `all(...)` sobre cero filas habría pasado sin verificar nada.
        m3 = MatcherAlias(universo, "alias-v3")
        v3 = m3.menciones("r", "x", t)
        assert {m.brand_id for m in v3} == {"jumbo"}
        assert {m.matcher_version for m in v3} == {m3.matcher_version}
        assert rotulo_de_version(m3.matcher_version) == "alias-v3"

    @pytest.mark.parametrize("config", [
        ConfigMatcher(),
        ConfigMatcher(r1_refinada=True),
        ConfigMatcher(aplicar_r1=False),
        ConfigMatcher(aplicar_r2=False),
        ConfigMatcher(aplicar_r1=False, aplicar_r2=False),
        ConfigMatcher(aplicar_r2=False, r1_refinada=True),
    ])
    def test_rotulo_y_config_son_inversas(self, config):
        assert config_de_version(version_de_config(config)) == config

    def test_ninguna_config_de_ablacion_se_rotula_alias(self):
        """La propiedad que importa del rótulo `exp:`: no colisiona."""
        for config in [ConfigMatcher(aplicar_r1=False),
                       ConfigMatcher(aplicar_r2=False),
                       ConfigMatcher(aplicar_r1=False, aplicar_r2=False),
                       ConfigMatcher(aplicar_r2=False, r1_refinada=True)]:
            assert not version_de_config(config).startswith("alias-")

    def test_las_versiones_publicadas_tienen_configs_distintas(self):
        """Si dos rótulos compartieran config, `version_de_config` dejaría de
        ser una función y uno de los dos sería inalcanzable."""
        assert len({tuple(sorted(vars(c).items())) for c in CONFIGS.values()}) \
            == len(CONFIGS)


class TestR1RefinadaEsLaReglaDeV4:
    """Qué hace la regla, pedida por su rótulo. Los casos son fragmentos
    recortados de respuestas reales de `alpha-v1-20260919`."""

    @pytest.mark.parametrize("texto, brand_id", [
        ("Operadora de casinos Dreams registra su segunda mayor pérdida.", "dreams"),
        ("La marca de cerveza Escudo no es una entidad legal.", "cerveza-escudo"),
        ("Si buscas comprar cecinas PF en Chile, hay razones sólidas.", "pf-alimentos"),
    ])
    def test_v4_rescata_la_marca_en_mayuscula(self, universo, texto, brand_id):
        assert brand_id not in {
            m.brand_id for m in
            MatcherAlias(universo, "alias-v3").menciones("r", "x", texto)}
        assert brand_id in {
            m.brand_id for m in
            MatcherAlias(universo, "alias-v4").menciones("r", "x", texto)}

    @pytest.mark.parametrize("texto, brand_id", [
        ("La entrega demora 24 horas hábiles.", "24-horas"),
        ("Ocurrió el 18 de septiembre de 2026.", "caja-18-septiembre"),
    ])
    def test_v4_descarta_el_generico_en_minuscula(self, universo, texto, brand_id):
        """El lado bueno del canje: v3 acepta estos tramos porque empiezan con
        un dígito, que no es minúscula. Medido: 27 de 27 bajas correctas."""
        assert brand_id in {
            m.brand_id for m in
            MatcherAlias(universo, "alias-v3").menciones("r", "x", texto)}
        assert brand_id not in {
            m.brand_id for m in
            MatcherAlias(universo, "alias-v4").menciones("r", "x", texto)}

    def test_v4_no_toca_la_marca_escrita_en_mayuscula(self, universo):
        """`24 Horas` el canal sí pasa, en `v3` y en `v4`."""
        t = "TVN emite 24 Horas Central a las 21:00."
        for version in ("alias-v3", "alias-v4"):
            assert "24-horas" in {
                m.brand_id for m in
                MatcherAlias(universo, version).menciones("r", "x", t)}

    def test_un_tramo_sin_letras_pasa(self, universo):
        """`any()` sobre una lista vacía es `False`. Sin el corto circuito de
        `if not letras`, un tramo sin ninguna letra quedaría rechazado
        siempre — y R2 no cubre este hueco: descarta el alias *numérico puro*,
        no un tramo que quedó sin letras por cómo lo escribió el modelo."""
        alto = marca("n", "13", aliases=["13"], riesgo="alto")
        texto = "una caída de 13 % en el trimestre"
        # Con R2 vigente el alias ni siquiera se compila, así que la guarda
        # sería inalcanzable. R2 se puede apagar (`--sin-reglas-ambiguas`),
        # y ahí sí llega un tramo sin una sola letra.
        sin_r2 = MatcherAlias([alto], config=ConfigMatcher(
            aplicar_r2=False, r1_refinada=True))
        assert "n" in {m.brand_id for m in sin_r2.menciones("r", "x", texto)}
        con_r2 = MatcherAlias([alto], "alias-v4")
        assert "n" not in {m.brand_id for m in con_r2.menciones("r", "x", texto)}


class _MatcherSinMarkdown(MatcherAlias):
    """Comportamiento de `alias-v2`: normaliza sin desescapar markdown.

    Subclase, no monkeypatch. Un arnés que parchea el método y lo restaura
    corre el riesgo de restaurarlo antes de usarlo — ya pasó en este módulo y
    produjo un "delta 0" falso.

    **Se construye con `"alias-v3"` a propósito**: el único cambio que se
    quiere aislar es la normalización, así que R1 tiene que ser la vieja. Con
    el default (`v4`) el control arrastraría además la refinación de R1 y el
    "delta 0" volvería a significar otra cosa.

    Es un arnés de test: nunca escribe filas, y por eso puede llevar un
    rótulo que no describe exactamente lo que hace."""

    def _normalizar(self, crudo):
        t = normalizar(crudo)
        return t, list(range(len(t)))


class TestElJobDePobladoNoPuedeDivergir:
    """El acople vale en la clase, pero las filas las escribe el **job**, y
    ahí vivía el agujero real: `scripts/poblar_menciones.py` construía el
    matcher con `matcher_version=args.matcher_version` y **sin pasar
    `r1_refinada`**. Pedir `--matcher-version alias-v4` habría escrito
    ~140.000 filas rotuladas `v4` con R1 vieja, sin una sola señal.
    """

    @staticmethod
    def _matcher(universo, *argv):
        from scripts.poblar_menciones import construir_matcher, parse_args
        return construir_matcher(parse_args(list(argv)), universo)

    def test_pedir_v4_prende_r1_refinada_sin_pasar_ningun_flag(self, universo):
        m = self._matcher(universo, "--matcher-version", "alias-v4")
        assert rotulo_de_version(m.matcher_version) == "alias-v4"
        assert m.r1_refinada is True

    def test_pedir_v3_deja_r1_vieja(self, universo):
        m = self._matcher(universo, "--matcher-version", "alias-v3")
        assert rotulo_de_version(m.matcher_version) == "alias-v3"
        assert m.r1_refinada is False

    def test_el_default_del_job_es_la_version_vigente(self, universo):
        assert rotulo_de_version(
            self._matcher(universo).matcher_version) == MATCHER_VERSION

    def test_sin_reglas_ambiguas_no_puede_rotularse_como_version_publicada(
            self, universo):
        """La otra vía de contaminación: una ablación escribiendo bajo el
        rótulo vigente. El anti-join del job las daría por hechas y el barrido
        real nunca procesaría esas respuestas."""
        m = self._matcher(universo, "--sin-reglas-ambiguas")
        assert rotulo_de_version(m.matcher_version) == (
            "exp:sinr1+sinr2+r1refinada+ruido+solapes+categoria")
        assert not m.matcher_version.startswith("alias-")

    def test_un_rotulo_que_el_matcher_no_sabe_producir_levanta_en_el_job(
            self, universo):
        with pytest.raises(ValueError):
            self._matcher(universo, "--matcher-version", "alias-v2")


class TestElAntiJoinMiraElRotuloQueSeEscribe:
    """El retome del job es un anti-join por `matcher_version`. Si mirara el
    rótulo **pedido** (`args.matcher_version`) mientras las filas salen con el
    **derivado**, el job reprocesaría todo en cada corrida y no convergería
    nunca — y con `--sin-reglas-ambiguas` buscaría filas `alias-v4` que nadie
    escribió. Es la única parte del acople que no vive en la clase.
    """

    class _FakeBQ:
        """Superficie de `google.cloud.bigquery` que usa `barrer_corrida`."""

        class ScalarQueryParameter:
            def __init__(self, name, tipo, value):
                self.name, self.type_, self.value = name, tipo, value

        class QueryJobConfig:
            def __init__(self, query_parameters=None):
                self.query_parameters = query_parameters or []

    class _FakeClient:
        def __init__(self):
            self.params = []

        def query(self, sql, job_config=None):
            if job_config is not None:
                self.params.append(
                    {p.name: p.value for p in job_config.query_parameters})

            class _R:
                def result(self_inner):
                    return []
            return _R()

    def _params(self, universo, *argv):
        from scripts.poblar_menciones import (
            barrer_corrida, construir_matcher, parse_args)
        args = parse_args(["--dry-run", *argv])
        cli = self._FakeClient()
        barrer_corrida(args, cli, construir_matcher(args, universo),
                       self._FakeBQ, "alpha-v1-20260919")
        assert cli.params, "el job no llegó a consultar nada"
        return cli.params[0]

    def test_el_anti_join_usa_el_rotulo_derivado(self, universo):
        for pedida in ("alias-v3", "alias-v4"):
            p = self._params(universo, "--matcher-version", pedida)
            assert rotulo_de_version(p["matcher_version"]) == pedida
            # Y el otro extremo: el parámetro es el rótulo ENTERO, no la
            # mitad de config. Con el pelado el anti-join daría por hechas
            # las respuestas de un inventario viejo.
            assert p["matcher_version"] != pedida
            assert universo_de_version(p["matcher_version"]) == huella_universo(
                universo)

    def test_una_ablacion_no_busca_las_filas_de_la_version_vigente(self, universo):
        """El caso que separa «mirar el pedido» de «mirar el derivado»: acá
        los dos rótulos son distintos, así que un anti-join que mire
        `args.matcher_version` saldría a buscar filas `alias-v4`."""
        p = self._params(universo, "--sin-reglas-ambiguas")
        assert rotulo_de_version(p["matcher_version"]) == (
            "exp:sinr1+sinr2+r1refinada+ruido+solapes+categoria")


class TestElPlegadoNoCambiaLaCaja:
    """La propiedad que hace **equivalente** a un mutante de R1, y por eso se
    verifica en vez de darse por sabida.

    R1 vieja lee `crudo[mapa[m.start()]]`. Cambiarlo por `texto[m.start()]`
    —el carácter plegado, en el índice del texto normalizado— no cambia
    ningún veredicto, y el mutante sobrevive a toda la batería. **No es un
    hueco de tests: es una equivalencia**, y se sostiene exactamente en que
    las dos tablas de plegado no tocan la caja. El día que alguien agregue
    `ß → SS` o un plegado que baje una mayúscula, deja de ser equivalente —
    y entonces este test cae y avisa.

    Lo que **no** es equivalente es indexar el crudo con el índice del
    normalizado (`crudo[m.start()]`, sin traducir): eso sí cambia veredictos
    y lo mata `TestR1LeeElTextoCrudo`.
    """

    def test_el_plegado_de_acentos_no_cambia_la_caja(self):
        from segunlaia.scoring.menciones import _ACENTOS, _BASE
        for a, b in zip(_ACENTOS, _BASE):
            assert a.islower() == b.islower(), f"{a!r} -> {b!r} cambia islower()"
            assert a.isupper() == b.isupper(), f"{a!r} -> {b!r} cambia isupper()"

    def test_el_plegado_de_puntuacion_nunca_produce_una_letra(self):
        from segunlaia.scoring.menciones import _PUNTUACION_BASE
        assert not [b for b in _PUNTUACION_BASE if b.isalpha()]
