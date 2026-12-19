"""El contrato del paquete de datos publicados: la muestra valida, y el
validador rechaza lo que el contrato excluye.

Cada caso de rechazo parte de una copia de la muestra, aplica UN cambio y
vuelve a firmar el manifiesto (salvo en los casos de la firma), para que el
único error posible sea el que se prueba.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path

import pytest

from segunlaia.paquete_de_datos import esquema as E
from tests.paquete_de_datos import muestra

RAIZ = Path(__file__).resolve().parents[2]
MUESTRA = muestra.CARPETA
DOC = RAIZ / "docs" / "PAQUETE_DE_DATOS.md"
ALFA = "cualitativa/alfa-ficticia.json"


# ------------------------------------------------------------------- apoyo

@pytest.fixture
def copia(tmp_path: Path) -> Path:
    destino = tmp_path / "paquete"
    shutil.copytree(MUESTRA, destino)
    return destino


def _leer(p: Path, ruta: str):
    return json.loads((p / ruta).read_text(encoding="utf-8"))


def _escribir(p: Path, ruta: str, obj) -> None:
    (p / ruta).write_bytes(E.json_canonico(obj))


def _firmar(p: Path) -> None:
    """Recalcula `archivos` del manifiesto con lo que hay en la carpeta."""
    man = _leer(p, "manifiesto.json")
    man["archivos"] = {
        f.relative_to(p).as_posix(): {"sha256": hashlib.sha256(f.read_bytes()).hexdigest(),
                                      "bytes": f.stat().st_size}
        for f in sorted(p.rglob("*")) if f.is_file() and f.name != "manifiesto.json"}
    _escribir(p, "manifiesto.json", man)


def _cambiar(p: Path, ruta: str, fn) -> None:
    obj = _leer(p, ruta)
    fn(obj)
    _escribir(p, ruta, obj)
    _firmar(p)


def _errores(p: Path, **k) -> list[str]:
    with pytest.raises(E.PaqueteInvalido) as e:
        E.validar_paquete(p, **k)
    return e.value.errores


def _uno(errores: list[str], patron: str) -> str:
    hits = [x for x in errores if re.search(patron, x)]
    assert hits, f"ningún error calza con {patron!r}: {errores}"
    return hits[0]


# ------------------------------------------------------------------ muestra

def test_la_muestra_valida():
    man = E.validar_paquete(MUESTRA)
    assert man[E.BANDERA_CON_RESPUESTAS] is False
    assert man["dimensiones"] == ["visibilidad", "confiabilidad", "recomendacion"]
    assert man["rubros"] == [{"category_id": muestra.RUBRO, "nombre": "Rubro ficticio",
                              **muestra._resumen(muestra.RUBRO)}]
    assert sorted(p.name for p in (MUESTRA / "cualitativa").iterdir()) == [
        f"{muestra.ALFA}.json", f"{muestra.BETA}.json"]


def test_la_muestra_es_la_salida_real_del_panel(tmp_path):
    """La cualitativa de la muestra sale de `ficha_para_pantalla` real y de
    `depurar_cualitativa`: regenerarla da los mismos bytes. Si la salida del
    panel cambia de forma, esto falla antes que el exportador real."""
    muestra.construir(tmp_path / "nueva")
    nuevos = {f.relative_to(tmp_path / "nueva").as_posix(): f.read_bytes()
              for f in (tmp_path / "nueva").rglob("*") if f.is_file()}
    viejos = {f.relative_to(MUESTRA).as_posix(): f.read_bytes()
              for f in MUESTRA.rglob("*") if f.is_file()}
    assert nuevos.keys() == viejos.keys()
    distintos = [r for r in nuevos if nuevos[r] != viejos[r]]
    assert not distintos, (f"la muestra no es la salida actual: {distintos}. "
                           "Regenerar con `python -m tests.paquete_de_datos.muestra`.")


def test_la_muestra_alcanza_para_las_pantallas_publicas():
    """Lo que piden las pantallas que siguen funcionando sin respuestas
    completas: tres dimensiones con superficies y conteos, apertura, fuentes
    con una cuenta oficial, y una zona cualitativa con todas sus secciones."""
    vis = _leer(MUESTRA, "visibilidad.json")
    assert {s["plataforma"] for ss in vis["superficies"].values() for s in ss} == set(E.PLATAFORMAS)
    assert vis["apertura"]
    assert _leer(MUESTRA, "confiabilidad.json")["conteo_confiabilidad"]
    assert _leer(MUESTRA, "recomendacion.json")["sin_menciones"]
    fuentes = [f for fs in _leer(MUESTRA, "comunes/fuentes.json").values() for f in fs]
    assert {"sitio", "red"} <= {f["oficial_tipo"] for f in fuentes}
    pub = _leer(MUESTRA, ALFA)["publica"]
    assert pub["como_te_describen"]["base"]["superficies"]
    assert pub["conviene"]["lentes"][0]["pregunta"]
    assert any(c["filas"] for c in pub["conviene"]["lentes"][0]["columnas"])
    assert {a["signo"] for a in pub["atributos_y_defectos"]} == {"+", "-"}
    assert all(a["respuestas"] for a in pub["atributos_y_defectos"])
    assert any(a["tema_libre"] for a in pub["atributos_y_defectos"])
    fi = pub["ficha_segun_ias"]
    assert fi["consenso"]["gerente_general"] and fi["consenso"]["controlador"]
    assert all(c["otros"] for c in fi["canales"].values())


def test_la_muestra_no_trae_contacto_ni_secciones_privadas():
    """Los ítems inventados SÍ traían teléfonos, correos, un WhatsApp, un
    episodio con persona y monto, y una queja: ninguno llega a la muestra."""
    texto = "".join(f.read_text(encoding="utf-8") for f in MUESTRA.rglob("*") if f.is_file())
    for prohibido in ("2000 0000", "0000 0000", "contacto@", "WhatsApp",
                      "Persona Ficticia Dos", "100 UTM", "Regulador Ficticio",
                      "quejas por demoras"):
        assert prohibido not in texto, prohibido
    assert "Persona Ficticia Uno" in texto  # los nombres de ejecutivos sí van


# --------------------------------------------------------------- lista blanca

def test_falla_con_una_clave_fuera_de_la_lista_blanca(copia):
    _cambiar(copia, "visibilidad.json",
             lambda d: d["puntajes"][0].__setitem__("comentario", "x"))
    _uno(_errores(copia), r"^visibilidad\.json:\.puntajes\[0\]\.comentario: clave fuera de la lista blanca")


def test_falla_con_una_clave_fuera_de_la_lista_blanca_en_la_cualitativa(copia):
    _cambiar(copia, ALFA, lambda d: d["publica"]["atributos_y_defectos"][0]["cita"]
             .__setitem__("titulo", "x"))
    _uno(_errores(copia), r"^cualitativa/alfa-ficticia\.json:.*\.cita\.titulo: clave fuera")


def test_falla_con_una_columna_csv_fuera_de_la_lista_blanca(copia):
    p = copia / "csv" / "puntajes.csv"
    lineas = p.read_text(encoding="utf-8").splitlines()
    p.write_text("\n".join([lineas[0] + ",comentario"] + [x + "," for x in lineas[1:]]) + "\n",
                 encoding="utf-8")
    _firmar(copia)
    _uno(_errores(copia), r"^csv/puntajes\.csv: columna 'comentario' fuera de la lista blanca")


def test_falla_si_el_csv_no_es_el_espejo_de_los_json(copia):
    p = copia / "csv" / "citas.csv"
    p.write_text(p.read_text(encoding="utf-8").replace("Alfa Ficticia", "Otra", 1),
                 encoding="utf-8")
    _firmar(copia)
    _uno(_errores(copia), r"^csv/citas\.csv: no es el espejo")


def test_falla_con_un_archivo_fuera_de_la_estructura(copia):
    _escribir(copia, "comunes/respuestas.json", {})
    _firmar(copia)
    _uno(_errores(copia), r"^comunes/respuestas\.json:/: archivo fuera de la estructura")


# ----------------------------------------------------------- claves prohibidas

@pytest.mark.parametrize("donde", ["grupo", "punto", "veredicto", "matriz"])
def test_falla_si_una_cita_trae_response_id(copia, donde):
    def poner(d):
        pub = d["publica"]
        objetivo = {
            "grupo": lambda: pub["atributos_y_defectos"][0]["cita"],
            "punto": lambda: pub["atributos_y_defectos"][0]["respuestas"][0]["cita"],
            "veredicto": lambda: pub["conviene"]["lentes"][0]["veredictos"][0],
            "matriz": lambda: pub["ficha_segun_ias"]["matriz"]["fundacion"]["chatgpt"],
        }[donde]()
        objetivo["response_id"] = "abc123"
    _cambiar(copia, ALFA, poner)
    _uno(_errores(copia), r"^cualitativa/alfa-ficticia\.json:.*\.response_id: "
                          r"clave prohibida \(identificador de respuesta\)")


@pytest.mark.parametrize("clave", ["pos_char", "largo"])
def test_falla_si_una_cita_trae_su_posicion(copia, clave):
    _cambiar(copia, ALFA, lambda d: d["publica"]["como_te_describen"]["base"]["que_es"][0]
             ["cita"].__setitem__(clave, 3))
    _uno(_errores(copia), rf"\.{clave}: clave prohibida")


@pytest.mark.parametrize("donde,clave", [
    ("raiz", "privada"), ("publica", "episodios"), ("publica", "quejas"),
    ("raiz", "ocultos"), ("raiz", "predicado"),
])
def test_falla_con_una_seccion_privada_de_episodio_o_de_queja(copia, donde, clave):
    def poner(d):
        (d if donde == "raiz" else d["publica"])[clave] = (
            {"episodios": [], "quejas": []} if clave == "privada" else [])
    _cambiar(copia, ALFA, poner)
    _uno(_errores(copia), rf"\.{clave}: clave prohibida")


def test_falla_con_una_url_o_un_titulo_en_las_fuentes(copia):
    def poner(d):
        d["alfa-ficticia"][0]["url_final"] = "https://alfa-ficticia.example/x"
        d["alfa-ficticia"][0]["title"] = "Página"
    _cambiar(copia, "comunes/fuentes.json", poner)
    errores = _errores(copia)
    _uno(errores, r"\.url_final: clave prohibida \(URL completa")
    _uno(errores, r"\.title: clave prohibida")


def test_falla_con_una_categoria_de_fuente_que_el_panel_publicado_no_tiene(copia):
    _cambiar(copia, "comunes/fuentes.json",
             lambda d: d["alfa-ficticia"][2].__setitem__("categoria", "gremio"))
    _uno(_errores(copia), r"\.categoria: valor 'gremio' fuera de")


def test_falla_con_una_columna_prohibida_en_un_csv(copia):
    p = copia / "csv" / "citas.csv"
    lineas = p.read_text(encoding="utf-8").splitlines()
    p.write_text("\n".join([lineas[0] + ",response_id"] + [x + ",r1" for x in lineas[1:]]) + "\n",
                 encoding="utf-8")
    _firmar(copia)
    _uno(_errores(copia), r"^csv/citas\.csv: columna prohibida 'response_id'")


# -------------------------------------------------------------------- contacto

def test_falla_con_telefonos_o_correos_en_los_canales(copia):
    def poner(d):
        canal = d["publica"]["ficha_segun_ias"]["canales"]["chatgpt"]
        canal["telefonos"] = ["+56 2 2000 0000"]
        canal["correos"] = ["a@b.example"]
    _cambiar(copia, ALFA, poner)
    errores = _errores(copia)
    _uno(errores, r"\.telefonos: clave prohibida \(teléfono")
    _uno(errores, r"\.correos: clave prohibida \(correo")


def test_falla_con_un_telefono_en_otros_canales(copia):
    _cambiar(copia, ALFA, lambda d: d["publica"]["ficha_segun_ias"]["canales"]["chatgpt"]
             ["otros"].append("WhatsApp +56 9 1234 5678"))
    _uno(_errores(copia), r"canales\.chatgpt\.otros\[1\]: teléfono de contacto")


def test_falla_con_un_correo_en_la_matriz(copia):
    _cambiar(copia, ALFA, lambda d: d["publica"]["ficha_segun_ias"]["matriz"]["fundacion"]
             ["chatgpt"].__setitem__("valor", "escribir a gerencia@alfa-ficticia.example"))
    _uno(_errores(copia), r"matriz\.fundacion\.chatgpt\.valor: correo de contacto")


def test_un_anio_o_un_tamano_no_son_telefonos():
    assert not E._parece_telefono("1990")
    assert not E._parece_telefono("12.000 empleados")
    assert E._parece_telefono("+56 9 1234 5678")
    assert E._parece_telefono("wa.me/56912345678")


def test_depurar_quita_contacto_y_referencias_y_deja_los_nombres():
    salida = {
        "brand_id": "x", "predicado": {"run_id": "r"}, "ocultos": {},
        "privada": {"episodios": []},
        "publica": {"atributos_y_defectos": [{"response_ids": ["r1"], "cita": {
            "texto": "t", "response_id": "r1", "pos_char": 1, "largo": 1}}],
            "ficha_segun_ias": {
                "matriz": {"gerente_general": {"chatgpt": {"valor": "Persona", "response_id": "r", "pos_char": 2}}},
                "canales": {"chatgpt": {"sitio": "x.example", "telefonos": ["1"], "correos": ["c"],
                                        "otros": ["App", "+56 2 2345 6789", "a@b.example"]}}}},
        "nombres_de_superficie": {}, "nombres_de_perfil": {},
    }
    d = E.depurar_cualitativa(salida)
    assert sorted(d) == ["brand_id", "nombres_de_perfil", "nombres_de_superficie", "publica"]
    assert d["publica"]["atributos_y_defectos"] == [{"cita": {"texto": "t"}}]
    fi = d["publica"]["ficha_segun_ias"]
    assert fi["matriz"] == {"gerente_general": {"chatgpt": {"valor": "Persona"}}}
    assert fi["canales"] == {"chatgpt": {"sitio": "x.example", "otros": ["App"]}}


# ------------------------------------------------------------------- rubros

def test_falla_si_el_manifiesto_omite_un_rubro(copia):
    man = _leer(copia, "manifiesto.json")
    man["rubros"] = []
    _escribir(copia, "manifiesto.json", man)
    errores = _errores(copia)
    _uno(errores, r"visibilidad\.json: rubros fuera del manifiesto \['rubro-ficticio'\]")
    _uno(errores, r"manifiesto\.json:\.rubros: no coincide con los rubros de visibilidad\.json")


def test_falla_si_el_manifiesto_declara_un_rubro_sin_filas(copia):
    """Un rubro listado sin filas no se inventa: el sitio no muestra tarjeta."""
    man = _leer(copia, "manifiesto.json")
    man["rubros"].append({"category_id": "rubro-sin-filas", "nombre": "Sin filas",
                          "puntaje_medio": 1.0,
                          "puntaje_max": 1.0, "marcas_en_cero": 0})
    _escribir(copia, "manifiesto.json", man)
    _uno(_errores(copia), r"manifiesto\.json:\.rubros: no coincide con los rubros de visibilidad\.json")


def test_una_pregunta_de_rubro_es_de_un_rubro_del_manifiesto(copia):
    def poner(d):
        p = next(x for x in d if x["nivel"] == "categoria")
        p["category_id"] = "rubro-ajeno"
        p["pregunta_id"] = E.id_de_pregunta("categoria", "rubro-ajeno",
                                            p["reactivo_id"], p["registro"])
    _cambiar(copia, "comunes/preguntas.json", poner)
    _uno(_errores(copia), r"comunes: rubro 'rubro-ajeno' fuera del manifiesto")


# ------------------------------------------------------- detalle de fuentes

DETALLE = E.DETALLE_CSV


def _detalle(p: Path) -> list[dict]:
    filas, errores = E.leer_csv_canonico(DETALLE, (p / DETALLE).read_bytes())
    assert not errores
    return filas


def _cambiar_detalle(p: Path, fn) -> None:
    filas = _detalle(p)
    fn(filas)
    (p / DETALLE).write_bytes(E.texto_csv(E.COLUMNAS_CSV[DETALLE], filas))
    _firmar(p)


def test_la_tabla_agregada_cuadra_con_el_detalle():
    """La tabla del panel es la agregación del detalle, fila por fila, y el
    total de citas de cada marca es el número de fuentes de nivel marca."""
    detalle = _detalle(MUESTRA)
    fuentes = _leer(MUESTRA, "comunes/fuentes.json")
    assert E.reconstruir_fuentes(detalle) == fuentes
    for bid, filas in fuentes.items():
        assert sum(f["citas"] for f in filas) == sum(
            1 for d in detalle if d["nivel"] == "marca" and d["brand_id"] == bid)
    # La muestra ejercita lo que el contrato distingue.
    assert {d["nivel"] for d in detalle} == {"marca", "categoria"}
    assert {d["estado_url"] for d in detalle} == set(E.ESTADOS_URL)
    assert all(d["url"].startswith("https://") and ".example/" in d["url"]
               for d in detalle if d["url"])


def test_falla_si_la_tabla_agregada_no_es_la_del_detalle(copia):
    _cambiar(copia, "comunes/fuentes.json",
             lambda d: d["alfa-ficticia"][0].__setitem__("citas", 99))
    _uno(_errores(copia), r"^comunes/fuentes\.json: no es la agregación de csv/fuentes_detalle\.csv")


def test_url_solo_va_en_el_detalle(copia):
    _cambiar(copia, "comunes/fuentes.json",
             lambda d: d["alfa-ficticia"][0].__setitem__("url", "https://alfa-ficticia.example/"))
    _uno(_errores(copia), r"^comunes/fuentes\.json:\.alfa-ficticia\[0\]\.url: clave prohibida")


def test_url_no_va_en_otro_csv(copia):
    p = copia / "csv" / "fuentes.csv"
    lineas = p.read_text(encoding="utf-8").splitlines()
    p.write_text("\n".join([lineas[0] + ",url"] + [x + "," for x in lineas[1:]]) + "\n",
                 encoding="utf-8")
    _firmar(copia)
    _uno(_errores(copia), r"^csv/fuentes\.csv: columna prohibida 'url'")


@pytest.mark.parametrize("clave", ["url_final", "url_original", "title"])
def test_el_detalle_no_lleva_la_url_original_ni_el_titulo(copia, clave):
    p = copia / DETALLE
    lineas = p.read_text(encoding="utf-8").splitlines()
    p.write_text("\n".join([lineas[0] + f",{clave}"] + [x + ",x" for x in lineas[1:]]) + "\n",
                 encoding="utf-8")
    _firmar(copia)
    _uno(_errores(copia), rf"^csv/fuentes_detalle\.csv: columna prohibida '{clave}'")


def test_una_cita_de_la_zona_cualitativa_no_lleva_respuesta_ref(copia):
    _cambiar(copia, ALFA, lambda d: d["publica"]["atributos_y_defectos"][0]["cita"]
             .__setitem__("respuesta_ref", "r0123456789abcdef"))
    _uno(_errores(copia), r"\.cita\.respuesta_ref: clave prohibida \(identificador de respuesta del paquete")


@pytest.mark.parametrize("ruta", ["comunes/fuentes.json", "comunes/preguntas.json"])
def test_respuesta_ref_no_va_fuera_del_detalle(copia, ruta):
    def poner(d):
        fila = d["alfa-ficticia"][0] if isinstance(d, dict) else d[0]
        fila["respuesta_ref"] = "r0123456789abcdef"
    _cambiar(copia, ruta, poner)
    _uno(_errores(copia), rf"^{re.escape(ruta)}:.*\.respuesta_ref: clave prohibida")


def test_respuesta_ref_no_va_en_otro_csv(copia):
    p = copia / "csv" / "citas.csv"
    lineas = p.read_text(encoding="utf-8").splitlines()
    p.write_text("\n".join([lineas[0] + ",respuesta_ref"] + [x + ",r0123456789abcdef" for x in lineas[1:]]) + "\n",
                 encoding="utf-8")
    _firmar(copia)
    _uno(_errores(copia), r"^csv/citas\.csv: columna prohibida 'respuesta_ref'")


def test_el_detalle_no_existe_en_json(copia):
    _escribir(copia, "comunes/fuentes_detalle.json", _detalle(copia))
    _firmar(copia)
    _uno(_errores(copia), r"^comunes/fuentes_detalle\.json:/: archivo fuera de la estructura")


def test_el_detalle_es_un_csv_tipado_e_inequivoco(copia):
    """Vacío = nulo; `repeticion` y `orden` son enteros; nada más se tipa."""
    filas = _detalle(MUESTRA)
    pendiente = next(f for f in filas if f["estado_url"] == "pendiente")
    assert pendiente["url"] is None and isinstance(pendiente["orden"], int)
    assert all(f["brand_id"] is None for f in filas if f["nivel"] == "categoria")
    p = copia / DETALLE
    p.write_text(p.read_text(encoding="utf-8").replace(",1,1,https", ",uno,1,https", 1),
                 encoding="utf-8")
    _firmar(copia)
    _uno(_errores(copia), r"^csv/fuentes_detalle\.csv:\[0\]\.repeticion: 'uno' no es un entero")


def test_el_detalle_esta_en_forma_canonica(copia):
    p = copia / DETALLE
    p.write_bytes(p.read_bytes().replace(b"\n", b"\r\n"))
    _firmar(copia)
    _uno(_errores(copia), r"^csv/fuentes_detalle\.csv: no está escrito en la forma canónica")


def test_url_nula_si_y_solo_si_pendiente(copia):
    def poner(d):
        i = next(k for k, f in enumerate(d) if f["estado_url"] == "no_requeria")
        d[i]["url"] = None
    _cambiar_detalle(copia, poner)
    _uno(_errores(copia), r"url es nula si y solo si estado_url es pendiente")


def test_falla_si_una_fuente_no_tiene_su_pregunta(copia):
    _cambiar(copia, "comunes/preguntas.json", lambda d: d.pop(0))
    _uno(_errores(copia), r"pregunta_id sin fila en preguntas\.json")


def test_falla_si_una_respuesta_ref_mezcla_respuestas(copia):
    def poner(d):
        d[-1]["respuesta_ref"] = d[0]["respuesta_ref"]
    _cambiar_detalle(copia, poner)
    _uno(_errores(copia), r"respuesta_ref con dos preguntas")


def test_falla_con_una_respuesta_ref_que_no_es_opaca(copia):
    _cambiar_detalle(copia, lambda d: d[0].__setitem__("respuesta_ref", "abc123"))
    _uno(_errores(copia), r"\[0\]\.respuesta_ref: valor 'abc123' no calza")


def test_falla_con_fuente_oficial_a_nivel_categoria(copia):
    def poner(d):
        f = next(f for f in d if f["nivel"] == "categoria")
        f.update(categoria="corp_propia", oficial_marca="alfa-ficticia",
                 oficial_tipo="sitio", oficial_clave="alfa-ficticia.example")
    _cambiar_detalle(copia, poner)
    _uno(_errores(copia), r"una fila de nivel categoria no tiene fuente oficial")


def test_falla_con_nivel_y_sujeto_incoherentes(copia):
    _cambiar_detalle(copia, lambda d: d[0].__setitem__("category_id", "rubro-ficticio"))
    _uno(_errores(copia), r"una fila de nivel marca lleva brand_id y category_id nulo")


def test_respuesta_ref_es_opaca_y_estable():
    sal = b"una-sal-de-prueba-larga"
    r = E.respuesta_ref(sal, "id-interno")
    assert re.fullmatch(r"r[0-9a-f]{16}", r)
    assert r == E.respuesta_ref(sal, "id-interno")
    assert r != E.respuesta_ref(b"otra-sal-de-prueba-larga", "id-interno")
    assert "id-interno" not in r
    with pytest.raises(ValueError):
        E.respuesta_ref(b"corta", "id-interno")


def test_pregunta_id_sale_de_su_fila(copia):
    _cambiar(copia, "comunes/preguntas.json", lambda d: d[0].__setitem__("pregunta_id", "p1"))
    _uno(_errores(copia), r"'p1' no es id_de_pregunta de su fila")


# ------------------------------------------------------------------ manifiesto

def test_falla_si_falta_el_sha256_de_un_archivo(copia):
    man = _leer(copia, "manifiesto.json")
    del man["archivos"]["csv/citas.csv"]
    _escribir(copia, "manifiesto.json", man)
    _uno(_errores(copia), r"^csv/citas\.csv: archivo sin sha256 en el manifiesto")


def test_falla_si_el_sha256_no_calza(copia):
    """Un cambio del mismo tamaño: lo atrapa la sha256 y no el tamaño."""
    obj = _leer(copia, "visibilidad.json")
    obj["puntajes"][0]["puntaje"] = 62.6  # mismo largo que 62.5
    _escribir(copia, "visibilidad.json", obj)
    errores = _errores(copia)
    _uno(errores, r"^visibilidad\.json: sha256 no calza")
    assert not [e for e in errores if "tamaño" in e]


def test_falla_si_un_archivo_declarado_no_esta(copia):
    (copia / "csv" / "ficha.csv").unlink()
    _uno(_errores(copia), r"^csv/ficha\.csv: declarado en el manifiesto y no está")


def test_falla_si_el_manifiesto_dice_con_respuestas(copia):
    man = _leer(copia, "manifiesto.json")
    man[E.BANDERA_CON_RESPUESTAS] = True
    _escribir(copia, "manifiesto.json", man)
    _uno(_errores(copia), r"\.con_respuestas: un paquete de datos nunca trae respuestas")


def _guardia(p: Path, **cambios) -> None:
    man = _leer(p, "manifiesto.json")
    man["guardia_cobertura"].update(cambios)
    _escribir(p, "manifiesto.json", man)


def test_con_el_umbral_por_omision_la_guardia_solo_informa(copia):
    """El umbral por omisión es 1: ninguna cobertura bloquea; el manifiesto
    solo cuenta cuántas respuestas pasan el 75 %."""
    assert E.UMBRAL_COBERTURA_POR_OMISION == 1.0
    _guardia(copia, maximo=0.99, p95=0.55, promedio=0.3, respuestas_sobre_75=4)
    g = E.validar_paquete(copia)["guardia_cobertura"]
    assert g["maximo"] == 0.99 and g["respuestas_sobre_75"] == 4


def test_la_cifra_sobre_75_no_supera_las_medidas(copia):
    _guardia(copia, respuestas_sobre_75=59)
    _uno(_errores(copia), r"respuestas_sobre_75: no puede superar las respuestas medidas")


def test_la_guardia_bloquea_si_se_fija_un_umbral_menor(copia):
    _guardia(copia, umbral_bloqueo=0.75, maximo=0.8)
    _uno(_errores(copia), r"guardia_cobertura\.maximo: 0\.8 supera el umbral de bloqueo 0\.75")


def test_el_umbral_es_configurable_y_nunca_se_afloja(copia):
    _guardia(copia, maximo=0.6, p95=0.5, promedio=0.3, respuestas_sobre_75=0)
    _uno(_errores(copia, umbral_cobertura=0.5), r"0\.6 supera el umbral de bloqueo 0\.5")
    # Uno más laxo que el del manifiesto no lo reemplaza.
    _guardia(copia, umbral_bloqueo=0.5)
    _uno(_errores(copia, umbral_cobertura=0.9), r"0\.6 supera el umbral de bloqueo 0\.5")


# -------------------------------------------- valores publicados y prominencia

@pytest.mark.parametrize("valor", [-1186.4286, 1425.7143, 140.0])
def test_la_prominencia_no_tiene_rango(valor):
    """Es puntaje / presencia × 100: negativa con puntaje negativo y sobre 100
    con presencia baja (rangos del pin de producción)."""
    d = _leer(MUESTRA, "confiabilidad.json")
    d["puntajes"][0]["prominencia"] = valor
    next(iter(d["superficies"].values()))[0]["prominencia"] = valor
    assert E.validar_documento("confiabilidad.json", d) == []


def test_la_muestra_trae_prominencias_fuera_de_0_a_100():
    pr = [f["prominencia"] for d in E.DIMENSIONES
          for f in _leer(MUESTRA, f"{d}.json")["puntajes"] if f["prominencia"] is not None]
    assert min(pr) < 0 and max(pr) > 100


def test_falla_si_el_puesto_no_es_el_publicado(copia):
    def poner(d):
        f = next(x for x in d["puntajes"] if x["brand_id"] == "beta-ficticia"
                 and x["category_id"] == muestra.RUBRO)
        f["posicion_categoria"] = 1
    _cambiar(copia, "visibilidad.json", poner)
    _uno(_errores(copia), r"visibilidad\.json:\.puntajes\[\d\]: puesto 1 .* el publicado es 2")


def test_falla_si_el_percentil_no_es_hazen(copia):
    def poner(d):
        f = next(x for x in d["puntajes"] if x["brand_id"] == "alfa-ficticia"
                 and x["category_id"] == muestra.RUBRO)
        f["percentil_en_categoria"] = 100.0
    _cambiar(copia, "visibilidad.json", poner)
    _uno(_errores(copia), r"percentil 100\.0; el publicado es 75\.0")


def test_una_marca_sin_menciones_no_tiene_puesto(copia):
    def poner(d):
        f = next(x for x in d["puntajes"] if x["brand_id"] == "beta-ficticia"
                 and x["category_id"] == muestra.RUBRO)
        f["posicion_categoria"] = 2
    _cambiar(copia, "recomendacion.json", poner)
    _uno(_errores(copia), r"una marca sin menciones no tiene puesto")


def test_los_puestos_son_los_del_panel():
    """`puestos_publicados` (biblioteca estándar) es la regla del panel."""
    import random

    from segunlaia.api.panel import sin_menciones as SM

    assert E.DECIMALES_DEL_PUESTO == SM.DECIMALES_DEL_PUESTO
    rnd = random.Random(7)
    for _ in range(200):
        pts = {f"m{i}": rnd.choice([0.0, 12.5, 12.50001, 40.0, rnd.uniform(-100, 100)])
               for i in range(rnd.randint(1, 9))}
        pos, emp, pct = SM.puestos_por_puntaje(pts, SM.DECIMALES_DEL_PUESTO)
        assert E.puestos_publicados(pts) == {b: (pos[b], emp[b], pct[b]) for b in pts}


def test_el_almacen_del_panel_sirve_los_puestos_del_archivo():
    """El panel recalcula puesto, empate y percentil desde los puntajes y
    `sin_menciones`: con la muestra, lo que sirve es lo que dice el archivo."""
    from segunlaia.api.panel.paquete.carga import _con_cero_sin_menciones
    from segunlaia.api.panel.store import PanelStoreEstatico

    man = _leer(MUESTRA, "manifiesto.json")
    visibles = tuple(r["category_id"] for r in man["rubros"])
    for d in E.DIMENSIONES:
        datos = _leer(MUESTRA, f"{d}.json")
        st = PanelStoreEstatico(_con_cero_sin_menciones(datos), categorias_listadas=visibles)
        archivo = {(f["category_id"], f["brand_id"]): f for f in datos["puntajes"]}
        for c in visibles:
            for f in st.ranking(c):
                a = archivo[(c, f["brand_id"])]
                assert (f["posicion_categoria"], f["empatada_con"], f["percentil_en_categoria"]) == (
                    a["posicion_categoria"], a["empatada_con"], a["percentil_en_categoria"]), (d, f)


@pytest.mark.parametrize("campo", ["puntaje_medio", "puntaje_max", "marcas_en_cero"])
def test_falla_si_un_rubro_no_trae_su_resumen(copia, campo):
    def poner(m):
        m["rubros"][0][campo] = None
    _cambiar(copia, "manifiesto.json", poner)
    _uno(_errores(copia), rf"rubros\[0\]\.{campo}")


def test_el_manifiesto_declara_la_moderacion(copia):
    def poner(m):
        del m["moderacion"]
    _cambiar(copia, "manifiesto.json", poner)
    _uno(_errores(copia), r"moderacion")


# ------------------------------------------------------- grupos y ocultas

def test_los_oficiales_de_un_miembro_del_grupo_fuera_del_paquete_valen():
    assert "omega-ficticia" in {o["brand_id"] for o in _leer(MUESTRA, "comunes/oficiales.json")}
    E.validar_paquete(MUESTRA)


def test_falla_con_oficiales_de_una_marca_ajena(copia):
    _cambiar(copia, "comunes/oficiales.json",
             lambda d: d.append({"brand_id": "ajena", "tipo": "sitio", "clave": "ajena.example"}))
    _uno(_errores(copia), r"marca 'ajena' fuera del paquete y de sus grupos")


def test_falla_si_un_miembro_no_tiene_oficiales_ni_se_declara(copia):
    _cambiar(copia, "comunes/grupos.json", lambda g: g["sin_oficiales"].clear())
    _uno(_errores(copia), r"'delta-ficticia' no tiene oficiales ni figura en sin_oficiales")


def test_falla_si_sin_oficiales_miente(copia):
    _cambiar(copia, "comunes/grupos.json", lambda g: g["sin_oficiales"].append("omega-ficticia"))
    _uno(_errores(copia), r"'omega-ficticia' sí tiene oficiales")


def test_falla_si_un_miembro_no_tiene_nombre(copia):
    _cambiar(copia, "comunes/grupos.json", lambda g: g["nombres"].pop("omega-ficticia"))
    _uno(_errores(copia), r"falta el nombre de 'omega-ficticia'")


def test_falla_si_el_grupo_es_de_una_marca_fuera_del_paquete(copia):
    _cambiar(copia, "comunes/grupos.json",
             lambda g: g["del_grupo"].update({"omega-ficticia": ["alfa-ficticia"]}))
    _uno(_errores(copia), r"del_grupo\.omega-ficticia: marca sin fila en visibilidad\.json")


def test_falla_si_se_redirige_una_marca_del_paquete(copia):
    _cambiar(copia, "comunes/redirecciones.json", lambda r: r.update({"alfa-ficticia": muestra.RUBRO}))
    _uno(_errores(copia), r"redirecciones\.json:\.alfa-ficticia: la marca está en el paquete")


def test_falla_si_se_redirige_a_un_rubro_fuera_del_manifiesto(copia):
    _cambiar(copia, "comunes/redirecciones.json",
             lambda r: r.update({"gamma-ficticia": "rubro-ajeno"}))
    _uno(_errores(copia), r"'rubro-ajeno' no es un rubro del manifiesto")


def test_de_una_marca_oculta_solo_va_el_rubro(copia):
    _cambiar(copia, "comunes/oficiales.json",
             lambda d: d.append({"brand_id": "gamma-ficticia", "tipo": "sitio", "clave": "g.example"}))
    _uno(_errores(copia), r"de una marca oculta solo va el rubro")


def test_una_marca_oculta_puede_ser_miembro_de_un_grupo(copia):
    """El sitio muestra su nombre y sus oficiales en las fuentes del grupo
    (en producción: ekono, oculta, es del grupo de lider)."""
    def poner(g):
        g["del_grupo"]["alfa-ficticia"].append("gamma-ficticia")
        g["nombres"]["gamma-ficticia"] = "Gamma Ficticia"
        g["sin_oficiales"].append("gamma-ficticia")
    _cambiar(copia, "comunes/grupos.json", poner)
    E.validar_paquete(copia)


def test_escribir_paquete_canoniza_antes_del_espejo(tmp_path):
    """Con dicts en otro orden (como los arma la consolidación), el espejo CSV
    que escribe `escribir_paquete` sigue siendo el que deriva el validador."""
    import copy as _copy

    from tests.paquete_de_datos.muestra import construir

    def al_reves(o):
        if isinstance(o, dict):
            return {k: al_reves(o[k]) for k in reversed(list(o))}
        if isinstance(o, list):
            return [al_reves(x) for x in o]
        return o

    import tests.paquete_de_datos.muestra as M
    original = E.escribir_paquete
    def desordenado(carpeta, **k):
        k = _copy.deepcopy(k)
        k["cualitativas"] = {b: al_reves(c) for b, c in k["cualitativas"].items()}
        k["dimensiones"] = {d: al_reves(o) for d, o in k["dimensiones"].items()}
        return original(carpeta, **k)
    try:
        M.E.escribir_paquete = desordenado
        construir(tmp_path / "p")
    finally:
        M.E.escribir_paquete = original
    assert (tmp_path / "p" / "csv/ficha.csv").read_bytes() == (MUESTRA / "csv/ficha.csv").read_bytes()


# ------------------------------------------------------- contra el código real

def test_la_lista_blanca_cubre_una_salida_real_mas_rica():
    """La ficha de prueba del panel (tres registros, ficha completa, canales
    con teléfonos y correos), depurada, valida: a la lista blanca no le falta
    ninguna clave que la salida pública produce."""
    from segunlaia.api.panel import cualitativa as cuali
    from tests.api.panel import datos_ficha as D

    r, i, _ = D._extraccion()
    for es_de_la_organizacion in (False, True):
        salida = cuali.ficha_para_pantalla(
            r, i, ["Grupo"], es_de_la_organizacion, None, {"sujeto": "consumidor", "solidez": True},
            {"base": ["¿Conviene?"]})
        doc = E.depurar_cualitativa(salida)
        assert E.validar_documento(f"cualitativa/{doc['brand_id']}.json", doc) == []


def test_los_valores_permitidos_son_los_del_codigo():
    from segunlaia.api.maqueta import universe
    from segunlaia.api.panel import origenes
    from segunlaia.api.panel import store
    from segunlaia.cualitativa import consolidar, taxonomia as T
    from segunlaia import fuentes_oficiales as fo

    assert set(E.PLATAFORMAS) == {s.platform for s in universe.SURFACES}
    # El tipo de gremios es solo del panel interno: el paquete usa la
    # clasificación del panel publicado, que no lo tiene.
    assert E.CATEGORIAS_DE_FUENTE == tuple(
        p[0] for p in origenes.PRESENTACION if p[0] != "gremio")
    assert E.CAMPOS_FICHA == tuple(T.CAMPOS_FICHA_HECHOS)
    assert E.POSTURAS == tuple(T.POSTURAS)
    assert E.COLUMNAS_CONVIENE == tuple(T.CAMPOS_CONVIENE_LISTA)
    assert E.REGISTROS == tuple(consolidar.REGISTROS)
    assert set(consolidar.REGISTROS_DE_DESCRIPCION) <= set(E.REGISTROS)
    assert E.LENTES == tuple(consolidar.LENTES)
    assert E.TIPOS_OFICIALES == (fo.TIPO_SITIO, fo.TIPO_RED)
    assert E.DIMENSIONES["recomendacion"] == store.DIMENSION_RECOMENDACION


# ------------------------------------------------------------------ documento

def test_el_documento_dice_lo_mismo_que_el_validador():
    doc = DOC.read_text(encoding="utf-8")
    assert f"Esquema versión **{E.ESQUEMA_VERSION}**" in doc
    assert f"`{E.BANDERA_CON_RESPUESTAS}`" in doc
    assert f"Por omisión `{E.UMBRAL_COBERTURA_POR_OMISION}`" in doc
    for ruta, cols in E.COLUMNAS_CSV.items():
        assert f"- `{ruta.removeprefix('csv/')}` — columnas: {','.join(cols)}\n" in doc, ruta
    seccion = doc.split("## Claves que nunca van", 1)[1].split("\n## ", 1)[0]
    assert set(re.findall(r"`([a-z_]+)`", seccion.split("Así quedan", 1)[0])) == set(E.CLAVES_PROHIBIDAS)
    for p in E.PLATAFORMAS + E.CATEGORIAS_DE_FUENTE + E.CAMPOS_FICHA:
        assert f"`{p}`" in doc, p


def test_una_marca_del_paquete_sin_grupo_tambien_tiene_nombre(copia):
    """El sitio nombra a la propia marca en sus fuentes (`propias`,
    `registrados_sin_citas`), tenga grupo o no."""
    def sin_grupo_de_alfa(g):
        del g["del_grupo"]["alfa-ficticia"]
        g["del_grupo"]["beta-ficticia"].remove("alfa-ficticia")
    _cambiar(copia, "comunes/grupos.json", sin_grupo_de_alfa)
    E.validar_paquete(copia)
    _cambiar(copia, "comunes/grupos.json", lambda g: g["nombres"].pop("alfa-ficticia"))
    _uno(_errores(copia), r"falta el nombre de 'alfa-ficticia'")


def test_el_manifiesto_declara_el_universo(copia):
    assert _leer(copia, "manifiesto.json")["universo"] == {"marcas": 4, "rubros": 3}
    def quitar(m):
        del m["universo"]
    _cambiar(copia, "manifiesto.json", quitar)
    _uno(_errores(copia), r"universo")


# ------------------------------------------- puntaje vacío = sin menciones

def test_sin_menciones_con_puntaje_cero_no_valida(copia):
    """El 0 de la escala es balance o tono neutro: una marca sin menciones
    lleva el puntaje vacío, no 0."""
    def poner(d):
        next(f for f in d["puntajes"] if f["brand_id"] == "beta-ficticia")["puntaje"] = 0.0
    _cambiar(copia, "recomendacion.json", poner)
    _uno(_errores(copia), r"recomendacion\.json:\.puntajes\[\d\]: el puntaje va vacío si y solo si")


def test_una_marca_con_menciones_no_lleva_el_puntaje_vacio(copia):
    def poner(d):
        next(f for f in d["puntajes"] if f["brand_id"] == "alfa-ficticia")["puntaje"] = None
    _cambiar(copia, "recomendacion.json", poner)
    _uno(_errores(copia), r"recomendacion\.json:\.puntajes\[\d\]: el puntaje va vacío si y solo si")


def test_sin_menciones_tampoco_tiene_puntaje_por_plataforma(copia):
    def poner(d):
        d["superficies"]["beta-ficticia|rubro-ficticio"][0]["puntaje"] = 0.0
    _cambiar(copia, "recomendacion.json", poner)
    _uno(_errores(copia), r"superficies\.beta-ficticia\|rubro-ficticio\[0\]: una marca sin menciones")


def test_el_csv_de_puntajes_deja_vacia_la_celda_sin_menciones():
    import csv
    with (MUESTRA / "csv/puntajes.csv").open(encoding="utf-8") as fh:
        filas = list(csv.DictReader(fh))
    beta = next(f for f in filas if f["dimension"] == "recomendacion_espontanea"
                and f["brand_id"] == "beta-ficticia")
    assert beta["puntaje"] == "" and beta["posicion_categoria"] == ""
