"""El rótulo escrito lleva la huella del universo: `<config>+<huella>`.

Por qué este archivo existe
---------------------------
`matcher_version` identificaba el CÓDIGO del matcher y nada más. El
inventario de alias es un **input** que vive en `data/brands.alpha.yaml` y
cambia por su cuenta: D33 le agregó 53 alias y el rótulo no se movió, así que
«alias-v4» pasó a nombrar dos matchers distintos con el mismo nombre.

El daño es silencioso, que es lo que lo hace caro. El job de poblado retoma
por **anti-join** filtrando por `matcher_version`. Con `alias-v4` ya escrito
sobre 46.626 respuestas, relanzarlo después de D33 habría saltado casi todas
y escrito las ~250 que no tienen menciones con el YAML nuevo, **bajo el
rótulo viejo**. Tabla impecable, dos inventarios adentro, y el reporte
diciendo «250 procesadas» como si estuviera bien.

Lo que fijan estos tests son DOS propiedades, y las dos hacen falta:

1. **Cambiar el YAML y no cambiar el rótulo tiene que ser imposible.** No
   porque alguien se acuerde de subir un número, sino porque la huella se
   deriva del universo que el matcher cargó y no hay forma de pasarla al
   lado.
2. **Un universo nuevo reprocesa todo.** El anti-join mira el rótulo
   completo, así que rótulo nuevo ⇒ cero filas encontradas ⇒ barrido
   completo. Si mirara la mitad de config, el job daría por hechas las
   respuestas de otro inventario.

NINGÚN VALOR DE HUELLA ESTÁ ESCRITO ACÁ. Pinear `u-…` pondría rojo todo
cambio legítimo del universo, que es exactamente lo que tiene que poder
pasar: la huella cambió cuatro veces en un día mientras se escribía esto. Lo
que se verifica es la propiedad, y cuando hace falta un valor se calcula
contra el árbol real en el mismo test.
"""
from __future__ import annotations

import dataclasses
import inspect

import pytest

from segunlaia.config import DATA_DIR, Brand, load_alpha_brands
from segunlaia.scoring.menciones import (
    ConfigMatcher, MatcherAlias, config_de_version, es_huella, partir_version,
    rotulo_de_version, universo_de_version, version_de_config,
)
from segunlaia.universo_version import huella_universo


@pytest.fixture(scope="module")
def universo() -> list[Brand]:
    return load_alpha_brands(DATA_DIR / "brands.alpha.yaml")


def marca(brand_id="x", name="X", aliases=(), categoria="c", riesgo="bajo"):
    return Brand(brand_id=brand_id, name=name, aliases=list(aliases),
                 category_id=categoria, segmento="B2C", riesgo_matching=riesgo)


#: Un universo mínimo y legible. Los tests de propiedad corren sobre esto y
#: no sobre las 427 marcas: lo que se afirma es «cambiar ESTE campo mueve el
#: rótulo», y con el YAML entero no se vería cuál campo se movió.
BASE = [marca("a", "Alfa", ["Alpha"]), marca("b", "Beta", ["Bravo"])]


def rotulo(brands) -> str:
    """El rótulo que este universo produce, por la vía real: el matcher."""
    return MatcherAlias(brands, "alias-v4").matcher_version


# --------------------------------------------------------------------------
# 1. Cambiar el YAML y NO cambiar el rótulo tiene que ser imposible
# --------------------------------------------------------------------------

