"""El universo declarado: que los números esperados de la maqueta sean los
mismos que declara C9, y que salgan de `config` y no de una copia local."""
from __future__ import annotations

import pytest

from segunlaia.api.maqueta.universe import SURFACES, Universe, _build_relations
from segunlaia.config import expected_questions_per_brand


class TestExpansionContraConfig:
    """La maqueta enumera instancias; `config` declara CUÁNTAS hay. Si las
    dos se separan, la maqueta pinta una matriz que no corresponde al
    conteo que el job verifica al cerrar (`verify_alpha_counts`). Este test
    es el pin entre ambas."""

    @pytest.mark.parametrize("platform", ["chatgpt", "perplexity"])
    def test_enumeracion_coincide_con_el_conteo_publico(self, universe, platform):
        surface = next(s for s in SURFACES if s.platform == platform)
        for brand in universe.brands:
            enumeradas = universe.instancias_de_marca(brand, surface)
            declaradas = expected_questions_per_brand(
                brand, universe.category_of(brand), universe.reactivos,
                no_search_capable=surface.brazo_sin_busqueda,
            )
            assert len(enumeradas) == declaradas, (
                f"{brand.brand_id} en {platform}: la maqueta enumera "
                f"{len(enumeradas)} instancias y config declara {declaradas}. "
                "La matriz de la ficha mostraría filas que el job no va a "
                "cosechar (o al revés)."
            )

    def test_las_instancias_enumeradas_son_unicas(self, universe):
        surface = next(s for s in SURFACES if s.platform == "chatgpt")
        brand = universe.brands_by_id["falabella"]
        ins = universe.instancias_de_marca(brand, surface)
        assert len(set(ins)) == len(ins)


