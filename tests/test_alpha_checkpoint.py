"""Checkpoints de integridad por gasto acumulado.

Ninguna llamada a servicios pagados ni a BigQuery: la verificación es pura
(recibe las filas de agregación ya traídas) y el cliente de BQ es un doble.
"""
from pathlib import Path

import pytest

from segunlaia import alpha_checkpoint as ck
from segunlaia import alpha_job as aj
from segunlaia import config as cfg
from segunlaia.alpha_checkpoint import (
    AcumuladorDeGasto,
    CheckpointFailed,
    verificar_checkpoint,
)

DATA = Path(__file__).parent.parent / "data"
# Las 4 superficies de rutina, leídas del ejecutor para que el test no
# afirme un set que el código ya no usa.
ALPHA_JOB_PLATFORMS = [p for p in aj.DEFAULT_PLATFORMS.split(",") if p]
CHATGPT = ("chatgpt", "api")


@pytest.fixture(scope="module")
def alpha():
    return (cfg.load_alpha_brands(DATA / "brands.alpha.yaml"),
            cfg.load_alpha_categories(DATA / "categories.alpha.yaml"),
            cfg.load_reactivos(DATA / "reactivos.alpha.yaml"))


def _integridad(platform="chatgpt", method="api", filas=100, **overrides):
    fila = {
        "platform": platform, "method": method,
        "filas": filas, "response_ids_unicos": filas,
        "sin_reactivo_id": 0, "sin_registro": 0, "sin_web_search": 0,
        "sin_busqueda_con_fuentes": 0,
    }
    fila.update(overrides)
    return [fila]