class TestElYamlNoPuedeMoverseSinMoverElRotulo:

    def test_agregar_un_alias_mueve_el_rotulo(self):
        otro = [dataclasses.replace(BASE[0], aliases=["Alpha", "Alfa S.A."]),
                BASE[1]]
        assert rotulo(otro) != rotulo(BASE)

    def test_cambiar_un_alias_por_otro_mueve_el_rotulo(self):
        """**El contraejemplo que mata toda simplificación por conteo.**

        Es un caso real: el equipo de datos sacó el alias desnudo `Biobio` y
        metió `BioBioChile` en la misma marca. Mismo número de marcas, mismo
        número de alias, archivo casi del mismo largo. Un chequeo de «¿cambió
        el universo?» basado en contar, en el tamaño del archivo o en un
        `mtime` habría dicho que no cambió nada, y el matcher habría corrido
        con otro inventario bajo el mismo rótulo.

        Solo un hash del contenido lo caza, y por eso la huella es un hash
        del contenido.
        """
        antes = [marca("a", "Alfa", ["Biobio"]), BASE[1]]
        despues = [marca("a", "Alfa", ["BioBioChile"]), BASE[1]]
        assert len(antes) == len(despues)
        assert sum(len(b.aliases) for b in antes) == sum(
            len(b.aliases) for b in despues)
        assert rotulo(antes) != rotulo(despues)

    def test_cambiar_solo_riesgo_matching_mueve_el_rotulo(self):
        """`riesgo_matching` es portante, no metadata de reporte.

        `exige_mayuscula` devuelve `False` salvo que la marca sea `'alto'`,
        así que R1 **solo corre sobre esas**. Subir una marca a `alto` cambia
        qué menciones sobreviven, y por lo tanto qué filas se escriben. Si
        quedara fuera de la huella, D33 —que subió `biobiochile` y
        `la-segunda` a `alto`— habría cambiado el resultado sin mover el
        rótulo.
        """
        otro = [dataclasses.replace(BASE[0], riesgo_matching="alto"), BASE[1]]
        assert rotulo(otro) != rotulo(BASE)

    def test_cambiar_la_categoria_mueve_el_rotulo(self):
        """Visibilidad solo cuenta marcas de la categoría de la respuesta."""
        otro = [dataclasses.replace(BASE[0], category_id="otra"), BASE[1]]
        assert rotulo(otro) != rotulo(BASE)

    @pytest.mark.parametrize("campo,valor", [("segmento", "B2B"),
                                             ("grupo", "Otro Holding")])
    def test_la_metadata_de_reporte_NO_mueve_el_rotulo(self, campo, valor):
        """La mitad que también importa: un rótulo nuevo cuesta repoblar
        139.417 filas. Mover `segmento` no cambia una sola mención, así que
        no puede obligar a repoblar."""
        otro = [dataclasses.replace(BASE[0], **{campo: valor}), BASE[1]]
        assert rotulo(otro) == rotulo(BASE)

    def test_reordenar_el_yaml_NO_mueve_el_rotulo(self):
        assert rotulo(list(reversed(BASE))) == rotulo(BASE)

    def test_reordenar_los_alias_NO_mueve_el_rotulo(self):
        a = [marca("a", "Alfa", ["Uno", "Dos"]), BASE[1]]
        b = [marca("a", "Alfa", ["Dos", "Uno"]), BASE[1]]
        assert rotulo(a) == rotulo(b)

    def test_el_rotulo_viaja_en_cada_fila_escrita(self, universo):
        """La propiedad sirve si llega hasta la fila: es
        `Mencion.matcher_version` lo que entra a `mencion_id` y a la tabla,
        no un atributo que solo se mira en el log."""
        m = MatcherAlias(universo, "alias-v4")
        ms = m.menciones("r", "x", "Compro en Jumbo y en Líder siempre")
        assert ms, "el texto tenía que producir menciones"
        assert {x.matcher_version for x in ms} == {m.matcher_version}
        assert universo_de_version(m.matcher_version) == huella_universo(
            universo)


# --------------------------------------------------------------------------
# 2. La huella se DERIVA — no se puede pasar al lado ni escribir después
# --------------------------------------------------------------------------

