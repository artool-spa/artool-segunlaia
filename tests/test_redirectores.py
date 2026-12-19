"""Tests de `segunlaia/redirectores.py`.

SIN RED Y SIN BIGQUERY. El transporte del resolvedor se inyecta (`abrir`) y
el cliente de BQ es un doble: si algún test de este archivo llegara a tocar
la red, es un bug del test, no una dependencia aceptable.
"""
from __future__ import annotations

import pytest

from segunlaia.redirectores import (
    REDIRECTORES,
    Hallazgo,
    Resolucion,
    auditar_fuentes,
    dominio_de_fuente,
    dominio_de_url,
    es_envoltorio,
    es_terminal,
    filas_para_bq,
    redirector_de,
    resolver,
    LIMITE_PAYLOAD_BQ,
    resolver_en_lotes,
    resolver_jornada,
    resolver_muchas,
    sql_pendientes,
    tiene_forma_de_dominio,
)

# CASO REAL, copiado de `segunlaia.raw_responses` el 2026-09-22 (no
# inventado, no parafraseado). Procedencia:
#   response_id 46200dee767e1fbf5bd3218e599f7334befad970ea47205fe377290079d7277f
#   platform='gemini', method='api'
# `domain` quedó guardado como 'vertexaisearch.cloud.google.com' — el
# defecto que este módulo arregla, aquí en su forma original.
URL_REAL = (
    "https://vertexaisearch.cloud.google.com/grounding-api-redirect/"
    "AUZIYQGDkYmJaoUeQxjQpqrbA7swto6r-dvzjgl-QBfIdlc1-MePRpluzLKElUq6KAFTm3WC"
    "aknOr0Mj5kw7Sxe-8fq_v6YwgzhaSYt0NhQ7x8q7wRL7upf38XUXln7YVWc5JMMVYBEEl0q7PA=="
)
TITLE_REAL = "bcn.cl"
DOMINIO_GUARDADO_CON_EL_DEFECTO = "vertexaisearch.cloud.google.com"

# Fuente real del brazo `gemini/scraped` (actor de Apify): URL completa y
# `title` que es el título del artículo, NO un dominio. Es la fila que una
# regla "si es gemini, usa el title" habría arruinado.
URL_SCRAPED_REAL = (
    "https://www.rankia.cl/blog/mejores-depositos-a-plazo/"
    "3097703-mejores-bancos-chile-2026-ranking-comparativa"
)
TITLE_SCRAPED_REAL = "Mejores bancos de Chile en 2026: ranking y comparativa | Rankia"


class TestDominioDeFuente:
    def test_url_envuelta_toma_el_dominio_del_title_caso_real(self):
        """EL ARREGLO. Con la URL y el title tal como están en BigQuery, el
        dominio tiene que ser el sitio citado ('bcn.cl'), no el host del
        envoltorio. Si esto vuelve a dar el host de Google, el análisis de
        dominios de Gemini vuelve a ser un solo dominio con decenas de miles
        de citas: un defecto que se lee como hallazgo."""
        assert dominio_de_fuente(TITLE_REAL, URL_REAL) == "bcn.cl"
        assert dominio_de_fuente(TITLE_REAL, URL_REAL) != DOMINIO_GUARDADO_CON_EL_DEFECTO

    def test_url_directa_sigue_saliendo_de_la_url_no_del_title(self):
        """LA FRONTERA QUE PROTEGE A `gemini/scraped`. Misma plataforma, URL
        real: el dominio sale de la URL. Tomarlo del title daría el título
        del artículo en minúsculas — 1.382 fuentes buenas convertidas en
        basura, que es lo que pasa si la condición se ata a la plataforma en
        vez de a la forma de la URL."""
        assert dominio_de_fuente(TITLE_SCRAPED_REAL, URL_SCRAPED_REAL) == "rankia.cl"

    def test_url_directa_sin_www(self):
        assert dominio_de_fuente("lo que sea", "https://www.ejemplo.cl/x") == "ejemplo.cl"

    def test_envoltorio_con_title_que_no_es_dominio_deja_el_dominio_vacio(self):
        """No inventamos. Si la URL está envuelta y el title no es un
        dominio, el dominio queda VACÍO en vez de caer al host del
        envoltorio: un vacío se ve en cualquier agregado, mientras que el
        host del redirector es una respuesta falsa que pasa por buena. Hoy
        este caso no ocurre (0 de 37.046)."""
        assert dominio_de_fuente("Un titular cualquiera", URL_REAL) == ""
        assert dominio_de_fuente(None, URL_REAL) == ""

    def test_un_title_que_es_fragmento_de_ip_no_pasa_por_dominio(self):
        """CASO REAL aportado por el operador (2026-09-22), y una DECISIÓN, no un
        supuesto: 3 de las 37.046 fuentes envueltas de `gemini/api` traen
        `title='163.247.80'`. El `title` no siempre es un dominio limpio ni
        siquiera en el brazo api.

        Se resuelve dejando `domain` vacío, no inventándolo: un dominio
        inválido pero poblado es justo el defecto que este módulo cierra —
        pasa cualquier chequeo de presencia y contamina el agregado. La URL
        se conserva intacta, así que la fuente se rescata igual por
        `urls_resueltas`: se pierde el dominio, no la fuente. Y
        `auditar_fuentes` la cuenta como `envoltorio_sin_dominio` para que
        el vacío sea visible."""
        assert dominio_de_fuente("163.247.80", URL_REAL) == ""

    def test_el_title_se_normaliza_igual_que_un_netloc(self):
        assert dominio_de_fuente("WWW.LaTercera.com", URL_REAL) == "latercera.com"
        assert dominio_de_fuente("  sernac.cl  ", URL_REAL) == "sernac.cl"

    def test_url_vacia_o_none_no_revienta(self):
        assert dominio_de_fuente(None, None) == ""
        assert dominio_de_fuente("x", "") == ""