class TestTablaDeCostos:
    def _costo(self, alpha, platforms, methods=("api",)):
        brands, categories, reactivos = alpha
        config = cfg.RunConfig(run_id="r", platforms=list(platforms),
                               methods=list(methods), n_runs=1)
        tasks = cfg.expand_alpha_tasks(config, brands, categories, reactivos)
        return len(tasks), sum(ck.costo_por_llamada(t.platform, t.method)
                               for t in tasks)

    def test_reproduce_la_tabla_de_precios_sobre_la_bateria_de_hoy(self, alpha):
        """El conteo de tareas por superficie de la batería y los precios
        de `COSTO_USD_POR_LLAMADA` (costo real medido el 2026-11-19 con los
        modelos v2). Si alguien edita la tabla y la desalinea, los
        checkpoints caerían en otro lado y nadie lo notaría."""
        brands, categories, reactivos = alpha
        config = cfg.RunConfig(run_id="r", platforms=ALPHA_JOB_PLATFORMS,
                               methods=["api"], n_runs=1)
        tasks = cfg.expand_alpha_tasks(config, brands, categories, reactivos)

        # Llamadas por superficie, contra la tabla del equipo.
        por_superficie = {}
        for t in tasks:
            por_superficie[t.platform] = por_superficie.get(t.platform, 0) + 1
        # Eran 9.862 y 8.050 antes de que Novandino entrara al catálogo:
        # +16 tareas con brazo de control, +13 sin él.
        # 10.126 y 8.266 desde los rubros eléctricos: +15
        # marcas (16 y 13 tareas cada una) y 2 rubros más (4 tareas cada uno).
        # 11.038 y 9.007 con las 57 marcas de diciembre: +57 × 16 y +57 × 13.
        assert por_superficie == {
            "claude": 11_038, "chatgpt": 11_038, "gemini": 11_038,
            "google_ai_mode": 9_007, "perplexity": 9_007}
        assert len(tasks) == 51_128  # 45.760 antes de los rubros eléctricos y las marcas de diciembre

        precios = {p: ck.costo_por_llamada(p, "api") for p in por_superficie}
        assert precios == pytest.approx({
            "claude": 0.0865, "chatgpt": 0.0979, "gemini": 0.0281,
            "google_ai_mode": 0.0100, "perplexity": 0.0052})

    def test_la_tabla_plana_sobreestima_por_el_brazo_sin_busqueda(self, alpha):
        """La tabla plana cobra de más, y la diferencia es el brazo sin
        búsqueda: una llamada SIN búsqueda es mucho más barata que una con
        búsqueda, porque no arrastra ~17.000 tokens de contenido web
        (§11.5). Un prorrateo cobraría eso aparte; esta tabla usa un precio
        plano por plataforma. El sesgo es **hacia arriba**, así que los
        checkpoints caen un poco ANTES de cada US$100 — se verifica de más,
        nunca de menos, que es la dirección segura para una defensa.

        ANTES (batería de 4 registros) esto se fijaba contra el prorrateo
        que el equipo había hecho para chatgpt. Ese literal ya no tiene referente: El equipo prorrateó la batería vieja, y
        no existe un número suyo para la de tres registros. Así que la
        comparación queda entre las DOS estimaciones calculadas acá — que es
        la propiedad que el test siempre quiso fijar (el signo del sesgo),
        sin depender de que alguien vuelva a prorratear a mano."""
        brands, categories, reactivos = alpha
        config = cfg.RunConfig(run_id="r", platforms=["chatgpt"],
                               methods=["api"], n_runs=1)
        tasks = cfg.expand_alpha_tasks(config, brands, categories, reactivos)
        sin_busqueda = [t for t in tasks if t.web_search is False]
        # El brazo de control NO cambió al sacar el registro: vive solo en
        # base (3 reactivos × 605 marcas), y `periodistico` no era base.
        assert len(sin_busqueda) == 2_031  # 3 × 677 marcas; 1.815 antes de los rubros eléctricos y las marcas de diciembre
        total = sum(ck.costo_por_llamada(t.platform, t.method) for t in tasks)
        assert total == pytest.approx(1_081, abs=5)  # 966 antes de los rubros eléctricos y las marcas de diciembre  # 763 antes de que la 2.1 va solo en base
        # Si al brazo sin búsqueda se le diera su precio real (US$ 0,0066
        # medido el 2026-11-19), el número baja: esa brecha ES la
        # sobreestimación. La tabla v2 es un promedio ponderado, así que
        # sobreestima poco, pero sigue hacia arriba en el brazo de control.
        con_busqueda = len(tasks) - len(sin_busqueda)
        prorrateado = con_busqueda * ck.costo_por_llamada("chatgpt", "api") \
            + len(sin_busqueda) * 0.0066
        assert prorrateado == pytest.approx(895, abs=10)  # 800 antes de los rubros eléctricos y las marcas de diciembre  # 647 antes de que la 2.1 fuera solo en base
        assert total > prorrateado, (
            "la tabla debería sobreestimar, no subestimar: el sesgo hacia "
            "arriba es lo que hace que los checkpoints verifiquen de más")

    def test_perplexity_tiene_precio_aunque_no_corra_en_rutina(self, alpha):
        """Quedó fuera del barrido por omisión al heredar el set del
        Experimento Lente de Audiencia, no por decisión. Su precio es el
        REAL reportado por su propia API (`usage.cost.total_cost`), no una
        estimación: si el equipo decide sumarla, entra por config y el costo ya
        está bien puesto."""
        n_sin, sin = self._costo(alpha, ALPHA_JOB_PLATFORMS)
        n_con, con = self._costo(alpha, [*ALPHA_JOB_PLATFORMS, "perplexity"])
        assert n_con - n_sin == 9_007  # 8.063 antes de los rubros eléctricos y las marcas de diciembre (2026-12-03)
        assert con - sin == pytest.approx(47, abs=2)  # 34 antes de que la 2.1 va solo en base

    def test_chatgpt_scraped_sigue_tabulado_aunque_este_fuera(self):
        """`METHODS=scraped` lo deja invocable para revalidar; sin precio,
        dispararía los checkpoints en el lugar equivocado."""
        assert ck.costo_por_llamada("chatgpt", "scraped") == pytest.approx(0.0138)

    def test_una_superficie_sin_precio_no_cuesta_cero(self, caplog):
        """Si costara 0 nunca dispararía un checkpoint: una superficie nueva
        sin tabular correría el barrido entero sin verificarse."""
        precio = ck.costo_por_llamada("plataforma-nueva", "api")
        assert precio > 0
        assert precio == ck.COSTO_USD_DESCONOCIDO


