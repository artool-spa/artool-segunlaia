"""`segunlaia.lugares_ai_mode` (contracts.md § C30).

Los links son reales: salen de `answer_text` de la corrida
`alpha-v1-20260919`, plataforma `google_ai_mode`.
"""
from __future__ import annotations

import pytest

from segunlaia import lugares_ai_mode as L

# Línea de tarjeta de la respuesta 2fda6cd8…: el link «Cómo llegar» trae el
# lugar de destino como `!1s<data_id>`.
COMO_LLEGAR = (
    "https://www.google.com/maps/dir//Av.+Pedro+Aguirre+Cerda+9400,+Antofagasta"
    "/data=!4m6!4m5!1m1!4e2!1m2!1m1!1s0x96ae2afed2a1af8b:0x207faa408d1aa325"
    "?entry=s")
DATA_ID = "0x96ae2afed2a1af8b:0x207faa408d1aa325"

# El mismo link tal como viene en el crudo (`raw_item.text_blocks[]
# .snippet_links`): con los parámetros de seguimiento al final.
COMO_LLEGAR_CRUDO = COMO_LLEGAR + "&sa=X&ved=2ahUKEwiC3fjK3_-WAxUoSjABHSP2D8UQwLkQegYIAAgTEA4"

# Referencia de la respuesta 28623fc8…: es de Maps y es un `maps/dir`, pero
# el destino es un `place_id` (`!19s…`) y no trae data_id.
MAPS_SIN_DATA_ID = (
    "https://www.google.com/maps/dir//PC322-Parada+1+%2F+Mall+Parque+Arauco"
    "/data=!4m10!4m9!1m1!4e2!1m5!1m1!19sChIJI6CeoijPYpYRoo2Fp1e5Evw!2m2"
    "!1d-70.57857!2d-33.40127!3e0")

# El link «Sitio web» de una tarjeta: un redirector de Google, no Maps.
SITIO_WEB = ("https://www.google.com/goto?url=CAESTQHrOzAVV7FUj8LNfa2hjAZmgeOyf"
             "ThQUamZC128ZWiYn0Be8f4ZX-hhyIaf51mvDE_b3sMYcQPBocOKnOZHadoYgaMuEyPRRgdkmUc4")


# ---------------------------------------------------------------- data_id_de_enlace

def test_link_como_llegar_entrega_su_data_id():
    assert L.data_id_de_enlace(COMO_LLEGAR) == DATA_ID


def test_link_del_crudo_con_seguimiento_entrega_el_mismo_data_id():
    assert L.data_id_de_enlace(COMO_LLEGAR_CRUDO) == DATA_ID


def test_link_de_maps_sin_data_id_no_entrega_nada():
    assert L.data_id_de_enlace(MAPS_SIN_DATA_ID) is None


def test_link_que_no_es_de_maps_no_entrega_nada():
    assert L.data_id_de_enlace(SITIO_WEB) is None


def test_data_id_fuera_de_un_link_de_maps_no_cuenta():
    """El data_id solo se cree dentro de un link de Google Maps: el mismo
    `!1s0x…:0x…` en otro sitio no identifica a un lugar de Maps."""
    otro = "https://ejemplo.cl/maps/dir//x/data=!1m1!1s" + DATA_ID
    assert L.data_id_de_enlace(otro) is None
    no_maps = "https://www.google.com/search/data=!1m1!1s" + DATA_ID
    assert L.data_id_de_enlace(no_maps) is None


def test_un_dominio_que_imita_a_google_no_es_maps():
    falso = COMO_LLEGAR.replace("www.google.com", "www.google.com.ejemplo.cl")
    assert L.data_id_de_enlace(falso) is None


def test_el_lugar_se_lee_de_la_ruta_y_no_de_la_consulta():
    """El lugar del link es el de la ruta; un `!1s…` en los parámetros no
    describe el destino."""
    otro = "0x9662c51c9c11dcaf:0xefdd258148ec6d32"
    assert L.data_id_de_enlace(COMO_LLEGAR + "&x=!1s" + otro) == DATA_ID


def test_el_data_id_sale_en_minusculas():
    """Las claves del archivo están en minúsculas: un link con hex en
    mayúsculas tiene que dar la misma clave."""
    mayus = COMO_LLEGAR.replace("0x96ae2afed2a1af8b", "0x96AE2AFED2A1AF8B")
    assert L.data_id_de_enlace(mayus) == DATA_ID


def test_data_id_codificado_en_el_link_se_lee_igual():
    codificado = COMO_LLEGAR.replace("!1s0x96ae2afed2a1af8b:", "%211s0x96ae2afed2a1af8b%3A")
    assert L.data_id_de_enlace(codificado) == DATA_ID


def test_con_dos_lugares_el_data_id_es_el_del_destino():
    """«Cómo llegar» desde un lugar a otro: el destino va último."""
    origen = "0x9662c51c9c11dcaf:0xefdd258148ec6d32"
    dos = ("https://www.google.com/maps/dir/A/B/data=!4m8!4m7!1m2!1m1!1s"
           + origen + "!1m2!1m1!1s" + DATA_ID)
    assert L.data_id_de_enlace(dos) == DATA_ID