class TestFormaDeDominio:
    @pytest.mark.parametrize("texto", [
        "bcn.cl", "latercera.com", "fne.gob.cl", "es.wikipedia.org",
        "superdesalud.gob.cl", "b-c-i.cl",
        # Titles REALES de `gemini/api` con etiquetas numéricas al principio.
        # Solo el TLD tiene que ser alfabético; exigirlo en todas las
        # etiquetas rechazaría estos cinco, que son dominios perfectamente
        # buenos. Copiados de la tabla el 2026-09-22.
        "13.cl", "1ta.cl", "10-ranking.org", "20minutos.es", "247wallst.com",
        "xn--fiqs8s.com",   # punycode: el TLD sigue siendo alfabético
    ])
    def test_dominios_reales_de_la_tabla_pasan(self, texto):
        assert tiene_forma_de_dominio(texto)

    @pytest.mark.parametrize("texto", [
        TITLE_SCRAPED_REAL,
        "Radiografía del sistema bancario",       # sin punto
        "Informe CMF. Bancos 2026",               # punto, pero con espacios
        # HUECO ENCONTRADO POR MUTACIÓN (2026-09-22): con espacios sueltos
        # en la clase de caracteres, los casos de arriba seguían fallando
        # (todos tienen el espacio JUSTO DESPUÉS del punto, donde el regex
        # exige alfanumérico igual). Este es el que distingue: un dominio
        # seguido del nombre del sitio, que es la forma en que un title
        # "casi dominio" se colaría como dominio.
        "bcn.cl Biblioteca del Congreso Nacional",
        # CASO REAL aportado por el operador (2026-09-22): 3 fuentes de `gemini/api`
        # traen esto como `title`. Es un fragmento de IP, no un dominio.
        # Sin el TLD alfabético pasaba como dominio y producía un `domain`
        # inválido en silencio — poblado y plausible, que es lo peor.
        "163.247.80",
        "163.247.80.12",
        "8.8.8.8",
        "https://bcn.cl/algo",                    # es una URL, no un dominio
        "bcn.cl/leyes",                           # tiene ruta
        "", None, "   ", ".", "cl", "-mal.cl", "mal-.cl",
    ])
    def test_lo_que_no_es_dominio_no_pasa(self, texto):
        assert not tiene_forma_de_dominio(texto)


class TestRegistro:
    def test_el_prefijo_de_gemini_esta_declarado(self):
        r = redirector_de(URL_REAL)
        assert r is not None and r.superficie == "gemini/api"
        assert r.dominio_en == "title"

    def test_una_url_normal_no_es_envoltorio(self):
        assert not es_envoltorio(URL_SCRAPED_REAL)
        assert not es_envoltorio("https://www.cmfchile.cl/institucional/x.php")
        assert not es_envoltorio(None)

    def test_el_prefijo_ancla_al_inicio_no_es_un_substring(self):
        """El prefijo se compara con `startswith`, no con `in`.

        HUECO ENCONTRADO POR MUTACIÓN (2026-09-22): este test existía con
        dos casos de host parecido —`...google.com.evil.cl/...` y
        `https://otro.cl/vertexaisearch.../...`— y su nombre prometía cubrir
        el caso "substring". Ninguno de los dos LO ERA (el prefijo incluye
        `https://` y la barra final del host), así que cambiar `startswith`
        por `in` dejaba el test en verde. La justificación era falsa y
        sobrevivía al código que decía describir. Se agrega el caso que sí
        distingue: el prefijo entero aparece, pero no al principio."""
        # Sí es un substring del prefijo completo, y NO es un envoltorio:
        # es un tercero que lo lleva como parámetro.
        assert not es_envoltorio(
            "https://phishing.cl/?r=https://vertexaisearch.cloud.google.com"
            "/grounding-api-redirect/AUZIYQ")
        assert not es_envoltorio(
            "https://vertexaisearch.cloud.google.com.evil.cl/grounding-api-redirect/x")
        assert not es_envoltorio(
            "https://otro.cl/vertexaisearch.cloud.google.com/grounding-api-redirect/x")

    def test_toda_entrada_del_registro_declara_su_porque(self):
        """El registro es el punto de extensión: una entrada sin explicación
        es una entrada que nadie va a poder evaluar en seis meses."""
        for r in REDIRECTORES:
            assert r.prefijo.startswith("https://")
            assert r.superficie and r.por_que
            assert r.dominio_en in (None, "title", "icono")
            assert r.metodo in ("HEAD", "GET")


class _Transporte:
    """Doble del transporte HTTP. Registra TODO lo que se le pide, para
    poder afirmar no solo qué se pidió sino qué NO."""

    def __init__(self, respuestas: dict, revienta: Exception | None = None):
        self.respuestas = respuestas
        self.revienta = revienta
        self.pedidas: list[str] = []

    def __call__(self, url: str, timeout: float):
        self.pedidas.append(url)
        if self.revienta is not None:
            raise self.revienta
        return self.respuestas[url]


DESTINO = "https://www.bcn.cl/leychile/navegar?idNorma=1234"


class TestResolver:
    def test_no_pide_el_destino_final_solo_el_redirector(self):
        """PROPIEDAD INNEGOCIABLE: pedimos la `Location` al redirector y ahí
        paramos. Seguir la redirección significaría descargar la página del
        sitio citado — somos un medidor, no un crawler, y 37.800 descargas
        no solicitadas a medios chilenos es un problema distinto del que
        vinimos a resolver. Se afirma por AUSENCIA y en su propio test: el
        destino no puede aparecer entre lo pedido, ni una sola vez."""
        t = _Transporte({URL_REAL: (302, DESTINO)})
        r = resolver(URL_REAL, abrir=t)
        assert r.url_final == DESTINO and r.estado == "ok"
        assert t.pedidas == [URL_REAL]
        assert DESTINO not in t.pedidas

    def test_el_transporte_real_usa_HEAD_y_no_sigue_redirecciones(self):
        """El doble de arriba prueba el contrato de `resolver`, no el del
        transporte real. Esto fija el transporte real sin abrir un socket:
        se le da un handler falso y se mira qué Request construyó."""
        import email
        import io
        import urllib.request
        import urllib.response

        from segunlaia.redirectores import _head_sin_seguir

        vistos = []

        # Subclase de HTTPSHandler a propósito: `build_opener` omite el
        # handler por defecto cuando se le pasa una subclase suya. Con un
        # BaseHandler suelto el handler real sobrevive y el test ABRE UN
        # SOCKET de verdad — pasó en el primer intento y se vio porque
        # `vistos` quedó vacío.
        #
        # DEVUELVE una respuesta 302, no lanza HTTPError. HUECO ENCONTRADO
        # POR MUTACIÓN (2026-09-22): con un espía que LANZA, urllib nunca
        # entra a su capa de redirección, así que quitar `_NoSeguir` no
        # cambiaba nada y el mutante sobrevivía — el test afirmaba "no sigue
        # redirecciones" sin poder verlo. Devolviendo la respuesta, el
        # handler por defecto SÍ seguiría el `Location` y `vistos` tendría
        # dos entradas.
        class _Espia(urllib.request.HTTPSHandler):
            def https_open(self, req):
                vistos.append(req)
                resp = urllib.response.addinfourl(
                    io.BytesIO(b""),
                    email.message_from_string(f"Location: {DESTINO}\n"),
                    req.full_url, 302)
                resp.msg = "Found"   # urllib lo lee al procesar la respuesta
                return resp

        original = urllib.request.build_opener

        def build_opener_espiado(*handlers):
            return original(_Espia(), *handlers)

        urllib.request.build_opener = build_opener_espiado
        try:
            codigo, location = _head_sin_seguir(URL_REAL, timeout=1)
        finally:
            urllib.request.build_opener = original

        assert [r.get_method() for r in vistos] == ["HEAD"]
        assert [r.full_url for r in vistos] == [URL_REAL]
        assert (codigo, location) == (302, DESTINO)

    def test_un_404_se_declara_no_se_pierde(self):
        t = _Transporte({URL_REAL: (404, None)})
        assert resolver(URL_REAL, abrir=t).estado == "http_404"

    def test_un_timeout_se_declara_como_timeout(self):
        t = _Transporte({}, revienta=TimeoutError("se acabó"))
        r = resolver(URL_REAL, abrir=t)
        assert r.estado == "timeout" and r.url_final is None

    def test_un_error_de_red_cualquiera_se_declara_y_no_propaga(self):
        """Una excepción suelta mataría el lote entero y con él las miles de
        URLs ya resueltas en memoria. Cada URL responde por sí sola."""
        t = _Transporte({}, revienta=ConnectionResetError("peer"))
        r = resolver(URL_REAL, abrir=t)
        assert r.estado == "error_ConnectionResetError" and r.url_final is None

    def test_200_sin_redireccion_no_es_lo_mismo_que_error(self):
        t = _Transporte({URL_REAL: (200, None)})
        assert resolver(URL_REAL, abrir=t).estado == "sin_redireccion"

    def test_300_sin_location_se_distingue_de_ok(self):
        t = _Transporte({URL_REAL: (302, None)})
        r = resolver(URL_REAL, abrir=t)
        assert r.estado == "redireccion_sin_destino" and r.url_final is None

    def test_resolver_muchas_conserva_el_orden(self):
        urls = [f"{URL_REAL}#{i}" for i in range(20)]
        t = _Transporte({u: (302, f"{DESTINO}?i={i}") for i, u in enumerate(urls)})
        out = resolver_muchas(urls, abrir=t, hilos=8)
        assert [r.url_redirectora for r in out] == urls
        assert [r.url_final for r in out] == [f"{DESTINO}?i={i}" for i in range(20)]

    def test_resolver_muchas_sin_urls_no_toca_el_transporte(self):
        t = _Transporte({})
        assert resolver_muchas([], abrir=t) == []
        assert t.pedidas == []