class TestAcumuladorDeGasto:
    def test_dispara_al_cruzar_cada_umbral(self):
        acc = AcumuladorDeGasto(umbral_usd=100.0)
        # Las cantidades salen del precio tabulado de claude, no de un
        # literal: así el test no se rompe cuando se actualiza la tabla.
        n100 = int(100 / ck.costo_por_llamada("claude", "api"))   # ~US$ 100
        assert acc.registrar("claude", "api", int(n100 * 0.9)) is False   # ~90
        assert acc.registrar("claude", "api", int(n100 * 0.2)) is True    # ~110
        assert acc.registrar("claude", "api", int(n100 * 0.1)) is False   # ~120
        assert acc.registrar("claude", "api", n100) is True               # ~220

    def test_un_trozo_que_cruza_dos_umbrales_dispara_una_vez(self):
        """Un checkpoint verifica el estado acumulado completo: correrlo dos
        veces seguidas gastaría consultas sin mirar nada nuevo."""
        acc = AcumuladorDeGasto(umbral_usd=100.0)
        n = int(350 / ck.costo_por_llamada("claude", "api")) + 1     # ~US$ 350
        assert acc.registrar("claude", "api", n) is True
        assert acc.checkpoints_hechos == 3
        assert acc.registrar("claude", "api", 1) is False

    def test_el_total_acumula_entre_superficies(self):
        acc = AcumuladorDeGasto()
        acc.registrar("gemini", "api", 1000)
        acc.registrar("claude", "api", 1000)
        assert acc.total_usd == pytest.approx(
            ck.costo_por_llamada("gemini", "api") * 1000
            + ck.costo_por_llamada("claude", "api") * 1000)


class TestTroceo:
    def test_ningun_sujeto_se_parte_entre_trozos(self, alpha):
        """Es lo que hace EXACTO el chequeo de registros completos: si una
        marca pudiera quedar a caballo de dos trozos, a mitad del barrido
        tendría 2 de sus 3 registros legítimamente y el checkpoint no podría
        distinguirlo de una fila perdida."""
        brands, categories, reactivos = alpha
        config = cfg.RunConfig(run_id="r", platforms=["claude"],
                               methods=["api"], n_runs=1)
        tasks = cfg.expand_alpha_tasks(config, brands, categories, reactivos)
        con, _ = aj.split_by_search_arm(tasks)
        trozo_de = {}
        for i, trozo in enumerate(aj.trozos_por_costo(con)):
            for t in trozo:
                sujeto = t.brand_id or t.category_id
                assert trozo_de.setdefault(sujeto, i) == i, (
                    f"el sujeto {sujeto} quedó partido entre trozos")

    def test_el_tamano_se_mide_en_dinero_no_en_tareas(self, alpha):
        """Las superficies difieren ~24× en costo por llamada. Con tamaño
        fijo en tareas, un trozo valdría US$ 0,11 en perplexity y US$ 3,83 en
        claude — la pérdida máxima ante una caída sería 35× peor en una que
        en otra."""
        brands, categories, reactivos = alpha
        caros, baratos = [], []
        for plataforma, destino in (("claude", caros), ("perplexity", baratos)):
            config = cfg.RunConfig(run_id="r", platforms=[plataforma],
                                   methods=["api"], n_runs=1)
            tasks = cfg.expand_alpha_tasks(config, brands, categories, reactivos)
            con, _ = aj.split_by_search_arm(tasks)
            precio = ck.costo_por_llamada(plataforma, "api")
            destino.extend(precio * len(t) for t in aj.trozos_por_costo(con))
        # En tareas son muy distintos; en dinero, comparables y acotados.
        assert max(caros) < aj.OBJETIVO_USD_POR_TROZO * 1.5
        assert max(baratos) < aj.OBJETIVO_USD_POR_TROZO * 1.5

    def test_cubre_todas_las_tareas_sin_perder_ni_duplicar(self, alpha):
        brands, categories, reactivos = alpha
        config = cfg.RunConfig(run_id="r", platforms=["gemini"],
                               methods=["api"], n_runs=1)
        tasks = cfg.expand_alpha_tasks(config, brands, categories, reactivos)
        con, _ = aj.split_by_search_arm(tasks)
        rearmado = [t for trozo in aj.trozos_por_costo(con) for t in trozo]
        assert len(rearmado) == len(con)
        assert {t.response_id for t in rearmado} == {t.response_id for t in con}

    def test_sin_tareas_no_hay_trozos(self):
        assert aj.trozos_por_costo([]) == []