@pytest.mark.parametrize("valor", [None, "", "no es un link", "Cómo llegar"])
def test_entradas_vacias_o_sin_url_no_entregan_nada(valor):
    assert L.data_id_de_enlace(valor) is None


# ---------------------------------------------------------------- nombre_de_lugar

YAML = f"""\
"{DATA_ID}":
  nombre: Clínica Antofagasta
  place_id: ChIJxxxxxxxxxxxxxxxx
  direccion: Av. Pedro Aguirre Cerda 9400, Antofagasta
  website: https://www.clinicaantofagasta.cl/
  pais: Chile
  consultado: '2026-11-17'
"0x1:0x2":
  nombre: null
  motivo: Google Maps no devolvió el lugar
  consultado: '2026-11-17'
"""


@pytest.fixture
def archivo(tmp_path, monkeypatch):
    ruta = tmp_path / "lugares.yaml"
    ruta.write_text(YAML, encoding="utf-8")
    monkeypatch.setattr(L, "ARCHIVO", ruta)
    L.cargar.cache_clear()
    yield ruta
    L.cargar.cache_clear()


def test_nombre_de_un_lugar_registrado(archivo):
    assert L.nombre_de_lugar(DATA_ID) == "Clínica Antofagasta"


def test_lugar_no_encontrado_en_maps_no_tiene_nombre(archivo):
    assert L.nombre_de_lugar("0x1:0x2") is None


def test_lugar_que_no_esta_en_el_archivo_no_tiene_nombre(archivo):
    assert L.nombre_de_lugar("0x3:0x4") is None


def test_el_data_id_se_compara_sin_mayusculas(archivo):
    assert L.nombre_de_lugar(DATA_ID.upper().replace("0X", "0x")) == "Clínica Antofagasta"


def test_el_archivo_se_lee_una_sola_vez(archivo):
    assert L.nombre_de_lugar(DATA_ID) == "Clínica Antofagasta"
    archivo.write_text(YAML.replace("Clínica Antofagasta", "Otro nombre"), encoding="utf-8")
    assert L.nombre_de_lugar(DATA_ID) == "Clínica Antofagasta", \
        "nombre_de_lugar debe leer el YAML una vez por proceso (caché)"


def test_encadenado_desde_el_link(archivo):
    assert L.nombre_de_lugar(L.data_id_de_enlace(COMO_LLEGAR)) == "Clínica Antofagasta"


def test_none_no_tiene_nombre(archivo):
    assert L.nombre_de_lugar(None) is None


def test_pais_de_un_lugar_registrado(archivo):
    assert L.pais_de_lugar(DATA_ID) == "Chile"


def test_pais_se_compara_sin_mayusculas(archivo):
    assert L.pais_de_lugar(DATA_ID.upper().replace("0X", "0x")) == "Chile"


def test_sin_pais_registrado_no_hay_pais(archivo):
    """El lugar no encontrado no trae `pais`; el que no está, tampoco."""
    assert L.pais_de_lugar("0x1:0x2") is None
    assert L.pais_de_lugar("0x3:0x4") is None
    assert L.pais_de_lugar(None) is None


# ---------------------------------------------------------------- el archivo versionado

def test_el_archivo_del_repo_cumple_la_forma():
    """Cada entrada de `data/lugares_ai_mode.alpha.yaml`: con nombre, trae
    `place_id`, `direccion` y `consultado`; sin nombre, trae `motivo`. Las
    claves son data_id de Maps."""
    L.cargar.cache_clear()
    datos = L.cargar(L.ARCHIVO)
    assert datos, "el archivo versionado no puede estar vacío"
    permitidas = {"nombre", "place_id", "direccion", "website", "pais", "consultado", "motivo"}
    for clave, v in datos.items():
        assert L._DATA_ID.fullmatch(clave), f"clave que no es data_id: {clave!r}"
        assert set(v) <= permitidas, f"{clave}: campos fuera del contrato {set(v) - permitidas}"
        assert v.get("consultado"), f"{clave}: falta consultado"
        if v.get("nombre"):
            assert v.get("place_id") and v.get("direccion") is not None, clave
            assert v.get("pais"), f"{clave}: lugar con nombre y sin pais"
            assert "motivo" not in v, clave
        else:
            assert v.get("motivo"), f"{clave}: sin nombre y sin motivo"


def test_en_la_corrida_alpha_solo_cambridge_college_esta_fuera_de_chile():
    """`pais` sale de `place_results.country` de Maps. En la corrida Alpha,
    108 de 109 lugares están en Chile; el link «Cómo llegar» de la respuesta
    ba3ecfd8… ya apuntaba a Cambridge College, en EE. UU."""
    L.cargar.cache_clear()
    datos = L.cargar(L.ARCHIVO)
    fuera = {k: v["pais"] for k, v in datos.items() if v.get("pais") != "Chile"}
    assert fuera == {"0x89e3775af30affc3:0xff85e6afc8a41a4": "Estados Unidos"}
    assert L.pais_de_lugar("0x89e3775af30affc3:0xff85e6afc8a41a4") == "Estados Unidos"
