"""El cargador del paquete de datos (`segunlaia/api/panel/paquete/carga.py`)
y las fuentes ya clasificadas que trae (`origenes`).

Sobre la muestra de `tests/fixtures/paquete_muestra/` (datos inventados).
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from segunlaia.api.panel import origenes as O
from segunlaia.api.panel.paquete.carga import PanelStoreDePaquete, cargar_paquete
from segunlaia.paquete_de_datos import esquema as E

MUESTRA = Path(__file__).resolve().parents[2] / "fixtures" / "paquete_muestra"


def _leer(raiz: Path, ruta: str):
    return json.loads((raiz / ruta).read_text(encoding="utf-8"))


def detalle_de_la_muestra() -> list[dict]:
    """Las filas de `csv/fuentes_detalle.csv`, tipadas."""
    filas, errores = E.leer_csv_canonico(
        E.DETALLE_CSV, (MUESTRA / E.DETALLE_CSV).read_bytes())
    assert not errores, errores
    return filas


def fila_de_detalle(**cambios) -> dict:
    """Una cita más de una respuesta de la muestra (nivel marca, alfa), con
    los cambios pedidos. Se agrega al detalle; `fuentes.json` se recalcula."""
    base = next(f for f in detalle_de_la_muestra()
                if f["nivel"] == "marca" and f["brand_id"] == "alfa-ficticia")
    orden = 1 + max(f["orden"] for f in detalle_de_la_muestra()
                    if f["respuesta_ref"] == base["respuesta_ref"])
    return {**base, "orden": orden, **cambios}


def reescribir(destino: Path, *, sin_cualitativa: tuple[str, ...] = (),
               detalle_extra: tuple[dict, ...] = (), rubros=None,
               dimensiones=None) -> Path:
    """La muestra escrita de nuevo con `escribir_paquete` (manifiesto, espejo
    CSV y `fuentes.json` recalculados), con los cambios pedidos. Las fuentes
    se cambian en el detalle: `fuentes.json` es su agregado exacto."""
    man = _leer(MUESTRA, "manifiesto.json")
    if rubros is not None:
        rubros(man["rubros"])
    dims = {d: _leer(MUESTRA, f"{d}.json") for d in man["dimensiones"]}
    if dimensiones is not None:
        dimensiones(dims)
    comunes = {clave: _leer(MUESTRA, ruta)
               for ruta, (clave, _) in E.ARCHIVOS_COMUNES.items()}
    comunes["fuentes_detalle"] = [*detalle_de_la_muestra(), *detalle_extra]
    comunes["fuentes"] = E.reconstruir_fuentes(comunes["fuentes_detalle"])
    cualis = {p.stem: _leer(MUESTRA, f"cualitativa/{p.name}")
              for p in (MUESTRA / "cualitativa").glob("*.json")
              if p.stem not in sin_cualitativa}
    E.escribir_paquete(
        destino,
        manifiesto={k: v for k, v in man.items()
                    if k not in ("archivos", "dimensiones", "con_respuestas")},
        medicion=_leer(MUESTRA, "medicion.json"), dimensiones=dims,
        comunes=comunes, cualitativas=cualis)
    return destino


@pytest.fixture(scope="module")
def paquete():
    return cargar_paquete(MUESTRA)


# ── Los almacenes ─────────────────────────────────────────────────────────


def test_arma_los_tres_almacenes_con_su_dimension(paquete):
    assert isinstance(paquete.visibilidad, PanelStoreDePaquete)
    assert paquete.visibilidad.dimension == "visibilidad"
    assert paquete.confiabilidad.dimension == "confiabilidad"
    assert paquete.recomendacion.dimension == "recomendacion_espontanea"


def test_lista_todos_los_rubros_del_manifiesto(paquete):
    rubros = tuple(r["category_id"] for r in _leer(MUESTRA, "manifiesto.json")["rubros"])
    assert rubros
    assert paquete.rubros == rubros
    for st in (paquete.visibilidad, paquete.confiabilidad, paquete.recomendacion):
        assert st.categorias_listadas == rubros


def test_el_pin_es_el_del_manifiesto(paquete):
    pin = _leer(MUESTRA, "manifiesto.json")["pin"]
    st = paquete.visibilidad
    assert (st.run_id, st.matcher_version, st.escenario_pesos,
            st.supresiones_version, st.confianza_umbral, st.extractor_version) == (
        pin["run_id"], pin["matcher_version"], pin["escenario_pesos"],
        pin["supresiones_version"], pin["confianza_umbral"], pin["extractor_version"])


def test_el_ranking_trae_las_filas_de_cada_dimension(paquete):
    for st, archivo in ((paquete.visibilidad, "visibilidad"),
                        (paquete.confiabilidad, "confiabilidad"),
                        (paquete.recomendacion, "recomendacion")):
        # Sin menciones el archivo trae el puntaje vacío y el panel lo recibe
        # como de BigQuery: 0,0 con la marca de «sin menciones».
        esperadas = {(f["brand_id"], 0.0 if f["puntaje"] is None else f["puntaje"])
                     for f in _leer(MUESTRA, f"{archivo}.json")["puntajes"]}
        assert {(f["brand_id"], f["puntaje"]) for f in st.ranking()} == esperadas


def test_sin_menciones_el_panel_recibe_la_fila_de_siempre(paquete):
    """El paquete trae vacío el puntaje de Beta en Recomendación (sin
    menciones), y su desglose por plataforma también; el almacén los entrega
    como el de BigQuery (0,0) y la fila sigue marcada «sin menciones», sin
    puesto y al final."""
    rec = _leer(MUESTRA, "recomendacion.json")
    assert rec["sin_menciones"] == [["rubro-ficticio", "beta-ficticia"]]
    fila = next(f for f in rec["puntajes"] if f["brand_id"] == "beta-ficticia")
    assert fila["puntaje"] is None
    assert all(s["puntaje"] is None for s in rec["superficies"]["beta-ficticia|rubro-ficticio"])
    filas = paquete.recomendacion.ranking("rubro-ficticio")
    beta = next(f for f in filas if f["brand_id"] == "beta-ficticia")
    assert beta["puntaje"] == 0.0 and beta["sin_menciones"] is True
    assert beta["posicion_categoria"] is None and filas[-1]["brand_id"] == "beta-ficticia"


def test_los_conteos_y_las_superficies_llegan_al_almacen(paquete):
    conf = _leer(MUESTRA, "confiabilidad.json")
    clave, conteo = next(iter(conf["conteo_confiabilidad"].items()))
    bid, cid = clave.split("|")
    assert paquete.confiabilidad.conteo_de_confiabilidad(bid, cid) == conteo
    vis = _leer(MUESTRA, "visibilidad.json")
    clave = next(iter(vis["superficies"]))
    bid, cid = clave.split("|")
    assert ({s["plataforma"] for s in paquete.visibilidad.superficies(bid, cid)}
            == {s["plataforma"] for s in vis["superficies"][clave]})
    assert paquete.visibilidad.apertura_por_reactivo(bid, cid) == vis["apertura"][clave]


def test_no_trae_respuestas(paquete):
    st = paquete.visibilidad
    assert st.ids_de_respuestas() == frozenset()
    assert st.extraccion_de_marca("alfa-ficticia") == ([], [])


def test_las_preguntas_de_conviene_son_las_del_paquete(paquete):
    pc = _leer(MUESTRA, "comunes/preguntas_conviene.json")
    for bid, por_registro in pc.items():
        assert paquete.visibilidad.preguntas_de_conviene(bid) == por_registro


def test_sirve_la_posicion_el_empate_y_el_percentil_del_archivo(paquete):
    """El almacén los recalcula desde los puntajes y `sin_menciones` (como
    producción); con un paquete del sitio, el recálculo da los del archivo,
    nulos incluidos para las marcas sin menciones."""
    claves = ("posicion_categoria", "empatada_con", "percentil_en_categoria",
              "categoria_marcas")
    nulos = 0
    for st, archivo in ((paquete.visibilidad, "visibilidad"),
                        (paquete.confiabilidad, "confiabilidad"),
                        (paquete.recomendacion, "recomendacion")):
        del_archivo = {(f["category_id"], f["brand_id"]): f
                       for f in _leer(MUESTRA, f"{archivo}.json")["puntajes"]}
        servidas = st.ranking()
        assert len(servidas) == len(del_archivo)
        for f in servidas:
            a = del_archivo[(f["category_id"], f["brand_id"])]
            assert {k: f[k] for k in claves} == {k: a[k] for k in claves}, (archivo, f["brand_id"])
            nulos += a["posicion_categoria"] is None
    assert nulos, "la muestra trae una marca sin menciones"


# ── La zona cualitativa ───────────────────────────────────────────────────


def test_la_cualitativa_es_la_del_archivo_tal_cual(paquete):
    for p in sorted((MUESTRA / "cualitativa").glob("*.json")):
        assert paquete.visibilidad.cualitativa_precalculada(p.stem) == _leer(
            MUESTRA, f"cualitativa/{p.name}")


def test_una_marca_sin_archivo_cualitativo_responde_none(tmp_path):
    p = cargar_paquete(reescribir(tmp_path / "p", sin_cualitativa=("beta-ficticia",)))
    assert p.visibilidad.cualitativa_precalculada("beta-ficticia") is None
    assert p.visibilidad.cualitativa_precalculada("alfa-ficticia") is not None


def test_la_cualitativa_entregada_no_cambia_la_del_almacen(paquete):
    c = paquete.visibilidad.cualitativa_precalculada("alfa-ficticia")
    c["publica"] = None
    assert paquete.visibilidad.cualitativa_precalculada("alfa-ficticia")["publica"]


# ── La integridad: un paquete que no valida no se carga ───────────────────


def test_un_archivo_alterado_no_se_carga(tmp_path):
    copia = tmp_path / "p"
    shutil.copytree(MUESTRA, copia)
    vis = copia / "visibilidad.json"
    vis.write_bytes(vis.read_bytes().replace(b'"puntaje": ', b'"puntaje": 1', 1))
    with pytest.raises(E.PaqueteInvalido) as e:
        cargar_paquete(copia)
    assert any("visibilidad.json: sha256 no calza" in x for x in e.value.errores)


def test_un_archivo_que_sobra_no_se_carga(tmp_path):
    copia = tmp_path / "p"
    shutil.copytree(MUESTRA, copia)
    (copia / "cualitativa" / "otra.json").write_text("{}", encoding="utf-8")
    with pytest.raises(E.PaqueteInvalido):
        cargar_paquete(copia)


# ── Las fuentes: la clasificación del paquete, sin URL ────────────────────


def test_las_citas_del_panel_son_fuentes_json_y_no_el_detalle(paquete):
    """El panel sirve `comunes/fuentes.json`, el agregado exacto. El detalle
    (`csv/fuentes_detalle.csv`, con URL) es solo para análisis: el cargador
    no lo lee y ninguna fila del almacén trae `url`."""
    fuentes = _leer(MUESTRA, "comunes/fuentes.json")
    for bid, filas in fuentes.items():
        citas = paquete.visibilidad.citas_de_marca(bid)
        assert citas == filas, bid
        assert not any("url" in f for f in citas)


def _fuentes(paquete, bid: str) -> dict:
    oficiales = O.OficialesEnCache(lambda: list(paquete.oficiales))
    return O.origenes_o_error(bid, paquete.visibilidad, oficiales)


def _esperado_por_categoria(bid: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for f in _leer(MUESTRA, "comunes/fuentes.json")[bid]:
        out[f["categoria"]] = out.get(f["categoria"], 0) + f["citas"]
    return out


@pytest.mark.parametrize("bid", ["alfa-ficticia", "beta-ficticia"])
def test_el_reparto_por_tipo_es_la_categoria_del_paquete(paquete, bid):
    """Sin URL, clasificar por dominio daría otra cosa: las cuentas oficiales
    en redes caerían en «Redes sociales» y los dominios inventados en
    «Otras fuentes»."""
    d = _fuentes(paquete, bid)
    assert {c["id"]: c["citas"] for c in d["categorias"] if c["citas"]} == (
        _esperado_por_categoria(bid))


def test_las_propias_salen_de_los_oficiales_del_paquete(paquete):
    d = _fuentes(paquete, "alfa-ficticia")
    esperado: dict[tuple, int] = {}
    for f in _leer(MUESTRA, "comunes/fuentes.json")["alfa-ficticia"]:
        if f["oficial_marca"]:
            k = (f["oficial_marca"], f["oficial_tipo"], f["oficial_clave"])
            esperado[k] = esperado.get(k, 0) + f["citas"]
    # Una fila por fuente oficial, con las citas de todas sus superficies.
    assert {(p["marca"], p["tipo"], p["clave"]): p["citas"]
            for p in d["propias"]} == esperado
    assert len(d["propias"]) == len(esperado)
    # Lo registrado y citado no se repite como «sin citas».
    # Modificado (grupos del paquete): ahora la lista trae los oficiales de
    # las demás marcas del grupo; lo que se exige es que no repita lo citado.
    citadas = {(x["marca"], x["tipo"], x["clave"]) for x in d["propias"]}
    assert not citadas & {(x["marca"], x["tipo"], x["clave"])
                          for x in d["registrados_sin_citas"]}


def test_un_dominio_nulo_cuenta_en_el_reparto_y_no_en_la_lista(tmp_path):
    extra = fila_de_detalle(url=None, estado_url="pendiente", dominio=None,
                            categoria="otro", oficial_marca=None,
                            oficial_tipo=None, oficial_clave=None)
    p = cargar_paquete(reescribir(tmp_path / "p", detalle_extra=(extra,)))
    filas = _leer(tmp_path / "p", "comunes/fuentes.json")["alfa-ficticia"]
    assert any(f["dominio"] is None for f in filas)
    d = _fuentes(p, "alfa-ficticia")
    assert d["total"] == sum(f["citas"] for f in filas)
    assert {x["dominio"] for x in d["todos_los_dominios"]} == {
        f["dominio"] for f in filas if f["dominio"]}


def test_una_cita_propia_de_otra_marca_del_grupo_se_atribuye_a_ella(tmp_path, paquete):
    """`oficial_marca` puede ser otra marca del grupo: se respeta
    aunque la jerarquía de quien carga no la tenga."""
    extra = tuple(
        fila_de_detalle(orden=100 + i, url=f"https://beta-ficticia.example/x{i}",
                        estado_url="no_requeria", dominio="beta-ficticia.example",
                        categoria="corp_propia", oficial_marca="beta-ficticia",
                        oficial_tipo="sitio", oficial_clave="beta-ficticia.example")
        for i in range(5))
    p = cargar_paquete(reescribir(tmp_path / "p", detalle_extra=extra))
    d = _fuentes(p, "alfa-ficticia")
    otra = [x for x in d["propias"] if x["marca"] == "beta-ficticia"]
    assert [(x["clave"], x["citas"], x["es_de_la_marca"]) for x in otra] == [
        ("beta-ficticia.example", 5, False)]