class TestLosCincoChequeos:
    """Cada chequeo del equipo, visto fallar por separado."""

    def _verificar(self, integridad, registros=(), despachado=None,
                   esperados=None):
        return verificar_checkpoint(
            integridad, list(registros),
            despachado_por_superficie=despachado or {CHATGPT: 100},
            registros_esperados=esperados or {},
            gasto_usd=100.0, numero=1)

    def test_todo_cuadra_no_lanza(self):
        resumen = self._verificar(_integridad(filas=100))
        assert resumen["superficies"]["chatgpt/api"] == {
            "despachadas": 100, "persistidas": 100}

    def test_1_conteo_faltan_filas(self):
        with pytest.raises(CheckpointFailed, match="faltan 3"):
            self._verificar(_integridad(filas=97))

    def test_1_conteo_sobran_filas(self):
        with pytest.raises(CheckpointFailed, match="sobran 5"):
            self._verificar(_integridad(filas=105))

    def test_1_superficie_sin_ninguna_fila(self):
        """El caso que el troceo vuelve real: si BigQuery no tiene NADA para
        una superficie ya despachada, el mensaje tiene que decirlo así y no
        como 'faltan N'."""
        with pytest.raises(CheckpointFailed, match="NINGUNA fila"):
            self._verificar([])

    def test_2_response_id_colisionados(self):
        with pytest.raises(CheckpointFailed, match="colisión"):
            self._verificar(_integridad(filas=100, response_ids_unicos=98))

    @pytest.mark.parametrize("columna", ["reactivo_id", "registro", "web_search"])
    def test_4_columnas_alpha_con_nulos(self, columna):
        with pytest.raises(CheckpointFailed, match=f"{columna} NULL"):
            self._verificar(_integridad(filas=100, **{f"sin_{columna}": 7}))

    def test_5_el_brazo_sin_busqueda_trajo_fuentes(self):
        """La trampa de ruteo, comprobada en producción: si una fila
        web_search=false vuelve con fuentes, cayó en un provider con
        search=True."""
        with pytest.raises(CheckpointFailed, match="ruteo del brazo sin búsqueda"):
            self._verificar(_integridad(filas=100, sin_busqueda_con_fuentes=4))

    def test_3_registros_incompletos(self):
        esperados = {CHATGPT: {"4.1": {3: 386, 2: 37}}}
        observados = [{"platform": "chatgpt", "method": "api",
                       "reactivo_id": "4.1", "registros_por_marca": 3, "marcas": 385},
                      {"platform": "chatgpt", "method": "api",
                       "reactivo_id": "4.1", "registros_por_marca": 2, "marcas": 37}]
        with pytest.raises(CheckpointFailed, match="reactivo 4.1"):
            self._verificar(_integridad(filas=100), observados,
                            esperados=esperados)

    def test_3_registros_completos_pasan(self, alpha):
        """El histograma esperado sale de los YAML, no de una constante:
        4.1 da {3: 647, 2: 30} porque 30 marcas omiten su registro base
        (eran 37 hasta que minería, salmón y forestal preguntan 4.1 base como vecina)."""
        brands, categories, reactivos = alpha
        histograma = cfg.expected_registros_histogram(brands, categories, reactivos)
        assert histograma["4.1"] == {3: 647, 2: 30}  # +15 marcas eléctricas y +57 de diciembre (2026-12-03)
        observados = [
            {"platform": "chatgpt", "method": "api", "reactivo_id": rid,
             "registros_por_marca": n, "marcas": marcas}
            for rid, h in histograma.items() for n, marcas in h.items()
        ]
        self._verificar(_integridad(filas=100), observados,
                        esperados={CHATGPT: histograma})

    def test_el_mensaje_nombra_superficie_y_numeros(self):
        with pytest.raises(CheckpointFailed) as exc:
            self._verificar(_integridad(filas=90))
        mensaje = str(exc.value)
        assert "chatgpt/api" in mensaje
        assert "90" in mensaje and "100" in mensaje
        assert "aborta" in mensaje.lower()

    def test_acumula_todos_los_problemas_no_solo_el_primero(self):
        """Un checkpoint que reporta solo el primer fallo obliga a repetir
        el barrido una vez por problema."""
        with pytest.raises(CheckpointFailed) as exc:
            self._verificar(_integridad(filas=97, response_ids_unicos=95,
                                        sin_registro=2,
                                        sin_busqueda_con_fuentes=1))
        mensaje = str(exc.value)
        for esperado in ("faltan 3", "colisión", "registro NULL",
                         "ruteo del brazo sin búsqueda"):
            assert esperado in mensaje, f"falta {esperado!r} en el mensaje"


