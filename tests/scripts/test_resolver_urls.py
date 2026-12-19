"""`scripts/resolver_urls.py`: seco por omisión, respaldo antes de escribir."""
from __future__ import annotations

from scripts import resolver_urls as S

GEMINI = "https://vertexaisearch.cloud.google.com/grounding-api-redirect/AAA"
DESTINO = "https://www.df.cl/nota"


class _Cliente:
    """Doble de BigQuery: responde por la forma del SQL y registra todo."""

    def __init__(self, existe=True, previas=0, pendientes=(GEMINI,)):
        self.existe, self.previas, self.pendientes = existe, previas, list(pendientes)
        self.sql: list[str] = []
        self.insertadas: list[dict] = []
        self.orden: list[str] = []

    def query(self, sql):
        self.sql.append(sql)
        if "INFORMATION_SCHEMA.TABLES" in sql:
            filas = [{"n": 1 if self.existe else 0}]
        elif sql.startswith("SELECT COUNT(*) AS n FROM `proj.ds.urls_resueltas`"):
            filas = [{"n": self.previas}]
        elif "AS superficie" in sql:
            filas = [{"superficie": "gemini/api", "n": len(self.pendientes)}]
        elif "SELECT DISTINCT" in sql:
            filas = [{"url": u} for u in self.pendientes]
        else:
            filas = []
        if " COPY " in sql:
            self.orden.append("respaldo")

        class _Job:
            def result(self_inner):
                return filas
        return _Job()

    def insert_rows_json(self, tabla, filas):
        self.orden.append("insert")
        self.insertadas.extend(filas)
        return []


class _Transporte:
    def __init__(self):
        self.pedidas: list[str] = []

    def __call__(self, url, timeout):
        self.pedidas.append(url)
        return 302, DESTINO


def _correr(c, t, **kw):
    return S.correr(c, "proj", "ds", abrir=t, salida=lambda *_: None, **kw)


def test_seco_no_pide_a_la_red_ni_escribe():
    c, t = _Cliente(previas=5), _Transporte()
    plan = _correr(c, t, ejecutar=False)
    assert plan["pendientes"] == {"gemini/api": 1}
    assert t.pedidas == []
    assert c.insertadas == []
    assert not any(" COPY " in s or s.lstrip().startswith("CREATE") for s in c.sql)


def test_ejecutar_respalda_antes_de_escribir():
    c, t = _Cliente(previas=5), _Transporte()
    plan = _correr(c, t, ejecutar=True, sello="202611191200")
    assert plan["respaldo"] == "respaldo_urls_resueltas_202611191200"
    assert c.orden == ["respaldo", "insert"]
    assert c.insertadas[0]["url_final"] == DESTINO
    assert plan["conteo"] == {"ok": 1}


def test_tabla_vacia_no_se_respalda():
    c, t = _Cliente(previas=0), _Transporte()
    plan = _correr(c, t, ejecutar=True)
    assert plan["respaldo"] is None
    assert c.orden == ["insert"]


def test_sin_tabla_cuenta_sin_leerla():
    """Sin `urls_resueltas` el conteo no puede consultarla (la consulta
    fallaría): la reemplaza por un conjunto vacío."""
    c, t = _Cliente(existe=False), _Transporte()
    _correr(c, t, ejecutar=False)
    conteo = next(s for s in c.sql if "AS superficie" in s)
    assert "`proj.ds.urls_resueltas`" not in conteo
    assert not any("`proj.ds.urls_resueltas`" in s for s in c.sql)


def test_el_conteo_por_prefijo_respeta_los_opcionales():
    sin = S.sql_pendientes_por_prefijo("p", "d", incluir_opcionales=False)
    con = S.sql_pendientes_por_prefijo("p", "d", incluir_opcionales=True)
    assert "WHERE (STARTS_WITH(s.url, 'https://www.google.com/goto?')" not in sin
    assert "OR STARTS_WITH(s.url, 'https://www.google.com/goto?')" in con


def test_ejecutar_con_goto_pide_tambien_los_goto():
    """Hueco encontrado por mutación (M18): `--incluir-goto` tiene que llegar
    a la consulta de pendientes de la jornada, no solo al conteo."""
    c, t = _Cliente(), _Transporte()
    _correr(c, t, ejecutar=True, incluir_opcionales=True)
    jornada = [s for s in c.sql if s.startswith("SELECT DISTINCT")]
    assert jornada and all("https://www.google.com/goto?" in s for s in jornada)