class TestReintentos:
    @pytest.mark.parametrize("estado", ["ok", "sin_redireccion", "http_404", "http_410"])
    def test_lo_respondido_no_se_vuelve_a_pedir(self, estado):
        assert es_terminal(estado)

    @pytest.mark.parametrize("estado", ["timeout", "error_ConnectionResetError", "http_503"])
    def test_lo_transitorio_si_se_vuelve_a_pedir(self, estado):
        """Perder una fuente por un blip de red sería el mismo descarte
        silencioso que declaramos el estado para evitar."""
        assert not es_terminal(estado)

    def test_un_429_es_transitorio(self):
        """429 es «demasiadas peticiones», no una respuesta del redirector:
        si Google limita al resolver los goto (miles por corrida), marcarlo
        terminal perdería esas fuentes para siempre."""
        assert not es_terminal("http_429")

    def test_el_sql_de_pendientes_vuelve_a_pedir_un_429(self):
        sql = sql_pendientes("proj", "ds")
        assert "estado != 'http_429'" in sql


class _ClienteBQ:
    """Doble del cliente de BigQuery. No habla con nadie: registra el SQL y
    devuelve lo que el test le ponga."""

    def __init__(self, pendientes: list[str]):
        self._pendientes = pendientes
        self.sql: list[str] = []
        self.insertadas: list[dict] = []
        self.llamadas_insert = 0
        self.pesos: list[int] = []
        self.falla_en_llamada: int | None = None

    def query(self, sql):
        self.sql.append(sql)
        filas = [{"url": u} for u in self._pendientes] if "SELECT DISTINCT" in sql else []

        class _Job:
            def result(self_inner):
                return filas
        return _Job()

    def insert_rows_json(self, tabla, filas):
        """Replica el límite REAL de `insertAll`: BigQuery rechaza la
        petición entera sobre 10 MB, no las filas que sobran. Que el doble
        lo imite es lo que hace que el test signifique algo — si solo
        contara llamadas, un lote gigante pasaría en verde acá y fallaría
        en producción, que es exactamente lo que pasó."""
        import json as _json
        self.llamadas_insert += 1
        peso = len(_json.dumps(filas, ensure_ascii=False).encode())
        self.pesos.append(peso)
        if peso > LIMITE_PAYLOAD_BQ:
            raise RuntimeError(
                f"400 Request payload size exceeds the limit: "
                f"{LIMITE_PAYLOAD_BQ} bytes (payload: {peso})")
        if self.falla_en_llamada == self.llamadas_insert:
            return [{"index": 0, "errors": ["simulado"]}]
        self.insertadas.extend(filas)
        return []