class TestLaHuellaNoSePuedeFalsificar:
    """Misma disciplina que `r1_refinada`: un derivado asignable deja de ser
    una garantía. Lo que estos tests cierran es que no exista forma de
    escribir filas rotuladas `…+u-xxxx` con otro universo en memoria."""

    def test_pedir_una_huella_que_no_es_la_del_universo_levanta(self, universo):
        ajena = huella_universo(BASE)
        assert ajena != huella_universo(universo)
        with pytest.raises(ValueError, match="universo"):
            MatcherAlias(universo, f"alias-v4+{ajena}")

    def test_pedir_la_huella_correcta_pasa(self, universo):
        """El otro lado de la compuerta: si solo rechazara, la forma barata
        de pasar el test sería rechazar siempre."""
        propia = huella_universo(universo)
        m = MatcherAlias(universo, f"alias-v4+{propia}")
        assert m.matcher_version == f"alias-v4+{propia}"

    def test_el_constructor_no_tiene_por_donde_recibir_la_huella(self):
        """Fija la **clase** de defecto, no el caso de hoy.

        Los tests de arriba se esquivan agregando un parámetro
        `universo_version=` al constructor, y ahí la huella vuelve a ser una
        etiqueta que alguien escribe. Esto lo impide por firma.
        """
        params = set(inspect.signature(MatcherAlias.__init__).parameters)
        assert params == {"self", "brands", "matcher_version", "config"}

    @pytest.mark.parametrize("atributo", ["matcher_version", "universo_version",
                                          "config", "r1_refinada"])
    def test_no_se_puede_reescribir_despues_de_construido(self, atributo):
        m = MatcherAlias(BASE, "alias-v4")
        with pytest.raises(AttributeError):
            setattr(m, atributo, "u-000000000000")

    def test_dos_universos_distintos_dan_rotulos_distintos(self, universo):
        assert rotulo(universo) != rotulo(BASE)
        assert rotulo_de_version(rotulo(universo)) == rotulo_de_version(
            rotulo(BASE)) == "alias-v4"


# --------------------------------------------------------------------------
# 3. `config_de_version` y `version_de_config`, inversas sobre el PAR
# --------------------------------------------------------------------------

CONFIGS_DE_PRUEBA = [
    ConfigMatcher(),
    ConfigMatcher(r1_refinada=True),
    ConfigMatcher(aplicar_r1=False),
    ConfigMatcher(aplicar_r2=False),
    ConfigMatcher(aplicar_r1=False, aplicar_r2=False),
    ConfigMatcher(aplicar_r2=False, r1_refinada=True),
]

#: Huellas de FORMA válida. No son el universo de nadie: lo que se verifica
#: es el parseo, y para eso el valor da igual mientras tenga la forma.
HUELLAS = [None, "u-000000000000", "u-0123456789ab", "u-ffffffffffff"]


class TestRotuloYParSonInversas:

    @pytest.mark.parametrize("config", CONFIGS_DE_PRUEBA)
    @pytest.mark.parametrize("huella", HUELLAS)
    def test_ida_y_vuelta_desde_el_par(self, config, huella):
        v = version_de_config(config, huella)
        assert config_de_version(v) == config
        assert universo_de_version(v) == huella

    @pytest.mark.parametrize("config", CONFIGS_DE_PRUEBA)
    @pytest.mark.parametrize("huella", HUELLAS)
    def test_ida_y_vuelta_desde_el_rotulo(self, config, huella):
        v = version_de_config(config, huella)
        assert version_de_config(config_de_version(v),
                                 universo_de_version(v)) == v

    def test_el_sufijo_se_parsea_y_no_se_adivina(self):
        """`+` separa los tokens de un rótulo `exp:` **y** la huella. El
        corte se decide por la FORMA de lo que queda a la derecha, así que
        `exp:sinr1+sinr2` no se parte y `exp:sinr1+sinr2+u-…` sí.

        Adivinar por posición —«lo que va después del primer `+`»— daría
        config `exp:sinr1` y huella `sinr2`, y ese rótulo roto terminaría en
        una fila.
        """
        assert partir_version("exp:sinr1+sinr2") == ("exp:sinr1+sinr2", None)
        assert partir_version("exp:sinr1+sinr2+u-0123456789ab") == (
            "exp:sinr1+sinr2", "u-0123456789ab")
        assert partir_version("alias-v4") == ("alias-v4", None)
        assert partir_version("alias-v4+u-0123456789ab") == (
            "alias-v4", "u-0123456789ab")

    @pytest.mark.parametrize("roto", [
        "alias-v4+u-0123456789",       # corta
        "alias-v4+u-0123456789abc",    # larga
        "alias-v4+u-0123456789AB",     # hex en mayúscula
        "alias-v4+u-zzzzzzzzzzzz",     # no es hex
        "alias-v4+v-0123456789ab",     # otro prefijo
        "alias-v4+u-",
        "alias-v4+",
    ])
    def test_un_sufijo_mal_formado_levanta_en_vez_de_ignorarse(self, roto):
        """La distinción que importa: «no lleva huella» (una fila vieja,
        legítima) y «lleva una huella rota» (un typo) NO son lo mismo.
        Descartar el sufijo roto en silencio dejaría pasar el typo como si
        fuera una fila pre-huella."""
        assert universo_de_version(roto) is None
        with pytest.raises(ValueError):
            config_de_version(roto)

    def test_una_huella_mal_formada_no_se_puede_escribir(self):
        with pytest.raises(ValueError, match="forma de huella"):
            version_de_config(ConfigMatcher(r1_refinada=True), "u-nope")

    def test_la_huella_real_tiene_la_forma_que_el_rotulo_espera(self, universo):
        """El contrato entre los dos módulos. Si el equipo de datos cambiara
        el largo o el prefijo de la huella, el rótulo dejaría de parsearse y
        este test lo dice acá, no en producción."""
        assert es_huella(huella_universo(universo))
        assert es_huella(huella_universo(BASE))

    def test_una_version_sin_huella_sigue_siendo_legible(self):
        """Las filas `alias-v4` a secas siguen en la tabla y hay que poder
        resolverles la config para medir el delta contra ellas."""
        assert config_de_version("alias-v4") == ConfigMatcher(r1_refinada=True)
        assert universo_de_version("alias-v4") is None

    def test_ninguna_ablacion_se_rotula_alias_ni_con_huella(self):
        for config in CONFIGS_DE_PRUEBA[2:]:
            for huella in HUELLAS:
                assert not version_de_config(config, huella).startswith("alias-")


