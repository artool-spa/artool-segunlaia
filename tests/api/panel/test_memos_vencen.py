"""Lo que `BigQueryPanelStore` guarda en memoria vence con la vigencia de la
caché del panel (`PANEL_CACHE_SEGUNDOS`).

Las filas de la dimensión se pueden recalcular en su lugar con el mismo pin:
al vencer la vigencia, el panel tiene que volver a leerlas (los puntajes Y
los puestos). Dentro de la vigencia no se vuelve a consultar.
"""
from __future__ import annotations

from segunlaia.api.panel import cache as cache_mod
from segunlaia.api.panel import store as st

CAT = "cat-prueba"


class _Reloj:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


class _ClienteBQ:
    """Contesta según la tabla que lee la consulta; `puntajes` se puede
    cambiar entre llamadas, como un recálculo en su lugar."""

    def __init__(self) -> None:
        self.puntajes = {"a": 0.9, "b": 0.5}
        self.consultas: list[str] = []

    def _filas(self, sql: str) -> list[dict]:
        if st.TABLA_FUENTES in sql:
            return [{"plataforma": "chatgpt", "url_final": "https://x.cl",
                     "dominio_real": "x.cl", "citas": len(self.consultas)}]
        if "SELECT category_id, brand_id, puntaje" in sql:
            return [{"category_id": CAT, "brand_id": b, "puntaje": p}
                    for b, p in self.puntajes.items()]
        if "nombradas" in sql:
            return [{"category_id": CAT, "brand_id": b} for b in self.puntajes]
        if "WITH base AS" in sql:
            n = len(self.puntajes)
            return [{"plataforma": None, "peso": None, "marcas": n, "filas": n,
                     "suma": sum(self.puntajes.values()), "sin_dato": 0}]
        raise AssertionError(f"consulta inesperada: {sql[:80]}")

    def query(self, sql, job_config=None):
        self.consultas.append(sql)
        return self._filas(sql)


def _puestos(ajustes: dict) -> dict[str, int]:
    return {b: a["posicion_categoria"] for (c, b), a in ajustes.items()
            if c == CAT}


def _en_cache(segundos: float):
    cli, reloj = _ClienteBQ(), _Reloj()
    envuelto = cache_mod.PanelStoreEnCache(
        st.BigQueryPanelStore(cli), segundos=segundos, reloj=reloj)
    return cli, reloj, envuelto._store


def test_los_puestos_se_releen_al_vencer_la_vigencia_de_la_cache():
    cli, reloj, store = _en_cache(3600)
    assert _puestos(store._ajustes_sin_menciones()) == {"a": 1, "b": 2}
    consultas = len(cli.consultas)

    cli.puntajes = {"a": 0.2, "b": 0.8}          # recálculo con el mismo pin
    reloj.t += 3599
    assert _puestos(store._ajustes_sin_menciones()) == {"a": 1, "b": 2}
    assert len(cli.consultas) == consultas, "dentro de la vigencia no se consulta"

    reloj.t += 2
    assert _puestos(store._ajustes_sin_menciones()) == {"a": 2, "b": 1}, (
        "vencida la vigencia de la caché, los puestos siguen siendo los de "
        "antes del recálculo")
    assert len(cli.consultas) == consultas + 2


def test_sin_cache_los_puestos_se_releen_cada_vez():
    cli, _reloj, store = _en_cache(0)
    assert _puestos(store._ajustes_sin_menciones()) == {"a": 1, "b": 2}
    cli.puntajes = {"a": 0.2, "b": 0.8}
    assert _puestos(store._ajustes_sin_menciones()) == {"a": 2, "b": 1}


def test_el_promedio_de_categoria_vence_con_la_cache():
    cli, reloj, store = _en_cache(3600)
    assert store.promedio_de_categoria(CAT)["puntaje"] == 0.7
    cli.puntajes = {"a": 0.1, "b": 0.3}
    reloj.t += 3599
    assert store.promedio_de_categoria(CAT)["puntaje"] == 0.7
    reloj.t += 2
    assert round(store.promedio_de_categoria(CAT)["puntaje"], 6) == 0.2


def test_las_citas_de_una_marca_vencen_con_la_cache():
    cli, reloj, store = _en_cache(3600)
    primera = store.citas_de_marca("a")
    reloj.t += 3599
    assert store.citas_de_marca("a") == primera
    n = len(cli.consultas)
    reloj.t += 2
    assert store.citas_de_marca("a") != primera
    assert len(cli.consultas) == n + 1
    assert len(store._citas) == 1, "la vencida se reemplaza, no se duplica"