class TestIdempotencia:
    def test_solo_pide_lo_que_no_tiene_respuesta_terminal(self):
        sql = sql_pendientes("proj", "ds")
        assert "LEFT JOIN" in sql and "IS NULL" in sql
        for estado in ("ok", "sin_redireccion", "redireccion_sin_destino"):
            assert f"'{estado}'" in sql
        assert "http_4" in sql          # los 4xx tampoco se reintentan
        assert "'timeout'" not in sql   # los transitorios SÍ vuelven

    def test_el_sql_de_pendientes_filtra_por_los_prefijos_declarados(self):
        # Modificado 2026-11-17: los opcionales (google.com/goto) solo entran
        # con `incluir_opcionales`; ver TestResolucionGotoOpcional.
        sql = sql_pendientes("proj", "ds", incluir_opcionales=True)
        for r in REDIRECTORES:
            assert f"STARTS_WITH(s.url, '{r.prefijo}')" in sql
        sql = sql_pendientes("proj", "ds")
        for r in REDIRECTORES:
            assert (f"STARTS_WITH(s.url, '{r.prefijo}')" in sql) == r.resolver_por_defecto

    def test_una_jornada_sin_pendientes_no_pide_nada_ni_escribe(self):
        """Idempotencia de verdad: la segunda corrida seguida no debe
        generar ni una petición ni una fila."""
        c, t = _ClienteBQ([]), _Transporte({})
        assert resolver_jornada(c, "proj", "ds", abrir=t) == {}
        assert t.pedidas == []
        # HUECO ENCONTRADO POR MUTACIÓN (2026-09-22): el test afirmaba "ni
        # una petición ni una fila" mirando solo `insertadas`, que queda
        # vacía tanto si no se llama a BigQuery como si se le manda una
        # lista vacía. Quitar el corte temprano sobrevivía. Lo que se
        # promete es que NO SE LLAMA.
        assert c.llamadas_insert == 0

    def test_una_jornada_con_pendientes_resuelve_y_escribe_el_estado(self):
        c = _ClienteBQ([URL_REAL, URL_REAL + "b"])
        t = _Transporte({URL_REAL: (302, DESTINO), URL_REAL + "b": (404, None)})
        assert resolver_jornada(c, "proj", "ds", abrir=t) == {"ok": 1, "http_404": 1}
        assert sorted(t.pedidas) == sorted([URL_REAL, URL_REAL + "b"])
        assert DESTINO not in t.pedidas
        por_url = {f["url_redirectora"]: f for f in c.insertadas}
        assert por_url[URL_REAL]["url_final"] == DESTINO
        assert por_url[URL_REAL + "b"]["estado"] == "http_404"
        assert por_url[URL_REAL + "b"]["url_final"] is None

    def test_la_jornada_crea_la_tabla_antes_de_consultarla(self):
        c = _ClienteBQ([])
        resolver_jornada(c, "proj", "ds", abrir=_Transporte({}))
        assert "CREATE TABLE IF NOT EXISTS" in c.sql[0]

    def test_si_bigquery_rechaza_filas_la_jornada_falla_fuerte(self):
        """Un `insert_rows_json` que devuelve errores y nadie los mira son
        fuentes perdidas con la corrida en verde."""
        c = _ClienteBQ([URL_REAL])
        c.insert_rows_json = lambda tabla, filas: [{"index": 0, "errors": ["x"]}]
        with pytest.raises(RuntimeError, match="rechazó"):
            resolver_jornada(c, "proj", "ds",
                             abrir=_Transporte({URL_REAL: (302, DESTINO)}))

    def test_un_rezago_grande_se_escribe_en_varias_llamadas(self):
        """INCIDENTE REAL (2026-09-21/22). El script original acumulaba
        las 35.800 resoluciones y las mandaba en UNA llamada. `insertAll`
        rechaza la petición ENTERA sobre 10 MB, así que se resolvieron las
        35.800 —gastando red y quemando redirectores efímeros— y no se
        guardó ninguna. El recurrente repitió el fallo nueve veces esa
        noche sin que nada avisara.

        El doble impone el mismo límite que BigQuery: si esto se escribiera
        de una sola vez, el test REVIENTA con el mismo 400."""
        n = 40_000
        urls = [f"{URL_REAL}#{i}" for i in range(n)]
        c = _ClienteBQ(urls)
        t = _Transporte({u: (302, f"{DESTINO}?i={i}") for i, u in enumerate(urls)})

        resultado = resolver_jornada(c, "proj", "ds", abrir=t, hilos=4)

        assert resultado == {"ok": n}
        assert len(c.insertadas) == n          # no se perdió ninguna
        assert c.llamadas_insert > 1           # no fue una sola llamada
        assert max(c.pesos) <= LIMITE_PAYLOAD_BQ
        # Y que de verdad habría reventado en una sola: la suma pesa más
        # que el límite. Sin esto el test pasaría con 40.000 filas livianas
        # y no probaría nada.
        assert sum(c.pesos) > LIMITE_PAYLOAD_BQ

    def test_lo_ya_escrito_sobrevive_a_un_fallo_a_mitad_de_camino(self):
        """Escribir por lotes no sirve de nada si al fallar se pierde lo
        anterior. El primer lote tiene que quedar guardado, porque el
        anti-join hace que la corrida siguiente pida solo el resto."""
        urls = [f"{URL_REAL}#{i}" for i in range(5)]
        c = _ClienteBQ(urls)
        c.falla_en_llamada = 3
        t = _Transporte({u: (302, DESTINO) for u in urls})
        with pytest.raises(RuntimeError, match="tras escribir 2 con éxito"):
            resolver_jornada(c, "proj", "ds", abrir=t, tamano_lote=1, hilos=2)
        assert len(c.insertadas) == 2          # los dos primeros, a salvo
        assert c.llamadas_insert == 3

    def test_se_escribe_MIENTRAS_se_resuelve_no_despues_de_resolver_todo(self):
        """Por qué `resolver_en_lotes` es un generador y no una lista que se
        corta al final. Cortar al final ya evita el 400, pero si el proceso
        muere DURANTE la resolución —que es la fase larga: 35.800 URLs por
        red— no se guardó nada. Escribiendo a medida que avanza, lo resuelto
        antes de la caída queda en la tabla y el anti-join hace que la
        corrida siguiente pida solo el resto.

        Se simula con una interrupción real (`KeyboardInterrupt`, que
        `resolver` NO atrapa: solo atrapa `Exception`)."""
        urls = [f"{URL_REAL}#{i}" for i in range(10)]

        class _SeMuereALaMitad:
            def __init__(self):
                self.pedidas = []

            def __call__(self, url, timeout):
                self.pedidas.append(url)
                if url == urls[6]:
                    raise KeyboardInterrupt("proceso muerto a mitad de camino")
                return (302, DESTINO)

        c, t = _ClienteBQ(urls), _SeMuereALaMitad()
        with pytest.raises(KeyboardInterrupt):
            resolver_jornada(c, "proj", "ds", abrir=t, tamano_lote=3, hilos=1)

        # Con la versión que escribe al final: 0 filas. Con ésta: las del
        # dos primeros lotes (la jornada encola un lote a la vez), ya a salvo.
        assert len(c.insertadas) == 6
        assert c.llamadas_insert == 2

        # EL BORDE, explícito para que nadie lo lea como un error: el lote
        # EN CURSO al momento de la caída se pierde. Se resolvió (se gastó
        # la red) pero no se alcanzó a emitir. Es trabajo rehecho, no dato
        # perdido —el anti-join lo vuelve a pedir— y `tamano_lote` es
        # justamente la cota de ese peor caso.
        assert len(t.pedidas) > len(c.insertadas)

    def test_el_corte_es_por_bytes_y_no_solo_por_filas(self):
        """Contar filas es una proporción medida (~350 B), no una garantía:
        `url_final` no tiene largo acotado. Con destinos largos el lote se
        corta ANTES de llegar al tope de filas, o el límite de bytes no
        estaría haciendo nada."""
        urls = [f"{URL_REAL}#{i}" for i in range(50)]
        largo = "https://ejemplo.cl/" + "x" * 5_000
        t = _Transporte({u: (302, largo) for u in urls})
        lotes = list(resolver_en_lotes(urls, abrir=t, hilos=2,
                                       tamano_lote=1000, limite_bytes=20_000))
        assert len(lotes) > 1
        assert all(len(l) < 1000 for l in lotes)
        assert sum(len(l) for l in lotes) == 50

    def test_los_lotes_conservan_el_orden_y_no_pierden_ni_duplican(self):
        urls = [f"{URL_REAL}#{i}" for i in range(25)]
        t = _Transporte({u: (302, f"{DESTINO}?i={i}") for i, u in enumerate(urls)})
        lotes = list(resolver_en_lotes(urls, abrir=t, hilos=4, tamano_lote=7))
        assert [len(l) for l in lotes] == [7, 7, 7, 4]
        assert [r.url_redirectora for l in lotes for r in l] == urls

    def test_una_fila_mas_pesada_que_el_limite_sale_sola_y_no_cuelga(self):
        """Sin la guarda `lote and`, una fila que por sí sola supera el
        límite haría un yield vacío por vuelta y el generador no avanzaría
        nunca. Sale sola y que la rechace BigQuery con su mensaje."""
        urls = [f"{URL_REAL}#{i}" for i in range(3)]
        t = _Transporte({u: (302, "https://x.cl/" + "y" * 1000) for u in urls})
        lotes = list(resolver_en_lotes(urls, abrir=t, hilos=2,
                                       tamano_lote=100, limite_bytes=10))
        assert [len(l) for l in lotes] == [1, 1, 1]

    def test_las_filas_tienen_las_cuatro_columnas_de_la_tabla(self):
        filas = filas_para_bq([Resolucion(URL_REAL, DESTINO, "ok")], ahora="2026-09-22 10:00:00")
        assert filas == [{"url_redirectora": URL_REAL, "url_final": DESTINO,
                          "estado": "ok", "resuelto_en": "2026-09-22 10:00:00"}]