class TestConteosDeC9:
    """Los conteos, escritos con su ARITMÉTICA a la vista.

    Son literales a propósito —derivarlos de `config` volvería el test una
    tautología— pero no son números mágicos: cada uno se puede recalcular a
    mano desde las tres cantidades del universo (604 marcas, 57 categorías,
    37 marcas en categorías que omiten `4.1-base`).

    **Se movieron el 2026-09-21** al retirarse el registro `periodistico`:
    por marca 21/20 → 18/17 con brazo, y 15/14 sin él. OJO al comparar con
    la tabla de C9 en `contracts.md`, que a esta fecha todavía muestra el
    mundo de cuatro registros: **`18/17` y `7.869` aparecen en las dos,
    significando cosas distintas** —allá son la columna SIN brazo, acá la
    columna CON brazo—. Comparar por el número y no por la columna hace
    concluir que coinciden.
    """

    # Con brazo de control: 18 por marca, 17 en las que omiten `4.1-base`.
    # 16/15 y 13/12 desde que la 2.1 va solo en base; eran 18/17 y 15/14.
    # Desde que minería, salmón y forestal preguntan 4.1 base como vecina, omiten 4.1-base 14 marcas y no 37; 30 desde los 16 gremios nuevos (2026-11-20 y 21).
    # 620 marcas preguntables y 59 rubros desde los rubros eléctricos: +15 marcas nuevas y `energia-electrica` partido en tres.
    # 677 con las 57 marcas de diciembre.
    CON_BRAZO = 677 * 16 - 30 + 59 * 4          # 10.802 + 236 = 11.038
    # Sin brazo: las mismas menos los 3 reactivos que se repreguntan sin
    # búsqueda, que solo corren en registro base.
    SIN_BRAZO = 677 * 13 - 30 + 59 * 4          # 8.771 + 236 = 9.007
    # Alcance acotado a las preguntas de categoría, registro base.
    SOLO_CATEGORIA = 59 * 4                     # 236

    def test_total_por_superficie(self, universe):
        esperado = {s.platform: universe.expected_for_surface(s)["total"]
                    for s in SURFACES}
        assert esperado == {
            "chatgpt": self.CON_BRAZO, "claude": self.CON_BRAZO,
            "gemini": self.CON_BRAZO,
            "google_ai_mode": self.SIN_BRAZO, "perplexity": self.SIN_BRAZO,
            # Sexta superficie (2026-09-21), la primera `scraped` y la
            # primera con ALCANCE ACOTADO: se le pidieron las preguntas de
            # categoría en registro base, nada más. Su esperado es lo
            # pedido, no el universo — medirla contra 6.528 la mostraría
            # rota estando completa.
            "copilot": self.SOLO_CATEGORIA,
        }, "C9 fija estos totales por superficie con n_runs=1."
        assert (self.CON_BRAZO, self.SIN_BRAZO) == (11038, 9007)
        # Y el universo completo de copilot sigue siendo visible: el
        # alcance acota el denominador, no borra el resto.
        cop = next(s for s in SURFACES if s.platform == "copilot")
        e = universe.expected_for_surface(cop)
        assert e["universo_completo"] == self.SIN_BRAZO
        assert e["fuera_del_alcance"] == self.SIN_BRAZO - self.SOLO_CATEGORIA

    def test_total_de_la_medicion(self, universe):
        """Lo PEDIDO. El universo completo se asevera aparte, abajo."""
        total = sum(universe.expected_for_surface(s)["total"] for s in SURFACES)
        assert total == (3 * self.CON_BRAZO + 2 * self.SIN_BRAZO
                         + self.SOLO_CATEGORIA) == 51364

    def test_el_universo_completo_no_se_pierde_al_acotar(self, universe):
        """El riesgo de la otra dirección: si acotar el alcance encogiera el
        denominador SIN dejar rastro, una superficie podría llegar a 100 %
        recortando lo que se le pide, y la pantalla no tendría cómo
        notarlo."""
        completo = sum(universe.expected_for_surface(s)["universo_completo"]
                       for s in SURFACES)
        fuera = sum(universe.expected_for_surface(s)["fuera_del_alcance"]
                    for s in SURFACES)
        pedido = sum(universe.expected_for_surface(s)["total"] for s in SURFACES)
        assert completo == 3 * self.CON_BRAZO + 3 * self.SIN_BRAZO == 60135
        assert pedido + fuera == completo

    def test_brazo_de_control_solo_en_tres_superficies(self, universe):
        con = {s.platform for s in SURFACES if s.brazo_sin_busqueda}
        assert con == {"chatgpt", "claude", "gemini"}

    def test_cada_superficie_sin_brazo_declara_SU_motivo(self, universe):
        """Tres superficies llegan a «no hay brazo» por causas distintas y
        el lector necesita cuál: si la ausencia es del producto o de cómo lo
        estamos mirando. Un «no aplica» pelado las presenta como el mismo
        hecho."""
        motivos = {s.platform: s.motivo_sin_brazo for s in SURFACES
                   if not s.brazo_sin_busqueda}
        assert set(motivos) == {"google_ai_mode", "perplexity", "copilot"}
        for plat, m in motivos.items():
            assert m and len(m) > 40, plat
        # Y son TRES textos distintos, no uno reusado tres veces.
        assert len(set(motivos.values())) == 3
        # Las que SÍ tienen brazo no inventan un motivo de ausencia.
        assert all(s.motivo_sin_brazo is None
                   for s in SURFACES if s.brazo_sin_busqueda)

    def test_la_maqueta_no_deriva_sus_superficies_de_las_listas_del_job(self):
        """La conflación que `models.PLATFORMS` advierte en su comentario.

        Hay TRES listas que se parecen y responden preguntas distintas:
        `models.PLATFORMS` (valores legales de la columna `platform`),
        `alpha_job.DEFAULT_PLATFORMS` (el set de la rutina, que excluye
        copilot por ser scraped) y esta tabla `SURFACES` (lo que la maqueta
        muestra, con su `method`).

        Iterar cualquiera de las dos primeras asumiendo `method="api"`
        inventa `copilot/api`, que no existe. Este test fija que la maqueta
        declara el PAR y no lo deduce.
        """
        from segunlaia import models
        from segunlaia import alpha_job

        pares = {(s.platform, s.method) for s in SURFACES}
        assert ("copilot", "scraped") in pares
        assert ("copilot", "api") not in pares, (
            "copilot/api no existe: se inventó una superficie que nadie midió")

        # Toda superficie usa un `platform` legal y un `method` legal...
        for plat, meth in pares:
            assert plat in models.PLATFORMS, plat
            assert meth in models.METHODS, meth
        # ...pero la maqueta NO es la lista de la rutina: copilot está fuera
        # del barrido por defecto y aun así se muestra, porque tiene datos.
        rutina = set(alpha_job.DEFAULT_PLATFORMS.split(","))
        assert "copilot" not in rutina
        assert {s.platform for s in SURFACES} - rutina == {"copilot"}

    def test_tamano_del_brazo_de_control(self, universe):
        for s in SURFACES:
            n = universe.expected_no_search_arm(s)
            # 3 reactivos sin búsqueda × 677 marcas preguntables.
            assert n == (2031 if s.brazo_sin_busqueda else 0), s.platform

    def test_universo(self, universe):
        # 726 = 654 + 15 eléctricas + 57 de diciembre; 60 = 58 − energía + 3.
        assert (len(universe.brands), len(universe.categories),
                len(universe.reactivos)) == (726, 60, 13)


