"""El panel levantado desde un paquete de datos: `construir_desde_paquete`
(`segunlaia/api/panel/__main__.py`) y su arranque
(`python -m segunlaia.api.panel.paquete`).

De punta a punta con la muestra de `tests/fixtures/paquete_muestra/`: las
pantallas que funcionan responden con los datos del paquete, ninguna
respuesta trae texto de una respuesta ni su referencia, quien lo levanta no
queda identificado como nadie, y no se enciende en Cloud Run. Y lo mismo en
un proceso sin proyecto de Google Cloud ni credenciales.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel import __main__ as entrada
from segunlaia.api.panel.app import RUTAS_DE_RESPUESTAS
from segunlaia.api.panel.paquete import __main__ as arranque

RAIZ = Path(__file__).resolve().parents[3]
MUESTRA = RAIZ / "tests" / "fixtures" / "paquete_muestra"
RUBRO = "rubro-ficticio"
ALFA, BETA = "alfa-ficticia", "beta-ficticia"

#: Lo que ninguna respuesta del panel de un paquete puede traer: el texto
#: de una respuesta, su forma cruda, la referencia de una cita a su
#: respuesta y el sujeto de una pregunta privada.
CLAVES_QUE_NO_VAN = ("answer_text", "raw_item", "response_id", "sujeto_nombre",
                     "response_ids", "privada")

#: Las pantallas que funcionan con un paquete, con una dirección de cada una.
PANTALLAS = {
    "rubros": ["/api/grilla", "/api/categorias", "/api/categorias/orden"],
    "desglose": [f"/api/categoria/{RUBRO}"],
    "ficha": [f"/api/marca/{ALFA}", f"/api/marca/{BETA}?categoria={RUBRO}"],
    "comparacion": [f"/api/marca/{ALFA}/cartera?marcas={BETA}",
                    f"/api/marca/{ALFA}/cartera/fuentes?marcas={BETA}"],
    "fuentes": [f"/api/marca/{ALFA}/fuentes", f"/api/marca/{BETA}/fuentes"],
    "cualitativa": [f"/api/marca/{ALFA}/cualitativa", f"/api/marca/{BETA}/cualitativa"],
}


def _leer(ruta: str):
    return json.loads((MUESTRA / ruta).read_text(encoding="utf-8"))


def _claves(nodo, ruta="") -> list[tuple[str, str]]:
    """Todas las claves de un JSON, con su ruta."""
    out = []
    if isinstance(nodo, dict):
        for k, v in nodo.items():
            out.append((k, f"{ruta}.{k}"))
            out += _claves(v, f"{ruta}.{k}")
    elif isinstance(nodo, list):
        for i, v in enumerate(nodo):
            out += _claves(v, f"{ruta}[{i}]")
    return out


@pytest.fixture(scope="module")
def cliente():
    return TestClient(entrada.construir_desde_paquete(MUESTRA, env={}))


# ── De punta a punta ──────────────────────────────────────────────────────


@pytest.mark.parametrize("pantalla,url", [
    (p, u) for p, us in PANTALLAS.items() for u in us])
def test_cada_pantalla_responde_sin_sesion_y_sin_nada_de_una_respuesta(
        cliente, pantalla, url):
    r = cliente.get(url)
    assert r.status_code == 200, (pantalla, url, r.text[:300])
    malas = [ruta for k, ruta in _claves(r.json()) if k in CLAVES_QUE_NO_VAN]
    assert not malas, f"{url} trae claves de respuestas completas: {malas}"
    for k in CLAVES_QUE_NO_VAN[:4]:
        assert k not in r.text, (url, k)


def test_lista_los_rubros_del_manifiesto(cliente):
    visibles = [r["category_id"] for r in _leer("manifiesto.json")["rubros"]]
    for url in ("/api/categorias", "/api/categorias/orden"):
        cats = cliente.get(url).json()["categorias"]
        assert [c["category_id"] for c in cats] == visibles, url
    assert [t["category_id"] for t in cliente.get("/api/grilla").json()["categorias"]] == visibles


def _nombre_del_manifiesto() -> str:
    return next(r["nombre"] for r in _leer("manifiesto.json")["rubros"]
                if r["category_id"] == RUBRO)


def test_el_rubro_se_nombra_como_el_manifiesto(cliente):
    """El paquete es autosuficiente: el nombre visible del rubro sale de
    `manifiesto.rubros[].nombre`, no del YAML del repositorio (que no conoce
    el rubro de la muestra y mostraría su id)."""
    nombre = _nombre_del_manifiesto()
    assert nombre != RUBRO
    cats = cliente.get("/api/categorias").json()["categorias"]
    assert [c["nombre"] for c in cats] == [nombre]
    orden = cliente.get("/api/categorias/orden").json()["categorias"]
    assert [c["nombre"] for c in orden] == [nombre]
    assert cliente.get(f"/api/categoria/{RUBRO}").json()["categoria"]["nombre"] == nombre
    assert cliente.get(f"/api/marca/{ALFA}").json()["categoria"]["nombre"] == nombre


def test_los_nombres_del_paquete_no_se_filtran_a_otra_aplicacion(cliente):
    """Valen dentro de las peticiones de la aplicación del paquete y en
    ninguna otra parte del proceso."""
    from segunlaia.api.panel import vocabulario
    from tests.api.panel import test_modo_publico as MP

    assert cliente.get("/api/categorias").status_code == 200
    assert vocabulario.nombre_de_categoria(RUBRO) == RUBRO
    otra = TestClient(MP._app(portada_publica=True))
    nombres = [c["nombre"] for c in otra.get("/api/categorias").json()["categorias"]]
    assert _nombre_del_manifiesto() not in nombres


def test_un_rubro_que_el_paquete_no_nombra_usa_el_nombre_de_siempre():
    from segunlaia.api.panel import vocabulario

    token = vocabulario.NOMBRES_DECLARADOS.set({RUBRO: "Otro nombre"})
    try:
        assert vocabulario.nombre_de_categoria(RUBRO) == "Otro nombre"
        assert vocabulario.nombre_de_categoria("sin-nombre-declarado") == "sin-nombre-declarado"
    finally:
        vocabulario.NOMBRES_DECLARADOS.reset(token)


def test_la_procedencia_es_el_pin_del_paquete(cliente):
    pin = _leer("manifiesto.json")["pin"]
    texto = cliente.get("/api/categorias").text
    assert pin["run_id"] in texto


def test_el_desglose_trae_las_marcas_del_rubro(cliente):
    texto = cliente.get(f"/api/categoria/{RUBRO}").text
    for f in _leer("visibilidad.json")["puntajes"]:
        assert f["brand_id"] in texto


def test_la_ficha_trae_las_tres_dimensiones_del_paquete(cliente):
    m = cliente.get(f"/api/marca/{ALFA}").json()
    puntaje = {d: next(f["puntaje"] for f in _leer(f"{d}.json")["puntajes"]
                       if f["brand_id"] == ALFA)
               for d in ("visibilidad", "confiabilidad", "recomendacion")}
    assert m["puntaje"]["valor"] == puntaje["visibilidad"]
    assert m["confiabilidad"]["valor"] == puntaje["confiabilidad"]
    assert m["recomendacion"]["valor"] == puntaje["recomendacion"]
    clave = f"{ALFA}|{RUBRO}"
    assert len(m["superficies"]) == len(_leer("visibilidad.json")["superficies"][clave])


def test_la_cualitativa_es_la_del_paquete_tal_cual(cliente):
    for bid in (ALFA, BETA):
        assert cliente.get(f"/api/marca/{bid}/cualitativa").json() == _leer(
            f"cualitativa/{bid}.json")


def test_las_fuentes_son_las_clasificadas_del_paquete(cliente):
    filas = _leer("comunes/fuentes.json")[ALFA]
    esperado: dict[str, int] = {}
    for f in filas:
        esperado[f["categoria"]] = esperado.get(f["categoria"], 0) + f["citas"]
    d = cliente.get(f"/api/marca/{ALFA}/fuentes").json()
    assert {c["id"]: c["citas"] for c in d["categorias"] if c["citas"]} == esperado


def test_las_rutas_de_respuestas_no_existen(cliente):
    for _, plantilla in RUTAS_DE_RESPUESTAS:
        url = (plantilla.replace("{brand_id}", ALFA).replace("{plataforma}", "chatgpt")
               .replace("{response_id}", "r1").replace("{data_cid}", "0x1:0x2"))
        if url.endswith("/respuestas"):
            url += "?plataforma=chatgpt&pregunta=1.1"
        assert cliente.get(url).status_code == 404, url
    assert cliente.get("/auth/config").json()["con_respuestas"] is False


def test_el_panel_no_necesita_el_detalle_de_fuentes(tmp_path, monkeypatch):
    """El panel sirve `comunes/fuentes.json`. El detalle con URL (decenas de
    MB con datos reales) es para análisis: el validador lo lee para
    comprobar que `fuentes.json` es su agregado, y después nada más lo toca.
    Se borra apenas termina la validación: el panel tiene que arrancar y
    servir exactamente lo mismo que con la muestra intacta."""
    import shutil

    from segunlaia.api.panel.paquete import carga
    from segunlaia.paquete_de_datos import esquema

    copia = tmp_path / "p"
    shutil.copytree(MUESTRA, copia)
    detalle = copia / esquema.DETALLE_CSV
    assert detalle.is_file()
    validar = esquema.validar_paquete
    borrados = []

    def validar_y_borrar(carpeta, **kw):
        man = validar(carpeta, **kw)
        if Path(carpeta) == copia:
            detalle.unlink()
            borrados.append(detalle)
        return man

    monkeypatch.setattr(carga.esquema, "validar_paquete", validar_y_borrar)
    sin_detalle = TestClient(entrada.construir_desde_paquete(copia, env={}))
    assert borrados and not detalle.exists()
    intacto = TestClient(entrada.construir_desde_paquete(MUESTRA, env={}))
    for url in [u for us in PANTALLAS.values() for u in us]:
        a, b = intacto.get(url), sin_detalle.get(url)
        assert (b.status_code, b.json()) == (a.status_code, a.json()), url


# ── Los valores ya vienen como los muestra el sitio ───────────────────────

#: Una marca que el código del panel oculta por decisión en el rubro de la
#: muestra. El exportador ya la sacó del paquete y la descontó de
#: `categoria_marcas`; el panel no debe descontarla otra vez.
OCULTA_DEL_CODIGO = (RUBRO, "marca-oculta-por-el-codigo")


def _categoria_marcas_del_archivo() -> int:
    filas = [f for f in _leer("visibilidad.json")["puntajes"] if f["category_id"] == RUBRO]
    assert len({f["categoria_marcas"] for f in filas}) == 1
    return filas[0]["categoria_marcas"]


def _lo_que_muestra(c: TestClient) -> dict:
    cat = next(x for x in c.get("/api/categorias").json()["categorias"]
               if x["category_id"] == RUBRO)
    return {"categoria_marcas": cat["categoria_marcas"], "marcas": cat["marcas"]}


def test_categoria_marcas_es_el_del_archivo(cliente):
    n = _categoria_marcas_del_archivo()
    assert _lo_que_muestra(cliente) == {"categoria_marcas": n, "marcas": n}


@pytest.fixture
def con_oculta_del_codigo(monkeypatch):
    from segunlaia.api.panel import sin_menciones as SM

    monkeypatch.setattr(SM, "OCULTAS_POR_DECISION",
                        SM.OCULTAS_POR_DECISION | {OCULTA_DEL_CODIGO})


def test_no_descuenta_otra_vez_las_ocultas_del_codigo(con_oculta_del_codigo):
    """El árbol público agrega a la lista del código las ocultas solo
    públicas; aquí se simula una en el rubro de la muestra. El panel del
    paquete muestra el número del archivo, en la lista de rubros y en las
    filas del almacén."""
    from segunlaia.api.panel.paquete.carga import cargar_paquete

    n = _categoria_marcas_del_archivo()
    c = TestClient(entrada.construir_desde_paquete(MUESTRA, env={}))
    assert _lo_que_muestra(c) == {"categoria_marcas": n, "marcas": n}
    p = cargar_paquete(MUESTRA)
    for st in (p.visibilidad, p.confiabilidad, p.recomendacion):
        assert st.marca(ALFA, RUBRO)["categoria_marcas"] == n
        assert {f["categoria_marcas"] for f in st.ranking(RUBRO)} == {n}


def test_control_el_almacen_estatico_si_descuenta(con_oculta_del_codigo):
    """El control del anterior: con los mismos datos, el almacén estático de
    siempre descuenta la oculta del código. Si no, el anterior no probaría
    nada; y prueba que su comportamiento no cambió."""
    from segunlaia.api.panel.store import PanelStoreEstatico

    n = _categoria_marcas_del_archivo()
    st = PanelStoreEstatico(_leer("visibilidad.json"))
    assert st.marca(ALFA, RUBRO)["categoria_marcas"] == n - 1


# ── Lo que el paquete trae calculado y el panel no recalcula ──────────────


def test_el_resumen_del_rubro_es_el_del_manifiesto(tmp_path):
    """`puntaje_medio`, `puntaje_max` y `marcas_en_cero` del manifiesto: el
    sitio los calcula sobre marcas que el paquete no trae. Se ponen valores
    que las filas del paquete no darían."""
    from tests.api.panel.test_paquete_carga import reescribir

    def cambiar(rubros):
        r = next(x for x in rubros if x["category_id"] == RUBRO)
        r.update(puntaje_medio=50.5, puntaje_max=99.0, marcas_en_cero=1)

    c = TestClient(entrada.construir_desde_paquete(
        reescribir(tmp_path / "p", rubros=cambiar), env={}))
    cat = next(x for x in c.get("/api/categorias").json()["categorias"]
               if x["category_id"] == RUBRO)
    assert (cat["puntaje_medio"], cat["puntaje_max"], cat["marcas_en_cero"]) == (
        50.5, 99.0, 1)


def test_el_resumen_de_la_muestra_es_el_del_manifiesto(cliente):
    r = next(x for x in _leer("manifiesto.json")["rubros"] if x["category_id"] == RUBRO)
    cat = next(x for x in cliente.get("/api/categorias").json()["categorias"]
               if x["category_id"] == RUBRO)
    assert {k: cat[k] for k in ("puntaje_medio", "puntaje_max", "marcas_en_cero")} == {
        k: r[k] for k in ("puntaje_medio", "puntaje_max", "marcas_en_cero")}


def test_la_cifra_de_la_portada_cuenta_lo_que_el_paquete_trae(cliente):
    """«N marcas en M rubros» cuenta las marcas visibles y los rubros del
    paquete, no la medición completa de `manifiesto.universo`."""
    from segunlaia.api.panel.paquete.carga import universo_del_paquete
    man = _leer("manifiesto.json")
    assert man["universo"] == {"marcas": 4, "rubros": 3}
    orden = cliente.get("/api/categorias/orden").json()
    visibles = {m["brand_id"] for c in orden["categorias"] for m in c["marcas"]}
    assert orden["universo"] == {"marcas": len(visibles), "rubros": len(orden["categorias"])}
    assert orden["universo"] == {"marcas": 2, "rubros": 1}
    assert universo_del_paquete(man["rubros"], _leer("visibilidad.json")["puntajes"]) == orden["universo"]


def test_el_universo_del_paquete_solo_cuenta_sus_rubros():
    from segunlaia.api.panel.paquete.carga import universo_del_paquete
    filas = [{"category_id": "a", "brand_id": "x"}, {"category_id": "b", "brand_id": "x"},
             {"category_id": "b", "brand_id": "y"}, {"category_id": "c", "brand_id": "z"}]
    assert universo_del_paquete([{"category_id": "a"}, {"category_id": "b"}], filas) == {
        "marcas": 2, "rubros": 2}


def test_la_portada_sabe_que_es_un_paquete(cliente):
    """Con la marca, la portada describe lo que el paquete trae y no promete
    rubros que vendrán («El resto llegará muy pronto» es del sitio público)."""
    assert cliente.get("/api/categorias/orden").json()["paquete"] is True
    rubros = (Path(__file__).resolve().parents[3] / "segunlaia/api/panel/static/rubros.js").read_text()
    assert "Este paquete trae ${totalMarcas}" in rubros
    assert "if (!interno() && !paquete) texto.append(beta);" in rubros


OTRO_RUBRO = "rubro-ficticio-dos"


def _alfa_en_dos_rubros(destino: Path) -> Path:
    """La muestra con un segundo rubro en que también está alfa."""
    from tests.api.panel.test_paquete_carga import reescribir

    def rubros(rs):
        base = next(r for r in rs if r["category_id"] == RUBRO)
        rs.append({**base, "category_id": OTRO_RUBRO, "nombre": "Rubro ficticio dos",
                   "puntaje_medio": 62.5, "puntaje_max": 62.5, "marcas_en_cero": 0})

    def dimensiones(dims):
        for obj in dims.values():
            fila = next(f for f in obj["puntajes"]
                        if f["brand_id"] == ALFA and f["category_id"] == RUBRO)
            obj["puntajes"].append({**fila, "category_id": OTRO_RUBRO,
                                    "categoria_marcas": 1, "posicion_categoria": 1,
                                    "empatada_con": [], "percentil_en_categoria": 50.0})

    return reescribir(destino, rubros=rubros, dimensiones=dimensiones)


def _en_varias(c: TestClient, cid: str) -> dict[str, bool]:
    d = c.get(f"/api/categoria/{cid}").json()
    return {m["brand_id"]: m.get("en_varias_categorias", False)
            for b in d["bandas"] for m in b["marcas"]}


def test_el_desglose_marca_las_marcas_en_varios_rubros(tmp_path):
    """Sin la configuración de marcas, el desglose marca `en_varias_categorias`
    con las filas visibles de Visibilidad, como la grilla: el front abre la
    ficha de ESE rubro."""
    c = TestClient(entrada.construir_desde_paquete(_alfa_en_dos_rubros(tmp_path / "p"), env={}))
    for cid in (RUBRO, OTRO_RUBRO):
        marcas = _en_varias(c, cid)
        assert marcas[ALFA] is True, cid
        assert not any(v for b, v in marcas.items() if b != ALFA), cid
    grilla = {m["brand_id"]: m.get("en_varias_categorias", False)
              for t in c.get("/api/grilla").json()["categorias"] for m in t["lista"]}
    assert grilla[ALFA] is True


def test_la_muestra_no_marca_a_nadie_en_varios_rubros(cliente):
    """Alfa y beta están cada una en un solo rubro."""
    assert not any(_en_varias(cliente, RUBRO).values())


def _grupos() -> dict:
    return _leer("comunes/grupos.json")


def test_las_fuentes_usan_los_grupos_del_paquete(cliente):
    """`del_grupo` y los nombres de `/fuentes` salen de `comunes/grupos.json`
    (no del YAML, que no conoce a las marcas de la muestra), y los oficiales
    de los miembros que no están en el paquete, de `oficiales.json`."""
    g = _grupos()
    oficiales = _leer("comunes/oficiales.json")
    d = cliente.get(f"/api/marca/{ALFA}/fuentes").json()
    miembros = g["del_grupo"][ALFA]
    assert [m["marca"] for m in d["oficiales_por_marca"]] == miembros
    for m in d["oficiales_por_marca"]:
        assert m["nombre"] == g["nombres"][m["marca"]]
        assert m["sitios"] == sum(1 for o in oficiales
                                  if o["brand_id"] == m["marca"] and o["tipo"] == "sitio")
    sin = set(g["sin_oficiales"])
    assert sin and all(m["sitios"] == m["cuentas"] == 0
                       for m in d["oficiales_por_marca"] if m["marca"] in sin)
    fuera = [b for b in miembros if b not in (ALFA, BETA)]
    assert any(m["sitios"] for m in d["oficiales_por_marca"] if m["marca"] in fuera), (
        "un miembro fuera del paquete con oficiales")
    esperado = {"sitios": 0, "cuentas": 0}
    for o in oficiales:
        if o["brand_id"] in miembros:
            esperado["sitios" if o["tipo"] == "sitio" else "cuentas"] += 1
    assert d["oficiales"]["del_grupo"] == esperado


def test_una_marca_oculta_redirige_a_su_rubro(cliente):
    """Como producción: la ficha de una marca que el sitio oculta lleva a la
    lista de su rubro; sus rutas de datos siguen en 404."""
    redir = _leer("comunes/redirecciones.json")
    assert redir
    for bid, cid in redir.items():
        for url in (f"/api/marca/{bid}", f"/api/marca/{bid}?categoria={cid}"):
            r = cliente.get(url)
            assert r.status_code == 200, url
            assert r.json()["redirigir_a"]["categoria"] == cid
            assert r.json()["redirigir_a"]["nombre"] == _nombre_del_manifiesto()
        assert cliente.get(f"/api/marca/{bid}/fuentes").status_code == 404
        assert cliente.get(f"/api/marca/{bid}/cualitativa").status_code == 404


def test_una_marca_que_no_existe_sigue_en_404(cliente):
    assert cliente.get("/api/marca/no-existe").status_code == 404


# ── Sin el YAML de marcas: todo sale del paquete ──────────────────────────


def _yaml_distinto(destino: Path) -> dict:
    """Un YAML de marcas y categorías que contradice al paquete: las marcas
    de la muestra con otros nombres, en dos rubros, con una madre y una
    marca de más sin filas; sobre el YAML real del repositorio."""
    import yaml

    cats = yaml.safe_load((RAIZ / "data" / "categories.alpha.yaml").read_text(encoding="utf-8"))
    marcas = yaml.safe_load((RAIZ / "data" / "brands.alpha.yaml").read_text(encoding="utf-8"))
    base_cat = next(c for c in cats["categories"] if not c.get("especial"))
    for cid in (RUBRO, f"{RUBRO}-hogar", f"{RUBRO}-empresas"):
        cats["categories"].append({**base_cat, "category_id": cid, "name": f"Otro {cid}"})
    base = {"segmento": "B2C", "tipo_entidad": "empresa", "riesgo_matching": "bajo",
            "aliases": []}
    marcas["brands"] += [
        {**base, "brand_id": "madre-del-yaml", "name": "Madre del YAML",
         "category_ids": ["grupos-holdings", RUBRO]},
        {**base, "brand_id": ALFA, "name": "Alfa según el YAML",
         "category_ids": [RUBRO, f"{RUBRO}-hogar"], "marca_madre": "madre-del-yaml"},
        {**base, "brand_id": BETA, "name": "Beta según el YAML",
         "category_ids": [RUBRO, f"{RUBRO}-empresas"], "marca_madre": "madre-del-yaml"},
        {**base, "brand_id": "sin-filas-del-yaml", "name": "Sin filas",
         "category_id": RUBRO},
    ]
    destino.mkdir()
    (destino / "c.yaml").write_text(yaml.safe_dump(cats, allow_unicode=True), encoding="utf-8")
    (destino / "b.yaml").write_text(yaml.safe_dump(marcas, allow_unicode=True), encoding="utf-8")
    return {"BRANDS_ALPHA": str(destino / "b.yaml"),
            "CATEGORIES_ALPHA": str(destino / "c.yaml")}


#: Lo que se compara entre entornos: las pantallas, la portada de rubros y
#: las rutas de una marca que el YAML nombra y el paquete no trae.
COMPARADAS = [u for us in PANTALLAS.values() for u in us] + [
    "/api/categorias/orden", f"/api/marca/{ALFA}/fuentes",
    "/api/marca/madre-del-yaml", "/api/marca/sin-filas-del-yaml",
    "/api/marca/sin-filas-del-yaml/fuentes", "/api/marca/sin-filas-del-yaml/cualitativa"]


def test_se_sirve_igual_con_cualquier_yaml_de_marcas(tmp_path):
    """El modo paquete no lee la jerarquía del repositorio: un paquete de
    otra medición, o con un YAML de otra versión, se ve igual. Se levanta la
    muestra sin YAML, con el del repositorio y con uno que contradice al
    paquete, y cada respuesta tiene que ser idéntica."""
    from segunlaia.api.panel.jerarquia import Jerarquia

    distinto = _yaml_distinto(tmp_path / "yaml")
    jer = Jerarquia.desde_yaml(Path(distinto["BRANDS_ALPHA"]), Path(distinto["CATEGORIES_ALPHA"]))
    assert jer.nombre(ALFA) == "Alfa según el YAML" and jer.es_grupo("madre-del-yaml")
    entornos = {
        "sin YAML": {"BRANDS_ALPHA": str(tmp_path / "no.yaml"),
                     "CATEGORIES_ALPHA": str(tmp_path / "no.yaml")},
        "YAML del repositorio": {},
        "YAML distinto": distinto,
    }
    respuestas = {}
    for nombre, env in entornos.items():
        c = TestClient(entrada.construir_desde_paquete(MUESTRA, env=env))
        respuestas[nombre] = {u: (r.status_code, r.json())
                              for u in COMPARADAS for r in [c.get(u)]}
    base = respuestas["sin YAML"]
    for nombre, r in respuestas.items():
        for u in COMPARADAS:
            assert r[u] == base[u], f"{u} cambia con {nombre}"


def test_sin_grupos_como_el_sitio_publico(cliente):
    """El sitio público lista rubros y con lista no publica grupos: ni la
    ficha de una madre ni el bloque `grupo`, la madre o las hijas en la
    ficha de una marca (`_grupos()` y `_no_publicada` de `app.py`,
    `test_rubro_no_publicado.py` §5). El modo paquete muestra lo mismo; la
    madre del grupo de la muestra no tiene ficha."""
    madres = [b for b in _leer("comunes/grupos.json")["nombres"]
              if b not in {f["brand_id"] for f in _leer("visibilidad.json")["puntajes"]}]
    assert madres
    for b in madres:
        assert cliente.get(f"/api/marca/{b}").status_code == 404, b
    f = cliente.get(f"/api/marca/{ALFA}").json()
    assert "grupo" not in f
    assert f["jerarquia"] == {"madre": None, "hijas": []}


# ── Quien lo levanta no es nadie ──────────────────────────────────────────


def test_quien_lo_levanta_no_queda_identificado(cliente):
    """Con el verificador del modo local, cualquier token sería
    `local@<dominio>`: con el dominio de la organización, `es_de_la_organizacion`. Aquí ningún
    token abre nada."""
    for token in ("local", "cualquiera"):
        h = {"Authorization": f"Bearer {token}"}
        assert cliente.get("/auth/puerta", headers=h).status_code == 401, token
        assert cliente.post("/api/feedback", headers=h, json={}).status_code == 401
    with pytest.raises(Exception):
        entrada._verificador_sin_cuentas("local")


def test_la_cualitativa_no_trae_zona_privada_ni_con_token(cliente):
    r = cliente.get(f"/api/marca/{ALFA}/cualitativa",
                    headers={"Authorization": "Bearer local"})
    assert r.status_code == 200
    assert "privada" not in r.json()


# ── Lo que recibe la aplicación ───────────────────────────────────────────


def test_las_decisiones_son_none_porque_ya_vienen_aplicadas(monkeypatch):
    """`decisiones_cualitativa=None` no es «sin moderación»: la zona
    cualitativa del paquete se calculó con las decisiones vigentes y se sirve
    tal cual. Sin BigQuery, Firestore, Storage ni Places."""
    recibido = {}

    def falsa(store, **kw):
        recibido.update(kw, store=store)
        return object()

    monkeypatch.setattr(entrada, "create_panel_app", falsa)
    entrada.construir_desde_paquete(MUESTRA, env={})
    assert recibido["decisiones_cualitativa"] is None
    assert recibido["fotos"] is None
    assert recibido["con_respuestas"] is False
    assert recibido["resolutor"] is None
    assert recibido["portada_publica"] is True
    assert recibido["token_verifier"] is entrada._verificador_sin_cuentas
    assert recibido["oficiales"].documentos() == _leer("comunes/oficiales.json")
    assert recibido["store"].categorias_listadas == (RUBRO,)


# ── No se enciende en Cloud Run ───────────────────────────────────────────


@pytest.mark.parametrize("senal", ["K_SERVICE", "K_REVISION", "CLOUD_RUN_JOB",
                                   "GAE_ENV", "FUNCTION_TARGET"])
def test_no_arranca_en_un_runtime_administrado(senal):
    with pytest.raises(SystemExit) as e:
        entrada.construir_desde_paquete(MUESTRA, env={senal: "x"})
    assert senal in str(e.value)


def test_el_arranque_tampoco(monkeypatch):
    monkeypatch.setenv("K_SERVICE", "panel")
    monkeypatch.setattr(os, "environ", dict(os.environ))
    with pytest.raises(SystemExit):
        arranque.main([str(MUESTRA)])


# ── Sin proyecto ni credenciales ──────────────────────────────────────────

#: El repositorio abierto no tiene proyecto por omisión: importar `store.py`
#: sin `GCP_PROJECT` falla. Aquí se simula eso sobre `entorno`, y se prohíbe
#: pedir credenciales de Google.
_PRELUDIO = textwrap.dedent("""
    import json, os, sys
    import google.auth
    from segunlaia import entorno

    def _sin_omision():
        v = (os.environ.get("GCP_PROJECT") or "").strip()
        if not v:
            raise RuntimeError("SIN-PROYECTO: falta GCP_PROJECT")
        return v

    entorno._proyecto_por_defecto = _sin_omision
    entorno._bucket_feedback_por_defecto = lambda: _sin_omision() + "-feedback"

    def _sin_credenciales(*a, **k):
        raise RuntimeError("SIN-CREDENCIALES: se pidieron credenciales de Google")

    google.auth.default = _sin_credenciales