def _fila(platform, method, sources):
    return {"platform": platform, "method": method, "sources": sources}


def _fuentes(dominios, url="https://x.cl/a"):
    return [{"title": d, "url": url, "domain": d, "position": i}
            for i, d in enumerate(dominios, start=1)]


class TestGuarda:
    def test_una_superficie_con_un_solo_dominio_dispara(self):
        """LA GUARDA QUE FALTÓ. Este defecto vivió desde el primer día y lo
        encontró una persona mirando un agregado, no la suite. Reproduce el
        estado previo al arreglo: gemini/api con `domain` poblado —así que
        pasaba cualquier chequeo de presencia— y siempre el mismo."""
        filas = [_fila("gemini", "api", _fuentes([DOMINIO_GUARDADO_CON_EL_DEFECTO] * 100))]
        tipos = [h.tipo for h in auditar_fuentes(filas)]
        assert "dominio_concentrado" in tipos

    def test_el_mensaje_nombra_el_dominio_culpable(self):
        """Un hallazgo que no dice QUÉ dominio obliga a rehacer la consulta
        a mano para entenderlo."""
        filas = [_fila("gemini", "api", _fuentes([DOMINIO_GUARDADO_CON_EL_DEFECTO] * 100))]
        h = [x for x in auditar_fuentes(filas) if x.tipo == "dominio_concentrado"][0]
        assert DOMINIO_GUARDADO_CON_EL_DEFECTO in h.detalle
        assert "gemini/api" in str(h)

    def test_una_superficie_sana_no_dispara(self):
        """perplexity reparte 8.911 dominios en 173.552 fuentes; claude,
        5.471. Una guarda que también grita con estas es una guarda que
        alguien apaga."""
        filas = [_fila("perplexity", "api", _fuentes([f"medio{i}.cl" for i in range(200)]))]
        assert auditar_fuentes(filas) == []

    def test_una_muestra_chica_no_dispara_por_azar(self):
        """Con 3 fuentes, que las 3 compartan dominio no significa nada."""
        filas = [_fila("copilot", "scraped", _fuentes(["bcn.cl"] * 3))]
        assert auditar_fuentes(filas) == []

    def test_un_envoltorio_declarado_que_quedo_sin_resolver_dispara(self):
        """Regresión del arreglo: la URL es un envoltorio conocido pero
        `domain` volvió a ser el host del redirector."""
        filas = [_fila("gemini", "api", [{
            "title": TITLE_REAL, "url": URL_REAL,
            "domain": DOMINIO_GUARDADO_CON_EL_DEFECTO, "position": 1}])]
        tipos = [h.tipo for h in auditar_fuentes(filas)]
        assert "envoltorio_sin_resolver" in tipos

    def test_una_fuente_envuelta_ya_arreglada_no_dispara_esa_señal(self):
        filas = [_fila("gemini", "api", [{
            "title": TITLE_REAL, "url": URL_REAL,
            "domain": "bcn.cl", "position": 1}])]
        tipos = [h.tipo for h in auditar_fuentes(filas)]
        assert "envoltorio_sin_resolver" not in tipos

    def test_la_guarda_ve_un_envoltorio_NO_declarado_sin_saber_de_el(self):
        """El punto de la señal por concentración: no depende del registro.
        Si mañana otra superficie envuelve sus URLs con un prefijo que nadie
        declaró, se ve igual — que es justo el modo de falla que pedimos
        cubrir."""
        inventado = "https://redirector.que.nadie.declaro/r/"
        filas = [_fila("chatgpt", "api", [
            {"title": f"medio{i}.cl", "url": f"{inventado}{i}",
             "domain": "redirector.que.nadie.declaro", "position": i}
            for i in range(100)])]
        assert not es_envoltorio(f"{inventado}0")  # no está en el registro
        tipos = [h.tipo for h in auditar_fuentes(filas)]
        assert "dominio_concentrado" in tipos

    def test_un_envoltorio_sin_dominio_derivable_se_marca_no_se_calla(self):
        """El vacío del caso `163.247.80` tiene que ser VISIBLE. Un `domain`
        vacío que nadie cuenta es un agujero silencioso, que es el modo de
        falla de toda esta etapa."""
        filas = [_fila("gemini", "api", [{
            "title": "163.247.80", "url": URL_REAL, "domain": "", "position": 1}])]
        h = [x for x in auditar_fuentes(filas) if x.tipo == "envoltorio_sin_dominio"]
        assert len(h) == 1 and h[0].n == 1 and h[0].superficie == "gemini/api"

    def test_una_fuente_envuelta_ya_arreglada_no_se_marca_como_sin_dominio(self):
        filas = [_fila("gemini", "api", [{
            "title": TITLE_REAL, "url": URL_REAL, "domain": "bcn.cl", "position": 1}])]
        assert [x.tipo for x in auditar_fuentes(filas)] == []

    def test_las_señales_por_fuente_se_agregan_en_un_hallazgo_por_superficie(self):
        """Una fila por fuente son decenas de miles de hallazgos en el caso
        malo, y una lista así no la lee nadie: se vuelve ruido y se apaga."""
        filas = [_fila("gemini", "api", [
            {"title": TITLE_REAL, "url": URL_REAL,
             "domain": DOMINIO_GUARDADO_CON_EL_DEFECTO, "position": i}
            for i in range(200)])]
        h = [x for x in auditar_fuentes(filas) if x.tipo == "envoltorio_sin_resolver"]
        assert len(h) == 1 and h[0].n == 200

    def test_agrega_por_superficie_no_por_plataforma(self):
        """`gemini` son dos superficies con salud distinta: si se agregan
        juntas, las 1.382 sanas diluyen a las 37.046 enfermas y la guarda se
        queda callada."""
        filas = [
            _fila("gemini", "api", _fuentes([DOMINIO_GUARDADO_CON_EL_DEFECTO] * 100)),
            _fila("gemini", "scraped", _fuentes([f"medio{i}.cl" for i in range(100)])),
        ]
        hallazgos = auditar_fuentes(filas)
        superficies = {h.superficie for h in hallazgos if h.tipo == "dominio_concentrado"}
        assert superficies == {"gemini/api"}

    def test_el_umbral_se_puede_apretar(self):
        filas = [_fila("gemini", "api", _fuentes(["a.cl"] * 60 + ["b.cl"] * 40))]
        assert auditar_fuentes(filas, umbral=0.9) == []
        assert [h.tipo for h in auditar_fuentes(filas, umbral=0.5)] == ["dominio_concentrado"]

    def test_sin_filas_no_hay_hallazgos(self):
        assert auditar_fuentes([]) == []