class TestOmisiones:
    def test_dos_categorias_treinta_marcas(self, universe):
        """30 marcas desde los 16 gremios nuevos (2026-11-20 y 21). Eran 5 categorías y 37 marcas hasta que minería, salmón y forestal preguntan 4.1 base como vecina."""
        om = universe.omisiones()
        assert {c["category_id"] for c in om["categorias"]} == {
            "clubes-futbol", "gremios-asociaciones",
        }
        assert om["marcas_afectadas"] == 30

    def test_solo_omiten_cuatro_uno_base(self, universe):
        om = universe.omisiones()
        assert {x for c in om["categorias"] for x in c["omite"]} == {"4.1-base"}

    def test_la_omision_baja_el_conteo_de_la_marca(self, universe):
        surface = next(s for s in SURFACES if s.platform == "chatgpt")
        minera = next(b for b in universe.brands
                      if b.category_id == "gremios-asociaciones")
        sin_omision = next(
            b for b in universe.brands
            if not universe.categories_by_id[b.category_id].reactivos_omitidos)
        # 17 y 18 desde el retiro de `periodistico`; antes 20 y 21.
        assert universe.expected_brand_total(minera, surface) == 15
        assert universe.expected_brand_total(sin_omision, surface) == 16


class TestRelacionesMatrizFilial:
    """La relación sale de `marca_madre` (una referencia a otra marca del
    universo), nunca del texto `grupo`, que queda como dato histórico (C9)."""

    def test_los_tres_casos_declarados(self, universe):
        rel = universe.relation_of(universe.brands_by_id["alsea-chile"])
        assert rel["rol"] == "matriz"
        assert {f["brand_id"] for f in rel["filiales"]} == {
            "starbucks-chile", "burger-king-chile", "dominos-chile"}

        assert universe.relation_of(
            universe.brands_by_id["escondida"])["matriz"]["brand_id"] == "bhp-chile"
        assert universe.relation_of(
            universe.brands_by_id["arauco-premium-outlet"]
        )["matriz"]["brand_id"] == "parque-arauco"

    def test_arauco_forestal_no_se_confunde_con_parque_arauco(self, universe):
        """`Arauco` y `Parque Arauco` son dos marcas distintas, en categorías
        distintas: la forestal es filial de Empresas Copec (su madre
        declarada), no de Parque Arauco."""
        arauco = universe.relation_of(universe.brands_by_id["arauco"])
        assert arauco["rol"] == "filial"
        assert arauco["matriz"]["brand_id"] == "empresas-copec"
        assert arauco["filiales"] == []
        parque = universe.relation_of(universe.brands_by_id["parque-arauco"])
        assert parque["rol"] == "matriz"
        assert {f["brand_id"] for f in parque["filiales"]} == {"arauco-premium-outlet"}

    def test_el_grupo_historico_viaja_tal_cual(self, universe):
        """`grupo` es texto histórico: se declara, no se interpreta."""
        arauco = universe.brands_by_id["arauco"]
        assert arauco.grupo == "Grupo Angelini"
        assert universe.relation_of(arauco)["grupo"] == "Grupo Angelini"
        # Una marca sin madre ni filiales también conserva su grupo.
        rel = universe.relation_of(universe.brands_by_id["puma-chile"])
        assert rel["rol"] == "independiente" and rel["grupo"] == "Puma"

    def test_el_rol_es_matriz_si_tiene_filiales_y_filial_si_solo_tiene_madre(
            self, universe):
        """Hay varios niveles: `ccu` es filial de Quiñenco y
        matriz de seis cervezas y viñas. Es «matriz» (lo que importa a quien
        mira sus filiales) y `matriz` sigue trayendo a su madre. Antes una
        marca no podía ser las dos cosas porque la regla por texto no
        modelaba niveles."""
        for b in universe.brands:
            rel = universe.relation_of(b)
            if rel["filiales"]:
                assert rel["rol"] == "matriz", b.brand_id
            elif rel["matriz"]:
                assert rel["rol"] == "filial", b.brand_id
            else:
                assert rel["rol"] == "independiente", b.brand_id
        ccu = universe.relation_of(universe.brands_by_id["ccu"])
        assert ccu["rol"] == "matriz"
        assert ccu["matriz"]["brand_id"] == "quinenco"
        assert len(ccu["filiales"]) == 6

    def test_ninguna_marca_es_filial_de_si_misma(self, universe):
        for b in universe.brands:
            rel = universe.relation_of(b)
            assert b.brand_id not in {f["brand_id"] for f in rel["filiales"]}
            if rel["matriz"]:
                assert rel["matriz"]["brand_id"] != b.brand_id

    def test_no_hay_ciclos(self, universe):
        for b in universe.brands:
            visto, actual = {b.brand_id}, universe.relation_of(b)["matriz"]
            while actual:
                assert actual["brand_id"] not in visto, b.brand_id
                visto.add(actual["brand_id"])
                actual = universe.relation_of(
                    universe.brands_by_id[actual["brand_id"]])["matriz"]