# --------------------------------------------------------------------------
# 4. El anti-join: universo nuevo ⇒ reprocesamiento completo
# --------------------------------------------------------------------------

class _FakeBQ:
    """Superficie de `google.cloud.bigquery` que usa `barrer_corrida`."""

    class ScalarQueryParameter:
        def __init__(self, name, tipo, value):
            self.name, self.type_, self.value = name, tipo, value

    class QueryJobConfig:
        def __init__(self, query_parameters=None):
            self.query_parameters = query_parameters or []


class _FakeClient:
    """Devuelve siempre las mismas respuestas: lo que se mide acá es con qué
    parámetro se las pidió y con qué rótulo salieron, no el anti-join de
    BigQuery."""

    class _Fila:
        def __init__(self, rid, run_id, texto):
            self.response_id, self.run_id, self.answer_text = rid, run_id, texto
            # Columnas que el SQL de `alias-v6` (el default) agrega: la
            # plataforma y las fuentes (ruido de Copilot) y nivel/categoría.
            self.platform, self.sources = "chatgpt", None
            self.level, self.category_id, self.brand_id = "category", None, None
            # `alias-v10`: el crudo, que el SQL trae solo en google_ai_mode.
            self.raw_item = None

    def __init__(self):
        self.params = []
        self.sql = []

    def query(self, sql, job_config=None):
        self.sql.append(sql)
        if job_config is not None:
            self.params.append(
                {p.name: p.value for p in job_config.query_parameters})
        filas = [self._Fila("resp-1", "alpha-v1-20260919",
                            "Compro en Jumbo y en Líder siempre")]

        class _R:
            def result(self_inner):
                return filas
        return _R()


def _corrida(brands, monkeypatch, *argv):
    """Corre `barrer_corrida` de verdad. Devuelve (rótulo buscado, rótulos
    escritos, SQL)."""
    from scripts import poblar_menciones as PM

    args = PM.parse_args(list(argv))
    escritas: list[dict] = []

    def _escribir(client, project, dataset, filas, tabla=None, **kw):
        escritas.extend(filas)
        return len(filas)

    monkeypatch.setattr(PM.MBQ, "escribir", _escribir)
    cli = _FakeClient()
    PM.barrer_corrida(args, cli, PM.construir_matcher(args, brands),
                      _FakeBQ, "alpha-v1-20260919")
    assert escritas, "la corrida tenía que escribir filas"
    return (cli.params[0]["matcher_version"],
            {f["matcher_version"] for f in escritas},
            cli.sql[0])