class TestGuardaSobreFixturesReales:
    def test_ninguna_fixture_de_api_produce_un_dominio_de_redirector(self):
        """Contenido, no presencia: recorre las fixtures capturadas de las
        superficies de API y exige que ninguna fuente termine con el host de
        un redirector como `domain`. Si mañana otro proveedor empieza a
        envolver sus URLs y alguien promueve la fixture, esto se pone rojo
        antes de que el dato llegue a BigQuery."""
        import json
        import pathlib

        from segunlaia.models import normalize_sources

        hosts_de_redirector = {dominio_de_url(r.prefijo) for r in REDIRECTORES}
        raiz = pathlib.Path(__file__).parent / "fixtures" / "api"
        vistas = 0
        for archivo in sorted(raiz.rglob("*.json")):
            crudo = json.loads(archivo.read_text())
            for url, title in _urls_de(crudo):
                vistas += 1
                dominio = normalize_sources([{"title": title, "url": url}])[0]["domain"]
                assert dominio not in hosts_de_redirector, (
                    f"{archivo.name}: `domain` quedó en el host del "
                    f"redirector ({dominio}) en vez del sitio citado")
        assert vistas > 0, "no se leyó ninguna URL: el barrido no está mirando nada"


def _urls_de(nodo):
    """Todo par (url, title) que aparezca en un payload crudo, sin asumir la
    forma de cada proveedor."""
    if isinstance(nodo, dict):
        url = nodo.get("url") or nodo.get("uri")
        if isinstance(url, str) and url.startswith("http"):
            yield url, nodo.get("title")
        for v in nodo.values():
            yield from _urls_de(v)
    elif isinstance(nodo, list):
        for v in nodo:
            yield from _urls_de(v)


# CASO REAL (SerpApi google_ai_mode, 2026-11-17,
# `_archivo/segunlaia/serpapi-tarjetas/01-ai-mode-igual-al-provider.json`).
# El token de `url=` es binario cifrado: no contiene la URL.
URL_GOTO = (
    "https://www.google.com/goto?url=CAESXAHEIkXXhI1654-b3JGXSUxDy-j88OnEALJNxJ"
    "-M0mzgxDwODBi3cO_RaaLDMewQdcFczUawRtJ34TG-FNnDvSOKpmATsitX6EXakInOJ7iNUl"
    "iiwomzcTq2aJ92")
ICONO_GOTO = ("https://encrypted-tbn3.gstatic.com/faviconV2?url=https://www."
              "clinicasdechile.cl&client=AIM&size=32&type=FAVICON&fallback_opts"
              "=TYPE,SIZE,URL")
ICONO_GOOGLE = ("https://encrypted-tbn1.gstatic.com/faviconV2?url=https://www."
                "google.com&client=AIM&size=32&type=FAVICON&fallback_opts=TYPE,"
                "SIZE,URL")


class TestRedirectorGoto:
    def test_goto_esta_declarado_como_envoltorio(self):
        r = redirector_de(URL_GOTO)
        assert r is not None and r.superficie == "google_ai_mode/api"

    def test_el_dominio_sale_del_icono(self):
        assert dominio_de_fuente("Clínicas de Chile: Inicio", URL_GOTO,
                                 ICONO_GOTO) == "clinicasdechile.cl"

    def test_el_title_no_se_usa_como_dominio_en_goto(self):
        """En AI Mode el `title` es el título del artículo; aunque tenga
        forma de dominio, no es de ahí de donde sale."""
        assert dominio_de_fuente("queplan.cl", URL_GOTO, None) == ""

    def test_un_icono_de_google_no_da_google_com(self):
        assert dominio_de_fuente("x", URL_GOTO, ICONO_GOOGLE) == ""

    def test_sin_icono_el_dominio_sale_del_parametro_url_si_es_legible(self):
        """No observado en la captura real (el token viene cifrado), pero
        si `url=` trae una URL legible, de ahí sale."""
        url = ("https://www.google.com/goto?url=https%3A%2F%2Fwww.ejemplo.cl"
               "%2Fnota%3Fa%3D1")
        assert dominio_de_fuente("x", url, None) == "ejemplo.cl"

    def test_un_icono_que_no_es_favicon_no_aporta_dominio(self):
        icono = "https://serpapi.com/images/i/iVBORw0KGgoAAAANSUhEUgAAACAAAAA"
        assert dominio_de_fuente("x", URL_GOTO, icono) == ""

    def test_solo_un_favicon_de_google_aporta_dominio(self):
        """Hueco encontrado por mutación (M04): una imagen que no es
        `faviconV2` pero lleva `url=` en la query no dice qué sitio se
        citó. Solo el favicon de Google lo dice."""
        icono = "https://serpapi.com/images/i/abc?url=https://www.otro-sitio.cl"
        assert dominio_de_fuente("x", URL_GOTO, icono) == ""

    def test_un_icono_con_ip_no_pasa_por_dominio(self):
        """Hueco encontrado por mutación (M19): la misma exigencia de forma
        que el `title` de Gemini (TLD alfabético)."""
        icono = ("https://encrypted-tbn1.gstatic.com/faviconV2?url=https://"
                 "163.247.80.1&client=AIM")
        assert dominio_de_fuente("x", URL_GOTO, icono) == ""

    def test_el_icono_no_cambia_el_dominio_de_una_url_directa(self):
        """Link directo con ícono que dice otra cosa: el dominio sale de la
        URL. Modificado 2026-11-17: el caso de antes (translate.google.com)
        ahora es un proxy y toma el ícono (TestProxyTranslate)."""
        url = "https://www.latercera.com/nacional/noticia/x/"
        icono = ("https://encrypted-tbn0.gstatic.com/faviconV2?url=https://www."
                 "emol.com&client=AIM&size=128&type=FAVICON")
        assert dominio_de_fuente("x", url, icono) == "latercera.com"

    def test_gemini_sigue_saliendo_del_title(self):
        assert dominio_de_fuente(TITLE_REAL, URL_REAL, ICONO_GOTO) == "bcn.cl"

    def test_la_guarda_marca_un_goto_con_dominio_google(self):
        filas = [{"platform": "google_ai_mode", "method": "api", "sources": [
            {"url": URL_GOTO, "domain": "google.com"}]}]
        tipos = [h.tipo for h in auditar_fuentes(filas, minimo=10**6)]
        assert tipos == ["envoltorio_sin_resolver"]