class TestLaRelacionSaleDeMarcaMadreYNoDelTextoGrupo:
    """Los falsos positivos y negativos de la regla anterior (texto `grupo`
    contra nombre o alias, con tres guardas) eran de la regla y no del dato:
    AES, Teck, Ripley, CCU, la CChC... Con `marca_madre` cada uno resuelve por
    la referencia declarada. Estos son los mismos casos, ahora verdaderos."""

    def test_la_relacion_es_exactamente_marca_madre(self, universe):
        """Para TODA marca: su matriz es su `marca_madre` y sus filiales son
        las marcas que la nombran como madre. Ni una más, ni una menos."""
        hijas = {}
        for b in universe.brands:
            if b.marca_madre:
                hijas.setdefault(b.marca_madre, set()).add(b.brand_id)
        for b in universe.brands:
            rel = universe.relation_of(b)
            assert (rel["matriz"] or {}).get("brand_id") == b.marca_madre, b.brand_id
            assert {f["brand_id"] for f in rel["filiales"]} == hijas.get(
                b.brand_id, set()), b.brand_id

    def test_el_texto_grupo_no_interviene(self, universe):
        """Se reescribe `grupo` de TODAS las marcas con un valor sin sentido y
        las relaciones no se mueven. Mata cualquier regla que lo consulte,
        sea por igualdad, por subcadena o por alias."""
        from dataclasses import replace

        distorsionadas = [replace(b, grupo=f"grupo-{i % 3}")
                          for i, b in enumerate(universe.brands)]
        antes = _build_relations(universe.brands)
        despues = _build_relations(distorsionadas)
        assert antes and set(despues) == set(antes)
        for brand_id, rel in antes.items():
            assert despues[brand_id]["rol"] == rel["rol"]
            assert despues[brand_id]["matriz"] == rel["matriz"]
            assert despues[brand_id]["filiales"] == rel["filiales"]

    @pytest.mark.parametrize("marca,madre", [
        ("aes-andes", "aes"),                  # falso positivo del texto
        ("teck-quebrada-blanca", "teck"),      # falso positivo del texto
        ("banco-ripley", "ripley"),            # 'Ripley' vs 'Ripley Corp'
        ("cerveza-cristal", "ccu"),            # 'CCU' vs 'Quiñenco / Heineken'
        ("mutual-de-seguridad", "cchc"),       # 'CChC' vs el nombre largo
        ("banco-falabella", "grupo-falabella"),
        ("uber-eats", "uber"),
        ("didi-food", "didi"),
    ])
    def test_los_casos_que_la_regla_por_texto_resolvia_mal(
            self, universe, marca, madre):
        rel = universe.relation_of(universe.brands_by_id[marca])
        assert rel["rol"] == "filial"
        assert rel["matriz"]["brand_id"] == madre
        assert marca in {f["brand_id"]
                         for f in universe.relation_of(
                             universe.brands_by_id[madre])["filiales"]}

    def test_marcas_con_nombre_parecido_no_se_relacionan(self, universe):
        """Lo que una subcadena habría unido y los datos no declaran: `ist`
        (dentro de 'chrISTus'), `puma-chile` y el colegio `pumahue`."""
        assert universe.relation_of(
            universe.brands_by_id["ist"])["rol"] == "independiente"
        assert universe.relation_of(
            universe.brands_by_id["puma-chile"])["rol"] == "independiente"
        assert universe.relation_of(
            universe.brands_by_id["uc-christus"])["filiales"] == []