class TestElAntiJoinUsaElRotuloCompleto:

    def test_busca_exactamente_el_rotulo_que_escribe(self, universo, monkeypatch):
        """La condición de convergencia del job. Si buscara una cosa y
        escribiera otra, cada corrida reprocesaría todo y nunca terminaría de
        retomar."""
        buscado, escritos, _ = _corrida(universo, monkeypatch)
        assert escritos == {buscado}

    def test_el_rotulo_del_anti_join_lleva_la_huella(self, universo, monkeypatch):
        buscado, _, sql = _corrida(universo, monkeypatch)
        assert universo_de_version(buscado) == huella_universo(universo)
        # Y el rótulo pelado NO es lo que se busca: ese es el bug entero.
        assert buscado != "alias-v6"
        assert "matcher_version = @matcher_version" in sql

    def test_un_universo_nuevo_cambia_el_rotulo_que_se_busca(
            self, universo, monkeypatch):
        """El corazón del encargo: con el rótulo de config pelado, los dos
        universos habrían buscado `alias-v4`, el anti-join habría dado por
        hechas las 46.626 respuestas ya escritas, y las ~250 restantes
        habrían entrado con los alias nuevos bajo la etiqueta vieja.

        Rótulo distinto ⇒ el anti-join no encuentra nada ⇒ se reprocesa
        todo, que es lo correcto y lo que cuesta plata saber.
        """
        viejo, _, _ = _corrida(universo, monkeypatch)
        nuevo_universo = [dataclasses.replace(universo[0],
                                              aliases=[*universo[0].aliases,
                                                       "Alias Recién Agregado"]),
                          *universo[1:]]
        nuevo, _, _ = _corrida(nuevo_universo, monkeypatch)
        assert viejo != nuevo
        assert rotulo_de_version(viejo) == rotulo_de_version(nuevo) == "alias-v10"

    def test_pedir_una_huella_vieja_contra_un_yaml_nuevo_levanta(
            self, universo, monkeypatch):
        """El job tampoco deja «pedir X y escribir Y».

        Sin esta compuerta, correr `--matcher-version alias-v4+u-<viejo>`
        contra el YAML nuevo habría escrito en silencio bajo la huella nueva:
        el operador cree estar completando una corrida y está empezando otra.
        """
        ajena = huella_universo(BASE)
        with pytest.raises(ValueError, match="universo"):
            _corrida(universo, monkeypatch,
                     "--matcher-version", f"alias-v4+{ajena}")

    def test_la_huella_esperada_se_verifica_antes_de_tocar_bigquery(
            self, monkeypatch):
        """El procedimiento de un repoblado, fijado como compuerta.

        Derivar la huella cierra «rótulo nuevo sobre universo viejo». Lo que
        no cierra solo es el operador corriendo sobre un árbol que todavía no
        tiene el universo que cree: etiqueta correcta, árbol equivocado,
        140.000 filas. La defensa es escribir la huella esperada en la línea
        de comandos, y que el job levante **antes** de existir un cliente de
        BigQuery — si cerrara después, ya habría una conexión abierta y el
        siguiente paso sería escribir.
        """
        from google.cloud import bigquery

        from scripts import poblar_menciones as PM

        def prohibido(*a, **k):
            raise AssertionError(
                "se construyó un cliente de BigQuery antes de verificar la "
                "huella: la compuerta cerró tarde")

        monkeypatch.setattr(bigquery, "Client", prohibido)
        # Una huella bien formada que no es la de ningún árbol real.
        with pytest.raises(ValueError, match="universo"):
            PM.main(["--dry-run", "--matcher-version",
                     "alias-v4+u-000000000000"])

    def test_una_ablacion_tambien_lleva_la_huella(self, universo, monkeypatch):
        """Una corrida `exp:` corre sobre un inventario igual que cualquier
        otra, y su delta solo es comparable contra el mismo universo."""
        buscado, escritos, _ = _corrida(universo, monkeypatch,
                                        "--sin-reglas-ambiguas")
        assert escritos == {buscado}
        assert rotulo_de_version(buscado) == (
            "exp:sinr1+sinr2+r1refinada+ruido+solapes+categoria")
        assert universo_de_version(buscado) == huella_universo(universo)