class TestResolucionGotoOpcional:
    """Seguir el 302 del goto es opcional y viene apagado: la jornada de
    resolución no lo pide salvo que se lo active explícitamente."""

    def test_por_defecto_la_jornada_no_pide_los_goto(self):
        sql = sql_pendientes("proj", "ds")
        assert "google.com/goto" not in sql
        assert "vertexaisearch" in sql

    def test_con_la_opcion_la_jornada_si_los_pide(self):
        sql = sql_pendientes("proj", "ds", incluir_opcionales=True)
        assert "STARTS_WITH(s.url, 'https://www.google.com/goto?')" in sql

    def test_la_jornada_pasa_la_opcion_al_sql(self):
        c = _ClienteBQ([])
        resolver_jornada(c, "proj", "ds", abrir=_Transporte({}))
        assert "google.com/goto" not in c.sql[-1]
        resolver_jornada(c, "proj", "ds", abrir=_Transporte({}),
                         incluir_opcionales=True)
        assert "google.com/goto" in c.sql[-1]

    def test_el_goto_se_resuelve_con_GET_porque_HEAD_no_redirige(self):
        """Medido el 2026-11-17 contra el goto real de arriba: HEAD responde
        200 sin Location y GET responde 302. Con HEAD, la jornada
        marcaría todos los goto `sin_redireccion` (terminal) y no los
        volvería a pedir nunca."""
        from segunlaia.redirectores import transporte_para
        from segunlaia.redirectores import _get_sin_seguir, _head_sin_seguir
        assert transporte_para(URL_GOTO) is _get_sin_seguir
        assert transporte_para(URL_REAL) is _head_sin_seguir

    def test_el_transporte_GET_no_sigue_la_redireccion(self):
        import email
        import io
        import urllib.request
        import urllib.response

        from segunlaia.redirectores import _get_sin_seguir

        vistos = []

        class _Espia(urllib.request.HTTPSHandler):
            def https_open(self, req):
                vistos.append(req)
                resp = urllib.response.addinfourl(
                    io.BytesIO(b""),
                    email.message_from_string(f"Location: {DESTINO}\n"),
                    req.full_url, 302)
                resp.msg = "Found"
                return resp

        original = urllib.request.build_opener
        urllib.request.build_opener = lambda *h: original(_Espia(), *h)
        try:
            codigo, location = _get_sin_seguir(URL_GOTO, timeout=1)
        finally:
            urllib.request.build_opener = original

        assert [r.get_method() for r in vistos] == ["GET"]
        assert [r.full_url for r in vistos] == [URL_GOTO]
        assert (codigo, location) == (302, DESTINO)

    def test_resolver_sin_transporte_elige_el_del_redirector(self, monkeypatch):
        import segunlaia.redirectores as m
        pedidos = []
        monkeypatch.setattr(m, "_get_sin_seguir",
                            lambda u, t: pedidos.append(("GET", u)) or (302, DESTINO))
        monkeypatch.setattr(m, "_head_sin_seguir",
                            lambda u, t: pedidos.append(("HEAD", u)) or (302, DESTINO))
        assert m.resolver(URL_GOTO).estado == "ok"
        assert m.resolver(URL_REAL).estado == "ok"
        assert pedidos == [("GET", URL_GOTO), ("HEAD", URL_REAL)]


class TestGotoHeadVsGet:
    def test_head_200_sin_location_y_get_302_resuelve_ok(self):
        """El caso medido el 2026-11-17 contra un goto real: HEAD responde
        200 sin Location y GET responde 302. El transporte real (sin
        inyectar) debe terminar en `ok` con el destino, no en
        `sin_redireccion`, que es terminal y no se vuelve a pedir."""
        import email
        import io
        import urllib.request
        import urllib.response

        import segunlaia.redirectores as m

        vistos = []

        class _GoogleGoto(urllib.request.HTTPSHandler):
            def https_open(self, req):
                vistos.append(req.get_method())
                if req.get_method() == "HEAD":
                    resp = urllib.response.addinfourl(
                        io.BytesIO(b""), email.message_from_string(""),
                        req.full_url, 200)
                    resp.msg = "OK"
                else:
                    resp = urllib.response.addinfourl(
                        io.BytesIO(b""),
                        email.message_from_string(f"Location: {DESTINO}\n"),
                        req.full_url, 302)
                    resp.msg = "Found"
                return resp

        original = urllib.request.build_opener
        urllib.request.build_opener = lambda *h: original(_GoogleGoto(), *h)
        try:
            r = m.resolver(URL_GOTO, timeout=1)
        finally:
            urllib.request.build_opener = original

        assert (r.estado, r.url_final) == ("ok", DESTINO), (
            "con HEAD el goto queda `sin_redireccion` (terminal) y la "
            "fuente no se resuelve nunca")
        assert vistos == ["GET"], "una sola petición, al redirector, por GET"


# CASO REAL (raw_responses, alpha-v1-20260919, google_ai_mode/api,
# response_id 003b5249349683ccf80666c52425cf66734c47d88fdf692ca67551883418ae9c,
# referencia 3). Una de las 201 fuentes de AI Mode por translate.google.com.
URL_TRANSLATE = (
    "https://translate.google.com/translate?u=https://www.reuters.com/markets/"
    "commodities/chinas-byd-tsingshan-scrap-plans-chile-lithium-plants-"
    "newspaper-reports-2025-05-07/&hl=es&sl=en&tl=es&client=sge")
ICONO_TRANSLATE = ("https://encrypted-tbn2.gstatic.com/faviconV2?url=https://www."
                   "reuters.com&client=AIM&size=128&type=FAVICON&fallback_opts="
                   "TYPE,SIZE,URL")