class TestGuardaDelB2BContraUnUniversoFUTURO:
    """Hueco encontrado por mutación (N1, 2026-09-21).

    `usa_b2b` tiene dos compuertas: el sujeto y que la instancia `4.1-base`
    EXISTA. La segunda no se puede falsar con el YAML de hoy, porque las 7
    categorías `empresa` y las 5 que omiten `4.1-base` son disjuntas. Los
    tests contra el universo real pasan con y sin esa compuerta.

    Así que se prueba con una categoría SINTÉTICA que es las dos cosas. Es
    el único modo de que la guarda sea evidencia y no decoración — y el
    escenario no es fantasía: basta que alguien agregue `4.1-base` a los
    omitidos de una categoría b2b para que la maqueta empiece a prometer un
    texto que nadie va a enviar.
    """

    def _categoria_empresa_que_omite(self, universe):
        from dataclasses import replace

        base = universe.categories_by_id["agencias-marketing"]
        return replace(base, category_id="sintetica",
                       reactivos_omitidos=("4.1-base",))

    def test_empresa_que_omite_4_1_base_NO_usa_b2b(self, universe):
        cat = self._categoria_empresa_que_omite(universe)
        assert cat.sujeto == "empresa"
        assert universe.usa_b2b(cat) is False, (
            "la categoría omite 4.1-base, así que la instancia que usaría "
            "texto_b2b no existe: prometerla en la UI sería mostrar una "
            "pregunta que nunca se envió ni se pagó.")

    def test_la_misma_categoria_sin_la_omision_SI_usa_b2b(self, universe):
        """El control del test de arriba: lo que cambia el resultado es la
        omisión, no otra cosa de la categoría sintética."""
        assert universe.usa_b2b(
            universe.categories_by_id["agencias-marketing"]) is True


class TestMarcaEjemploEsDeterminista:
    """Hueco encontrado por mutación (N4). El docstring de `marca_ejemplo`
    promete determinismo para que la UI no cambie entre recargas, y nada lo
    verificaba. Una justificación que nadie comprueba sobrevive al código
    que describe."""

    def test_devuelve_siempre_la_misma_marca(self, universe):
        cat = universe.categories_by_id["agencias-marketing"]
        elegidas = {universe.marca_ejemplo(cat).brand_id for _ in range(5)}
        assert len(elegidas) == 1

    def test_es_la_primera_por_brand_id(self, universe):
        for cid in ("agencias-marketing", "mineria", "banca"):
            cat = universe.categories_by_id[cid]
            esperada = min(
                b.brand_id for b in universe.brands_in_category(cid))
            assert universe.marca_ejemplo(cat).brand_id == esperada, cid

    def test_no_depende_del_orden_del_yaml(self, universe):
        """Si dependiera del orden de `brands.alpha.yaml`, regenerar la
        planilla cambiaría el ejemplo de la UI sin que nadie lo pidiera."""
        cat = universe.categories_by_id["agencias-marketing"]
        original = universe._brands_by_category[cat.category_id]
        try:
            universe._brands_by_category[cat.category_id] = list(
                reversed(original))
            assert universe.marca_ejemplo(cat).brand_id == min(
                b.brand_id for b in original)
        finally:
            universe._brands_by_category[cat.category_id] = original


