"""El comparador de la ficha: comparar con otra marca (`?vs=`) y la cartera
(`&cartera=`), contrato C22 §8.

Sin navegador: la cartera del servidor (quién entra, el promedio de solo esas
marcas y el reparto de fuentes), las direcciones del front ejecutadas en Node
y que un invitado no reciba nada de la zona privada por estas rutas. Lo que se
ve en pantalla lo mira `test_comparador_pintado.py`.

**De dónde salen los números esperados.** Del fixture de Banca
(`ficha_banca.fixture.json`, valores de ejemplo) sumados a mano, no del
servidor: los puntajes de las tres marcas se leen en el fixture y la cuenta
está escrita al lado de cada aserción.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.panel import cartera as C
from tests.api.panel import datos_ficha as F

RAIZ = Path(__file__).resolve().parents[3]
H = {"Authorization": "Bearer x"}
APP_JS = RAIZ / "segunlaia/api/panel/static/app.js"


def _sin_ajustes(store):
    """El store sin marcas «sin menciones»: estas pruebas miran la consulta del
    promedio, no la regla (`test_sin_menciones.py`)."""
    store._ajustes_sin_menciones = lambda: {}
    return store


@pytest.fixture(scope="module")
def cliente() -> TestClient:
    return TestClient(F.servidor_de_ficha(True))


@pytest.fixture(scope="module")
def invitado() -> TestClient:
    return TestClient(F.servidor_de_ficha(True, invitado=True))


def _cartera(c: TestClient, marcas: str, **extra) -> dict:
    r = c.get(f"/api/marca/{F.BID}/cartera", params={"marcas": marcas, **extra}, headers=H)
    assert r.status_code == 200, r.text
    return r.json()


def _dim(d: dict, clave: str) -> dict:
    return next(x for x in d["dimensiones"] if x["clave"] == clave)


# ── Quién entra en la cartera ────────────────────────────────────────────


def test_la_lista_pedida_se_lee_sin_vacios_ni_repetidas() -> None:
    assert C.marcas_pedidas(" bci,,santander-chile , bci,") == ["bci", "santander-chile"]
    assert C.marcas_pedidas(None) == []


def test_la_marca_de_la_ficha_va_primero_y_las_validas_en_el_orden_pedido(cliente) -> None:
    d = _cartera(cliente, "santander-chile,bci")
    assert [m["brand_id"] for m in d["marcas"]] == [F.BID, "santander-chile", "bci"]
    assert [m["propia"] for m in d["marcas"]] == [True, False, False]
    assert d["ignoradas"] == []


def test_una_marca_de_otra_categoria_o_que_no_existe_se_ignora_y_se_devuelve(cliente) -> None:
    d = _cartera(cliente, f"bci,{F.UID},no-existe,{F.BID}")
    assert [m["brand_id"] for m in d["marcas"]] == [F.BID, "bci"], \
        "solo entran marcas de la categoría de la ficha"
    assert d["ignoradas"] == [F.UID, "no-existe", F.BID], \
        "lo que no entra vuelve en `ignoradas` para que la pantalla lo quite de la dirección"


def test_pasado_el_tope_las_que_sobran_se_ignoran() -> None:
    otras = [f"m{k}" for k in range(C.TOPE_DE_CARTERA + 3)]
    miembros, ignoradas = C.elegir_miembros("yo", otras, ["yo", *otras])
    assert miembros == ["yo", *otras[:C.TOPE_DE_CARTERA]]
    assert ignoradas == otras[C.TOPE_DE_CARTERA:]


def test_el_tope_del_front_es_el_del_servidor() -> None:
    m = re.search(r"const TOPE_DE_CARTERA = (\d+);", APP_JS.read_text(encoding="utf-8"))
    assert m and int(m.group(1)) == C.TOPE_DE_CARTERA


def test_una_marca_que_no_existe_o_fuera_de_su_categoria_da_404(cliente) -> None:
    assert cliente.get("/api/marca/no-existe/cartera", params={"marcas": "bci"}, headers=H).status_code == 404
    r = cliente.get(f"/api/marca/{F.BID}/cartera", params={"marcas": "bci", "categoria": F.UCID}, headers=H)
    assert r.status_code == 404


# ── El promedio de solo esas marcas ──────────────────────────────────────


def test_el_promedio_de_visibilidad_es_el_de_las_tres_marcas_y_no_el_de_la_categoria(cliente) -> None:
    d = _cartera(cliente, "bci,santander-chile")
    p = _dim(d, "visibilidad")["promedio"]
    # Del fixture: Banco de Chile 55,4853; Bci 83,452; Santander 77,6053.
    # (55,4853 + 83,452 + 77,6053) / 3 = 216,5426 / 3 = 72,180867
    assert p["marcas"] == 3
    assert p["puntaje"] == pytest.approx(72.180867, abs=1e-6)
    categoria = cliente.get(f"/api/marca/{F.BID}", headers=H).json()["promedio_categoria"]["visibilidad"]
    assert categoria["puntaje"] != pytest.approx(p["puntaje"], abs=0.01), "debe ser otro promedio que el de la categoría"


def test_el_promedio_por_plataforma_suma_sobre_las_marcas_de_la_cartera(cliente) -> None:
    d = _cartera(cliente, "bci,santander-chile")
    sup = {s["plataforma"]: s["puntaje"] for s in _dim(d, "visibilidad")["promedio"]["superficies"]}
    # ChatGPT: Banco de Chile 46,6667 (fixture); las otras, su puntaje × 1,15
    # redondeado a 4 decimales: Bci 95,9698 y Santander 89,2461.
    # (46,6667 + 95,9698 + 89,2461) / 3 = 231,8826 / 3 = 77,2942
    assert sup["chatgpt"] == pytest.approx(77.2942, abs=1e-4)


def test_el_promedio_de_confiabilidad_con_signo(cliente) -> None:
    d = _cartera(cliente, "bci,santander-chile")
    dim = _dim(d, "confiabilidad")
    # (92,95 + 49,98 + 40,3633) / 3 = 183,2933 / 3 = 61,097767
    assert dim["escala"] == "con_signo"
    assert dim["promedio"]["puntaje"] == pytest.approx(61.097767, abs=1e-6)
    assert {m["brand_id"]: m["puntaje"] for m in dim["marcas"]} == {
        F.BID: 92.95, "bci": 49.98, "santander-chile": 40.3633}


def test_el_reparto_de_fuentes_es_el_promedio_simple_de_los_porcentajes() -> None:
    def origen(propia, medios):
        total = propia + medios
        cats = [{"id": "corp_propia", "nombre": "Propias", "citas": propia},
                {"id": "main", "nombre": "Medios", "citas": medios}]
        return {"hay_datos": True, "total": total, "categorias": cats}
    r = C.fuentes_de_cartera([("a", "A", origen(30, 70)), ("b", "B", origen(10, 30)),
                              ("c", "C", {"hay_datos": False, "total": 0, "categorias": []}), ("d", "D", None)])
    # A: 30 % propias, 70 % medios. B: 25 % y 75 %. C y D sin citas: fuera.
    # Propias (30 + 25) / 2 = 27,5; medios (70 + 75) / 2 = 72,5.
    assert r["promedio"]["marcas"] == 2
    assert r["promedio"]["porcentajes"] == pytest.approx({"corp_propia": 27.5, "main": 72.5})
    assert [m["hay_datos"] for m in r["marcas"]] == [True, True, False, False]


def test_la_ruta_de_fuentes_de_la_cartera_promedia_las_marcas_con_citas(cliente) -> None:
    r = cliente.get(f"/api/marca/{F.BID}/cartera/fuentes", params={"marcas": "bci,santander-chile"}, headers=H)
    assert r.status_code == 200, r.text
    d = r.json()
    por = {m["brand_id"]: m for m in d["marcas"]}
    assert por["santander-chile"]["hay_datos"] is False
    assert d["promedio"]["marcas"] == 2
    for t in d["tipos"]:
        esperado = (por[F.BID]["porcentajes"][t["id"]] + por["bci"]["porcentajes"][t["id"]]) / 2
        assert d["promedio"]["porcentajes"][t["id"]] == pytest.approx(esperado)
    assert sum(d["promedio"]["porcentajes"].values()) == pytest.approx(100.0)


# ── Un invitado no recibe nada de la zona privada ────────────────────────

PRIVADAS = {"privada", "episodios", "quejas"}


def _claves(x) -> set:
    if isinstance(x, dict):
        return set(x) | set().union(*(_claves(v) for v in x.values()))
    if isinstance(x, list):
        return set().union(*(_claves(v) for v in x)) if x else set()
    return set()


@pytest.mark.parametrize("ruta", [
    f"/api/marca/{F.BID}/cartera?marcas=bci,santander-chile",
    f"/api/marca/{F.BID}/cartera/fuentes?marcas=bci,santander-chile",
    f"/api/marca/bci?categoria={F.CID}",
    "/api/marca/bci/fuentes",
])
def test_lo_que_pide_el_comparador_no_trae_nada_privado_a_un_invitado(invitado, ruta) -> None:
    r = invitado.get(ruta, headers=H)
    assert r.status_code == 200, r.text
    claves = _claves(r.json())
    assert not (claves & PRIVADAS), f"{ruta} trae claves de la zona privada: {claves & PRIVADAS}"


def test_el_front_solo_pide_la_zona_cualitativa_de_la_marca_de_la_ficha() -> None:
    """Una sola llamada a `/cualitativa` en todo el front, y con la marca de la
    ficha: la comparación no tiene forma de pedir la de otra marca."""
    codigo = re.sub(r"/\*.*?\*/", "", APP_JS.read_text(encoding="utf-8"), flags=re.S)
    assert codigo.count("/cualitativa") == 1
    assert len(re.findall(r"cargarCualitativa\(", codigo)) == 2, "una definición y una llamada"
    assert "cargarCualitativa(bid, d.category_id)" in codigo


# ── Las direcciones (`app.js` ejecutado en Node) ─────────────────────────


@pytest.fixture(scope="module")
def rutas() -> dict:
    if not shutil.which("node"):
        pytest.skip("No se pudo ejecutar el front: falta `node` en el PATH.")
    casos = [
        "#/marca/banco-de-chile?vs=bci",
        "#/marca/banco-de-chile?vs=bci&cartera=santander-chile,bancoestado",
        "#/marca/banco-de-chile?vs=bci&cartera=santander-chile,,santander-chile",
        "#/marca/banco-de-chile?cartera=santander-chile",
        "#/marca/banco-de-chile?categoria=banca&vs=bci&cartera=itau-chile",
        "#/marca/banco-de-chile?vs=",
        "#/marca/banco-de-chile",
        "#/marca/a%20b?vs=c%26d&cartera=e%2Cf",
    ]
    r = subprocess.run(["node", str(Path(__file__).parent / "comparador_rutas_arnes.mjs"), json.dumps(casos)],
                       cwd=RAIZ, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    return {c["hash"]: c for c in out["casos"]} | {"_tope": out["tope"]}


def test_vs_se_lee_y_se_vuelve_a_escribir_igual(rutas) -> None:
    c = rutas["#/marca/banco-de-chile?vs=bci"]
    assert c["ruta"]["vs"] == "bci" and c["ruta"]["cartera"] == []
    assert c["canonico"] == "#/marca/banco-de-chile?vs=bci"


def test_la_cartera_se_lee_en_orden_y_sin_repetidas(rutas) -> None:
    c = rutas["#/marca/banco-de-chile?vs=bci&cartera=santander-chile,bancoestado"]
    assert c["ruta"]["cartera"] == ["santander-chile", "bancoestado"]
    assert c["canonico"] == "#/marca/banco-de-chile?vs=bci&cartera=santander-chile,bancoestado"
    c = rutas["#/marca/banco-de-chile?vs=bci&cartera=santander-chile,,santander-chile"]
    assert c["canonico"] == "#/marca/banco-de-chile?vs=bci&cartera=santander-chile"


def test_sin_vs_la_cartera_no_se_escribe(rutas) -> None:
    assert rutas["#/marca/banco-de-chile?cartera=santander-chile"]["canonico"] == "#/marca/banco-de-chile"
    assert rutas["#/marca/banco-de-chile?vs="]["canonico"] == "#/marca/banco-de-chile"


def test_la_categoria_va_antes_y_se_conserva(rutas) -> None:
    c = rutas["#/marca/banco-de-chile?categoria=banca&vs=bci&cartera=itau-chile"]
    assert c["canonico"] == "#/marca/banco-de-chile?categoria=banca&vs=bci&cartera=itau-chile"


def test_sin_comparacion_la_direccion_es_la_de_siempre(rutas) -> None:
    assert rutas["#/marca/banco-de-chile"]["canonico"] == "#/marca/banco-de-chile"


def test_los_identificadores_raros_van_codificados_y_vuelven_iguales(rutas) -> None:
    c = rutas["#/marca/a%20b?vs=c%26d&cartera=e%2Cf"]
    assert c["ruta"]["brand_id"] == "a b" and c["ruta"]["vs"] == "c&d"
    # `e%2Cf` ya decodificado es «e,f»: la coma separa marcas, así que son dos.
    assert c["ruta"]["cartera"] == ["e", "f"]
    assert c["canonico"] == "#/marca/a%20b?vs=c%26d&cartera=e,f"


# ── Los textos nuevos de la pantalla ─────────────────────────────────────

VOSEO = re.compile(
    r"\b(vos|tenés|podés|querés|elegí|agregá|quitá|sumá|compará|armá|buscá|tocá|pasá|"
    r"aplicá|cancelá|cambiá|mirá|acá)\b", re.I)


def _textos_del_comparador() -> list[str]:
    codigo = APP_JS.read_text(encoding="utf-8")
    ini = codigo.index("/* ── Comparar con otra marca y la cartera")
    fin = codigo.index("/* ── Fuentes citadas")
    trozo = codigo[ini:fin]
    trozo = re.sub(r"/\*.*?\*/", "", trozo, flags=re.S)
    trozo = re.sub(r"^\s*//.*$", "", trozo, flags=re.M)
    # Lo que va dentro de `${…}` es código, no texto: se quita antes de mirar.
    return [re.sub(r"\$\{[^}]*\}", "", m.group(2))
            for m in re.finditer(r'(["`])((?:[^"`\\]|\\.)*)\1', trozo)]


def test_los_textos_nuevos_no_traen_jerga_de_desarrollo() -> None:
    malos = [t for t in _textos_del_comparador()
             if re.search(r"DEC-\d|\.py\b|\.js\b|\.css\b|brand_id|matcher|corrida|de dónde sale", t)
             and not t.startswith("/api/") and "/api/" not in t]
    assert not malos, f"textos de pantalla con jerga de desarrollo: {malos}"


def test_los_textos_nuevos_no_usan_voseo() -> None:
    malos = [t for t in _textos_del_comparador() if VOSEO.search(t)]
    assert not malos, f"voseo en los textos del comparador: {malos}"


# ── El promedio de la cartera en BigQuery ────────────────────────────────


def test_el_promedio_de_la_cartera_en_BigQuery_filtra_por_esas_marcas_con_el_predicado_entero() -> None:
    from segunlaia.api.panel import store as st
    from tests.api.panel.test_ficha_c22 import ClienteConFilas

    c = ClienteConFilas([
        {"plataforma": None, "peso": None, "marcas": 3, "filas": 3, "suma": 150.0},
        {"plataforma": "chatgpt", "peso": 0.3, "marcas": 2, "filas": 2, "suma": 90.0},
    ])
    p = _sin_ajustes(st.BigQueryPanelStore(c)).promedio_de_marcas("banca", ("a", "b", "c"))
    sql, params = c.consultas[0]
    assert st._C11 in sql, "el predicado de C11 va completo"
    assert "brand_id IN UNNEST(@marcas)" in sql
    assert params["marcas"] == ["a", "b", "c"] and params["category_id"] == "banca"
    # 150 / 3 = 50; ChatGPT: 90 / 3 (las tres marcas, no las dos que traen la superficie) = 30.
    assert p == {"marcas": 3, "puntaje": 50.0, "superficies": [{"plataforma": "chatgpt", "puntaje": 30.0}]}


def test_el_promedio_de_la_cartera_no_se_confunde_con_el_de_la_categoria() -> None:
    """El de la categoría se guarda por categoría en el store; el de la cartera
    no puede salir de esa copia."""
    from segunlaia.api.panel import store as st
    from tests.api.panel.test_ficha_c22 import ClienteConFilas

    c = ClienteConFilas([{"plataforma": None, "peso": None, "marcas": 2, "filas": 2, "suma": 10.0}])
    s = _sin_ajustes(st.BigQueryPanelStore(c))
    s.promedio_de_categoria("banca")
    s.promedio_de_marcas("banca", ("a", "b"))
    assert len(c.consultas) == 2
    assert "@marcas" not in c.consultas[0][0] and "@marcas" in c.consultas[1][0]


def test_una_cartera_vacia_no_consulta() -> None:
    from segunlaia.api.panel import store as st
    from tests.api.panel.test_ficha_c22 import ClienteConFilas

    c = ClienteConFilas([])
    assert st.BigQueryPanelStore(c).promedio_de_marcas("banca", ()) == {"marcas": 0, "puntaje": None, "superficies": []}
    assert c.consultas == []