""")

_RECORRIDO = textwrap.dedent("""
    from fastapi.testclient import TestClient
    from segunlaia.api.auth import valores_del_modo_local
    from segunlaia.api.panel.__main__ import construir_desde_paquete

    valores_del_modo_local(os.environ)
    c = TestClient(construir_desde_paquete(sys.argv[1]))
    estados = {u: c.get(u).status_code for u in json.loads(sys.argv[2])}
    print("ESTADOS=" + json.dumps(estados))
""")


def _proceso_sin_google(codigo: str, tmp_path: Path) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k not in (
        "GCP_PROJECT", "BQ_PROJECT", "GOOGLE_CLOUD_PROJECT",
        "GOOGLE_APPLICATION_CREDENTIALS", "FIREBASE_PROJECT_ID",
        "BUCKET_DE_FEEDBACK", "BUCKET_DE_LOGOS")}
    vacia = tmp_path / "gcloud-vacio"
    vacia.mkdir()
    env["CLOUDSDK_CONFIG"] = str(vacia)
    urls = [u for us in PANTALLAS.values() for u in us]
    return subprocess.run(
        [sys.executable, "-c", codigo, str(MUESTRA), json.dumps(urls)],
        cwd=RAIZ, env=env, capture_output=True, text=True, timeout=120)


def test_sin_proyecto_ni_credenciales_levanta_y_responde(tmp_path):
    codigo = (_PRELUDIO
              + "from segunlaia.api.panel.paquete.__main__ import aislar_de_google_cloud\n"
              + "aislar_de_google_cloud(os.environ)\n" + _RECORRIDO)
    r = _proceso_sin_google(codigo, tmp_path)
    assert r.returncode == 0, r.stderr[-2000:]
    linea = next(x for x in r.stdout.splitlines() if x.startswith("ESTADOS="))
    estados = json.loads(linea.removeprefix("ESTADOS="))
    assert estados and set(estados.values()) == {200}, estados


def test_sin_aislar_el_proyecto_el_import_falla(tmp_path):
    """El control del anterior: sin `aislar_de_google_cloud`, el mismo
    proceso no llega a construir el panel. Si esto pasara, el anterior no
    probaría nada."""
    r = _proceso_sin_google(_PRELUDIO + _RECORRIDO, tmp_path)
    assert r.returncode != 0
    assert "SIN-PROYECTO" in r.stderr, r.stderr[-2000:]