class TestConsultas:
    class _FakeClient:
        def __init__(self, integridad, registros):
            self._respuestas = [integridad, registros]
            self.calls = []

        def query(self, sql, job_config=None):
            self.calls.append({"sql": sql, "job_config": job_config})
            filas = self._respuestas.pop(0)

            class _R:
                def result(self_inner):
                    return iter(filas)
            return _R()

    def test_dos_consultas_parametrizadas_y_solo_agregacion(self):
        """Baratas por diseño: `GROUP BY`/`COUNTIF`/`COUNT(DISTINCT)`, sin
        traer una sola fila de datos. ~20 checkpoints × 2 consultas es ruido
        frente al costo del barrido."""
        client = self._FakeClient(_integridad(), [])
        integridad, registros = ck.consultar_checkpoint(
            client, "p", "segunlaia", "run-alpha-E")
        assert len(client.calls) == 2
        for call in client.calls:
            sql = call["sql"]
            assert "`p.segunlaia.raw_responses`" in sql
            assert "@run_id" in sql
            assert "GROUP BY" in sql
            assert "SELECT *" not in sql
            params = call["job_config"].query_parameters
            assert params[0].name == "run_id"
            assert params[0].value == "run-alpha-E"
        assert integridad and registros == []


class TestAcumuladorSeguroAnteConcurrencia:
    """Con las superficies en paralelo, varios hilos llaman a `registrar()`
    a la vez. Pedido explícito del operador: dos superficies cruzando el umbral a
    la vez no deben disparar dos checkpoints ni ninguno."""

    def test_no_se_pierden_sumas(self):
        """`total_usd += ...` es read-modify-write: sin lock se pierden
        sumas y el barrido creería haber gastado menos de lo que gastó."""
        import threading

        acc = AcumuladorDeGasto(umbral_usd=10 ** 9)   # que nunca dispare
        hilos = [threading.Thread(
            target=lambda: [acc.registrar("gemini", "api", 1) for _ in range(500)])
            for _ in range(8)]
        for h in hilos:
            h.start()
        for h in hilos:
            h.join()
        assert acc.total_usd == pytest.approx(
            ck.costo_por_llamada("gemini", "api") * 8 * 500)

    def test_cada_umbral_dispara_exactamente_una_vez(self):
        """El invariante que pidió el operador. Sin lock, dos hilos pueden leer el
        mismo `checkpoints_hechos` y devolver True los dos (dos checkpoints
        por el mismo umbral) o ninguno (umbral saltado sin verificar)."""
        import threading

        acc = AcumuladorDeGasto(umbral_usd=1.0)
        disparos = []
        lock = threading.Lock()

        def trabajar():
            for _ in range(200):
                if acc.registrar("gemini", "api", 10):   # US$ 0,076 por vuelta
                    with lock:
                        disparos.append(acc.checkpoints_hechos)

        hilos = [threading.Thread(target=trabajar) for _ in range(8)]
        for h in hilos:
            h.start()
        for h in hilos:
            h.join()

        umbrales_esperados = int(acc.total_usd // 1.0)
        assert len(disparos) == umbrales_esperados, (
            f"{len(disparos)} disparos para {umbrales_esperados} umbrales "
            f"cruzados (US$ {acc.total_usd:.2f})")
        # Y ninguno repetido: cada disparo corresponde a un umbral distinto.
        assert len(set(disparos)) == len(disparos), (
            f"umbral disparado dos veces: {sorted(disparos)}")

    def test_registrar_toma_el_lock_SIEMPRE(self):
        """Test DETERMINÍSTICO del lock, y existe por una razón concreta:
        los dos tests de arriba son probabilísticos. Una campaña de mutación
        quitó el lock (`with self._lock:` → `if True:`) y **los dos
        sobrevivieron** — con el GIL, 8 hilos × 500 sumas no pierden ninguna
        de forma confiable.

        Un test de carrera que no reproduce la carrera da falsa confianza,
        que es peor que no tenerlo. Éste no depende del scheduler: espía el
        lock y exige que se tome."""
        import threading

        class _LockEspia:
            def __init__(self):
                self._real = threading.Lock()
                self.entradas = 0

            def __enter__(self):
                self._real.acquire()
                self.entradas += 1
                return self

            def __exit__(self, *exc):
                self._real.release()
                return False

        acc = AcumuladorDeGasto(umbral_usd=1.0)
        espia = _LockEspia()
        acc._lock = espia
        acc.registrar("claude", "api", 10)
        acc.registrar("gemini", "api", 10)
        assert espia.entradas == 2, (
            "registrar() no tomó el lock: con superficies en paralelo se "
            "pierden sumas y un umbral puede dispararse dos veces o ninguna")


class TestPrecioDeCopilot:
    """Copilot entra como sexta superficie (scraped) con precio propio."""

    def test_el_precio_esta_tabulado_y_no_cae_al_desconocido(self):
        """0,0030 USD por llamada = US$ 3,00 por cada 1.000 búsquedas, el
        precio publicado del actor `apify/microsoft-copilot-search-scraper`.

        Que esté TABULADO importa aparte del valor: sin entrada propia,
        `costo_por_llamada` devuelve `COSTO_USD_DESCONOCIDO` (0,0550) y los
        checkpoints de esta superficie caerían ~18 veces antes de lo
        debido."""
        assert ck.COSTO_USD_POR_LLAMADA[("copilot", "scraped")] == 0.0030
        assert ck.costo_por_llamada("copilot", "scraped") == 0.0030
        assert ck.costo_por_llamada("copilot", "scraped") != \
            ck.COSTO_USD_DESCONOCIDO

    def test_es_la_superficie_mas_barata_de_las_seis(self):
        """Propiedad, no literal: si mañana alguien mueve un precio, esto
        dice si la afirmación 'la más barata' sigue siendo cierta."""
        assert min(ck.COSTO_USD_POR_LLAMADA.values()) == 0.0030
        assert min(ck.COSTO_USD_POR_LLAMADA,
                   key=ck.COSTO_USD_POR_LLAMADA.get) == ("copilot", "scraped")

    def test_copilot_no_mueve_el_costo_del_barrido_de_rutina(self):
        """Copilot es `scraped` y NO entra en `DEFAULT_PLATFORMS`, así que
        la rutina de 5 superficies api sigue costando lo mismo. Se fija para
        que agregar la superficie no se lea como un cambio de presupuesto
        que nadie autorizó."""
        assert "copilot" not in ALPHA_JOB_PLATFORMS

    def test_las_228_de_categoria_en_copilot_cuestan_68_centavos(self, alpha):
        """El arranque que pidió el equipo: 228 preguntas de categoría, registro
        base. El número sale de la expansión real, no escrito a mano."""
        brands, categories, reactivos = alpha
        config = cfg.RunConfig(run_id="r", platforms=["copilot"],
                               methods=["scraped"], n_runs=1)
        tasks = cfg.expand_alpha_tasks(config, brands, categories, reactivos)
        de_categoria = [t for t in tasks if t.level == "category"]
        # 236 = 59 rubros × 4 desde los rubros eléctricos (eran 228 = 57 × 4).
        assert len(de_categoria) == 236
        costo = sum(ck.costo_por_llamada(t.platform, t.method)
                    for t in de_categoria)
        assert costo == pytest.approx(0.71, abs=0.01)

    def test_la_superficie_completa_de_copilot_va_toda_con_busqueda(self, alpha):
        """Sin brazo de control, porque scraped no permite apagar la
        búsqueda; el precio por llamada lo fija `TestPrecioDeCopilot`."""
        brands, categories, reactivos = alpha
        config = cfg.RunConfig(run_id="r", platforms=["copilot"],
                               methods=["scraped"], n_runs=1)
        tasks = cfg.expand_alpha_tasks(config, brands, categories, reactivos)
        assert len(tasks) == 9_007  # 8.063 antes de los rubros eléctricos y las marcas de diciembre (2026-12-03)
        assert not [t for t in tasks if t.web_search is False]