class TestProxyTranslate:
    def test_translate_con_icono_toma_el_sitio_del_icono(self):
        assert dominio_de_fuente("t", URL_TRANSLATE, ICONO_TRANSLATE) == "reuters.com"

    def test_translate_sin_icono_toma_el_sitio_de_u(self):
        """Claude por API cita links de translate sin ícono (29 en
        alpha-v1-20260919, todos con `domain='translate.google.com'`): el
        sitio citado está en `u=`."""
        assert dominio_de_fuente("t", URL_TRANSLATE, None) == "reuters.com"

    def test_translate_de_claude_con_u_codificado(self):
        """CASO REAL (alpha-v1-20260919, claude/api): `u=` viene con
        percent-encoding."""
        url = ("https://translate.google.com/translate?u=https%3A%2F%2Fclb.org.hk"
               "%2Fen%2Fcontent%2Fbyd-workers-lead-mass-strikes&hl=es&sl=en&tl=es&client=srp")
        assert dominio_de_fuente("t", url, None) == "clb.org.hk"

    def test_translate_sin_icono_ni_u_conserva_su_host(self):
        url = "https://translate.google.com/translate?hl=es&sl=en"
        assert dominio_de_fuente("t", url, None) == "translate.google.com"

    def test_u_hacia_otro_traductor_no_cuenta_como_sitio(self):
        url = ("https://translate.google.com/translate?u=https://www-reuters-com."
               "translate.goog/x&hl=es")
        assert dominio_de_fuente("t", url, None) == "translate.google.com"

    def test_u_con_ip_no_cuenta_como_sitio(self):
        url = "https://translate.google.com/translate?u=https://163.247.80.1/x&hl=es"
        assert dominio_de_fuente("t", url, None) == "translate.google.com"

    def test_un_icono_de_translate_no_cuenta_como_sitio(self):
        """El ícono del propio traductor no es el sitio: gana `u=`."""
        icono = ("https://encrypted-tbn2.gstatic.com/faviconV2?url=https://"
                 "translate.google.com&client=AIM")
        assert dominio_de_fuente("t", URL_TRANSLATE, icono) == "reuters.com"

    def test_un_icono_con_ip_no_cuenta_como_sitio(self):
        """Hueco encontrado por mutación (T03): la misma forma de dominio que
        el resto de las reglas. Sin ícono utilizable, gana `u=`."""
        icono = ("https://encrypted-tbn2.gstatic.com/faviconV2?url=https://"
                 "163.247.80.1&client=AIM")
        assert dominio_de_fuente("t", URL_TRANSLATE, icono) == "reuters.com"

    def test_el_icono_gana_a_u(self):
        """Medido en las 201 de AI Mode: ícono y `u=` coinciden. Si alguna vez
        difieren, manda el ícono, como en el resto de las reglas."""
        icono = ("https://encrypted-tbn2.gstatic.com/faviconV2?url=https://"
                 "www.otro.cl&client=AIM")
        assert dominio_de_fuente("t", URL_TRANSLATE, icono) == "otro.cl"

    def test_translate_no_es_un_envoltorio(self):
        """No es un redirector efímero: el link sigue abriendo (302 a
        translate.goog, medido el 2026-11-17, dos meses después). La vista
        lo deja `no_requeria` con su `url_final`; solo cambia el dominio."""
        assert redirector_de(URL_TRANSLATE) is None

    def test_el_prefijo_del_proxy_ancla_al_inicio(self):
        url = "https://www.ejemplo.cl/?r=https://translate.google.com/translate?u=x"
        assert dominio_de_fuente("t", url, ICONO_TRANSLATE) == "ejemplo.cl"


class TestTranslateGoog:
    """`<sitio codificado>.translate.goog`: adonde redirige translate."""

    def test_decodifica_el_sitio_del_host(self):
        url = "https://www-reuters-com.translate.goog/markets/x?_x_tr_sl=en&_x_tr_tl=es"
        assert dominio_de_fuente("t", url) == "reuters.com"

    def test_guion_doble_es_un_guion_del_sitio(self):
        url = "https://red--conecta-com.translate.goog/x"
        assert dominio_de_fuente("t", url) == "red-conecta.com"

    def test_subdominio(self):
        url = "https://en-m-wikipedia-org.translate.goog/wiki/Chile"
        assert dominio_de_fuente("t", url) == "en.m.wikipedia.org"

    def test_host_que_no_decodifica_a_un_dominio_queda_con_su_host(self):
        url = "https://localhost.translate.goog/x"
        assert dominio_de_fuente("t", url) == "localhost.translate.goog"

    def test_mas_de_una_etiqueta_antes_del_sufijo_no_se_decodifica(self):
        url = "https://a.b-com.translate.goog/x"
        assert dominio_de_fuente("t", url) == "a.b-com.translate.goog"

    def test_un_dominio_que_solo_termina_parecido_no_se_toca(self):
        url = "https://www.mitranslate.goog.cl/x"
        assert dominio_de_fuente("t", url) == "mitranslate.goog.cl"

    def test_no_es_un_envoltorio(self):
        assert redirector_de("https://www-reuters-com.translate.goog/x") is None


R0 = "https://vertexaisearch.cloud.google.com/grounding-api-redirect/x"


class TestResolverAlCierre:
    def test_el_sql_se_acota_al_run_y_a_las_plataformas_con_escape(self):
        sql = sql_pendientes("p", "d", run_id="r'1", plataformas=["gemini"])
        assert "run_id = 'r\\'1'" in sql and "platform IN ('gemini')" in sql
        assert "run_id" not in sql_pendientes("p", "d")
        assert "IN (NULL)" in sql_pendientes("p", "d", plataformas=[])

    def test_off_no_toca_bigquery(self):
        from segunlaia.redirectores import resolver_al_cierre
        c = _ClienteBQ(["u"])
        assert resolver_al_cierre(c, "p", "d", "r", ["gemini"],
                                  {"RESOLVER_CITAS": " OFF "}) is None
        assert c.sql == []

    def test_resuelve_lo_pendiente_del_run_y_late_por_lote(self):
        from segunlaia.redirectores import resolver_al_cierre
        urls = [f"{R0}{i}" for i in range(5)]
        c = _ClienteBQ(urls)
        t = _Transporte({u: (302, DESTINO) for u in urls})
        latidos = []
        conteo = resolver_al_cierre(c, "p", "d", "run-x", ["gemini"], {},
                                    abrir=t, latir=lambda: latidos.append(1))
        assert conteo == {"ok": 5} and len(c.insertadas) == 5
        assert any("run_id = 'run-x'" in q and "platform IN ('gemini')" in q
                   for q in c.sql)
        assert latidos

    def test_el_error_no_se_propaga(self, caplog):
        from segunlaia.redirectores import resolver_al_cierre
        c = _ClienteBQ(["u"])
        c.falla_en_llamada = 1
        with caplog.at_level("ERROR"):
            assert resolver_al_cierre(c, "p", "d", "r", ["gemini"], {},
                                      abrir=_Transporte({"u": (302, DESTINO)})) is None
        assert "FALLÓ" in caplog.text

    def test_el_presupuesto_de_tiempo_deja_el_resto_pendiente(self):
        from segunlaia.redirectores import resolver_jornada
        urls = [f"{R0}{i}" for i in range(6)]
        c = _ClienteBQ(urls)
        t = _Transporte({u: (302, DESTINO) for u in urls})
        ahora = [0.0]
        import segunlaia.redirectores as R
        orig = R.time.monotonic
        R.time.monotonic = lambda: ahora[0]
        try:
            # el reloj salta pasado el límite tras escribir el primer lote
            resolver_jornada(c, "p", "d", abrir=t, tamano_lote=2, hasta=50.0,
                             al_lote=lambda: ahora.__setitem__(0, 99.0))
        finally:
            R.time.monotonic = orig
        assert len(c.insertadas) == 2