class TestElSegundoSelectorNoEsUnControlMuerto:
    """El selector de marca ofrece las marcas de la categoría elegida.

    El riesgo que estos tests cubren no es que falle: es que quede
    ofreciendo UNA sola opción. Un dropdown de una opción se ve igual que
    uno que funciona, y la maqueta ya tuvo dos controles muertos (los
    filtros de audiencia y búsqueda en la vista de categorías, que allá se
    declaran en vez de fingir).
    """

    def test_cada_categoria_del_ejemplario_ofrece_mas_de_una_marca(
            self, universe):
        cats = universe.ejemplos_declarados()["categorias"]
        assert cats, "el ejemplario no declaró ninguna categoría"
        for c in cats:
            assert len(c["marcas"]) > 1, (
                f"{c['category_id']} ofrece {len(c['marcas'])} marca(s): el "
                "segundo selector sería un control muerto")

    def test_las_marcas_ofrecidas_son_las_del_universo_no_las_del_ejemplario(
            self, universe):
        for c in universe.ejemplos_declarados()["categorias"]:
            esperado = {b.brand_id
                        for b in universe.brands_in_category(c["category_id"])}
            assert {b["brand_id"] for b in c["marcas"]} == esperado
            # Y estrictamente MÁS que las del ejemplario: si fueran iguales,
            # el selector no habría agregado nada.
            assert len(c["marcas"]) > len(c["del_ejemplario"])

    def test_la_marca_del_ejemplario_esta_entre_las_ofrecidas(self, universe):
        """Si no estuviera, el selector partiría en una marca que su propio
        dropdown no lista."""
        for c in universe.ejemplos_declarados()["categorias"]:
            assert c["del_ejemplario"]
            ofrecidas = {b["brand_id"] for b in c["marcas"]}
            for bid in c["del_ejemplario"]:
                assert bid in ofrecidas

    def test_toda_marca_ofrecida_tiene_situacion_y_textos_renderizables(
            self, universe):
        """El selector ofrece 34 marcas; `situacion_de_ejemplo` y
        `ejemplo_de_reactivo` solo se habían ejercido sobre las cuatro del
        ejemplario. Una marca sin regulador o sin verbo de consumo reventaría
        recién al elegirla en pantalla."""
        for c in universe.ejemplos_declarados()["categorias"]:
            for b in c["marcas"]:
                sit = universe.situacion_de_ejemplo(b["brand_id"])
                assert sit["cubre"], b["brand_id"]
                assert sit["rol"] in ("matriz", "filial", "independiente")
                for r in universe.reactivos:
                    e = universe.ejemplo_de_reactivo(r, b["brand_id"])
                    assert e["textos"] or e["omitidos"], (
                        f"{b['brand_id']} / {r.reactivo_id}: ni texto ni "
                        "omisión declarada")


class TestLosDosCasosDePruebaDelSegundoSelector:
    """Las dos categorías que el operador pidió como prueba. Se verifica lo que la
    categoría DEMUESTRA, derivado del YAML, no la lista de marcas: una
    marca puede cambiar de rol y el ejemplo seguir siendo válido, o dejar
    de demostrar lo que promete sin que nadie se entere.
    """

    def test_mutuales_seguridad_cambia_el_verbo_y_usa_la_variante_b2b(
            self, universe):
        """Las cuatro marcas (el ISL entra en diciembre, 2026-12-03) están en
        una categoría que usa `texto_b2b` en el
        registro base de 4.1. Eso es lo que la categoría demuestra al
        recorrer su dropdown: el texto cambia de sujeto, no solo de nombre."""
        marcas = universe.brands_in_category("mutuales-seguridad")
        assert len(marcas) == 4
        r41 = next(r for r in universe.reactivos if r.reactivo_id == "4.1")
        for b in marcas:
            e = universe.ejemplo_de_reactivo(r41, b.brand_id)
            base = next(t for t in e["textos"] if t["registro"] == "base")
            assert "empresa" in base["texto"].lower(), (
                f"{b.brand_id}: 4.1 base no usó la variante para empresas")

    def test_mutuales_seguridad_tiene_los_tres_roles(self, universe):
        """Los tres roles que el operador pidió como prueba, ahora por `marca_madre`:
        `achs` es matriz (Hospital del Trabajador), `mutual-de-seguridad` es
        filial de la CChC, e `ist` no declara relación; tampoco el `isl`
        (organismo público, entra en diciembre, 2026-12-03)."""
        roles = {b.brand_id: universe.relation_of(b)["rol"]
                 for b in universe.brands_in_category("mutuales-seguridad")}
        assert roles == {
            "achs": "matriz",
            "ist": "independiente",
            "isl": "independiente",
            "mutual-de-seguridad": "filial",
        }

    def test_tiendas_departamento_contiene_el_caso_ripley(self, universe):
        """Ripley es matriz de Banco Ripley por referencia (su grupo textual,
        'Ripley Corp', ya no importa) y en la misma categoría hay una filial
        de verdad, Falabella, para que el dropdown muestre los dos casos."""
        marcas = {b.brand_id for b
                  in universe.brands_in_category("tiendas-departamento")}
        assert {"ripley", "falabella"} <= marcas
        ripley = universe.relation_of(universe.brands_by_id["ripley"])
        assert ripley["rol"] == "matriz"
        assert {f["brand_id"] for f in ripley["filiales"]} == {"banco-ripley"}
        falabella = universe.relation_of(universe.brands_by_id["falabella"])
        assert falabella["rol"] == "filial"
        assert falabella["matriz"]["brand_id"] == "grupo-falabella"
