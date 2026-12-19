"""La vista `fuentes` se GENERA desde `REDIRECTORES`, no lo repite.

Lo que estos tests defienden no es el texto del DDL de hoy, sino la
propiedad que lo hace confiable: que agregar una superficie con envoltorio
al registro alcance para que la vista la cubra. Si alguien reemplaza la
generación por el prefijo escrito a mano, el DDL de hoy sigue siendo
correcto y estos tests se ponen rojos igual — que es exactamente lo que
tienen que hacer.
"""
from __future__ import annotations

import pytest

from segunlaia import vista_fuentes
from segunlaia.redirectores import REDIRECTORES, Redirector


def test_el_ddl_incluye_todos_los_prefijos_declarados():
    sql = vista_fuentes.ddl("proj", "ds")
    for r in REDIRECTORES:
        assert r.prefijo in sql, f"el envoltorio {r.superficie} no entra en la vista"


def test_agregar_un_envoltorio_al_registro_cambia_el_ddl(monkeypatch):
    """La prueba de que está generado y no escrito a mano.

    Un DDL con el prefijo hardcodeado pasa el test de arriba y falla este.
    """
    antes = vista_fuentes.ddl("proj", "ds")
    nuevo = Redirector(
        prefijo="https://ejemplo.invalido/r/",
        superficie="inventada/api",
        dominio_en=None,
        por_que="solo para este test",
    )
    monkeypatch.setattr(vista_fuentes, "REDIRECTORES", REDIRECTORES + (nuevo,))
    despues = vista_fuentes.ddl("proj", "ds")

    assert nuevo.prefijo in despues
    assert despues != antes


def test_sin_envoltorios_declarados_ninguna_fuente_requiere_resolucion(monkeypatch):
    """Lista vacía → la condición es FALSE, no una expresión rota.

    Sin envoltorios declarados, lo correcto es que TODA fuente caiga en
    'no_requeria': su URL ya es la final. Una condición vacía que rompa el
    SQL dejaría la vista sin poder crearse.
    """
    monkeypatch.setattr(vista_fuentes, "REDIRECTORES", ())
    # Modificado 2026-11-17: sin proxies también, para que STARTS_WITH
    # solo pueda venir de un envoltorio.
    monkeypatch.setattr(vista_fuentes, "PROXIES", ())
    sql = vista_fuentes.ddl("proj", "ds")
    assert "FALSE" in sql
    assert "STARTS_WITH" not in sql


def test_los_tres_estados_son_representables():
    """'no_requeria' y 'pendiente' tienen que ser distinguibles.

    Hoy 'pendiente' no ocurre —todo resolvió— y por eso mismo se fija: una
    vista que no lo pueda expresar miente la primera vez que aparezca.
    """
    sql = vista_fuentes.ddl("proj", "ds")
    for estado in ("'no_requeria'", "'resuelta'", "'pendiente'"):
        assert estado in sql


def test_no_expone_el_domain_crudo_de_sources():
    """`sources[].domain` quedó con el host del redirector en las filas de
    Alpha. Reexponerlo por la vista sería volver a plantar el defecto que la
    vista existe para tapar, con el agravante de que viene poblado y pasa
    cualquier chequeo de presencia.

    Modificado 2026-11-17: `s.domain` se lee en UN solo lugar, el respaldo
    de `dominio_real` para los envoltorios cuyo dominio sale del ícono
    (ver `test_el_respaldo_de_s_domain_solo_aplica_a_envoltorios_con_icono`)."""
    sql = vista_fuentes.ddl("proj", "ds")
    # ícono (goto), proxy (translate.google.com) y su destino (*.translate.goog),
    # y (2026-11-27) un goto resuelto a uno de esos proxies, que también es de ícono
    assert sql.count("s.domain") == 4
    assert "AS domain" not in sql


def test_el_dominio_sale_de_la_url_final_y_nunca_del_redirector():
    sql = vista_fuentes.ddl("proj", "ds")
    inicio = sql.index("AS url_final")
    fin = sql.index("AS dominio_real")
    bloque_dominio = sql[inicio:fin]
    # El dominio se deriva del mismo CASE que produce url_final: si no hay
    # url_final no hay dominio, en vez de caer al host del envoltorio.
    assert "NET.HOST" in bloque_dominio
    assert "u.url_final" in bloque_dominio


@pytest.mark.parametrize("columna", [c[0] for c in vista_fuentes.COLUMNAS])
def test_toda_columna_declarada_aparece_en_el_select(columna):
    sql = vista_fuentes.ddl("proj", "ds")
    assert columna in sql


def test_toda_columna_lleva_descripcion_no_vacia():
    """El motivo de la vista es que un campo poblado engañaba. Quien la
    consulte sin abrir el contrato debe enterarse en el `DESCRIBE`."""
    for nombre, desc in vista_fuentes.COLUMNAS:
        assert desc.strip(), f"{nombre} sin descripción"
        assert '"' not in desc, f"{nombre}: la comilla rompe el OPTIONS()"


def _bloque_dominio_real(sql: str) -> str:
    return sql[sql.index("AS url_final"):sql.index("AS dominio_real")]


def test_sin_url_final_un_goto_toma_el_dominio_guardado():
    """Un `goto` sin resolver no tiene `url_final`, pero su dominio ya se
    sabe: salió del ícono al capturar (`sources[].domain`). La vista lo
    publica en vez de dejar `dominio_real` en NULL."""
    bloque = _bloque_dominio_real(vista_fuentes.ddl("proj", "ds"))
    assert bloque.lstrip().startswith("COALESCE(") or "COALESCE(" in bloque
    assert "NULLIF(s.domain, '')" in bloque
    assert 'STARTS_WITH(s.url, "https://www.google.com/goto?")' in bloque


def _respaldos_de_s_domain(sql: str) -> list[str]:
    """La condición de cada `CASE WHEN <cond> THEN NULLIF(s.domain, '') END`."""
    import re
    return re.findall(r"CASE WHEN (.*?) THEN NULLIF\(s\.domain, ''\) END", sql)


def test_el_respaldo_de_s_domain_solo_aplica_a_envoltorios_con_icono():
    """Gemini (`dominio_en='title'`) tiene `sources[].domain` con el host
    del redirector en Alpha: su respaldo no puede ser `s.domain`. Solo los
    envoltorios de ícono (y los proxies, que no son envoltorios) lo usan."""
    respaldos = _respaldos_de_s_domain(_bloque_dominio_real(vista_fuentes.ddl("proj", "ds")))
    for r in REDIRECTORES:
        usa = any(f'STARTS_WITH(s.url, "{r.prefijo}")' in c for c in respaldos)
        assert usa == (r.dominio_en == "icono"), r.superficie


def test_sin_envoltorios_de_icono_no_hay_respaldo(monkeypatch):
    monkeypatch.setattr(vista_fuentes, "REDIRECTORES",
                        tuple(r for r in REDIRECTORES if r.dominio_en != "icono"))
    sql = vista_fuentes.ddl("proj", "ds")
    # Modificado 2026-11-17: queda solo el respaldo de los proxies.
    respaldos = _respaldos_de_s_domain(sql)
    assert respaldos and all("translate.google.com" in c or ".translate.goog" in c
                             for c in respaldos)


def test_url_final_gana_al_dominio_del_icono():
    """Hueco encontrado por mutación (V04): un goto resuelto debe mostrar el
    host de su `url_final` (la página exacta, quizá un subdominio), no el
    dominio capturado del ícono. El respaldo va DESPUÉS en el COALESCE."""
    bloque = _bloque_dominio_real(vista_fuentes.ddl("proj", "ds"))
    coalesce = bloque[bloque.index("COALESCE("):]
    # Modificado: el respaldo del goto es el CASE que nombra su prefijo.
    goto = coalesce.index('STARTS_WITH(s.url, "https://www.google.com/goto?")) THEN')
    assert coalesce.index("NET.HOST") < goto


def test_translate_toma_el_dominio_capturado_antes_que_su_host():
    """translate.google.com no es un envoltorio (url_final es el link, que
    sigue abriendo), pero su host no es el sitio citado. Si la captura
    guardó otro dominio (el del ícono, AI Mode), ese gana; si guardó el
    host del proxy (Claude, sin ícono), ese es el mismo host de url_final."""
    bloque = _bloque_dominio_real(vista_fuentes.ddl("proj", "ds"))
    coalesce = bloque[bloque.index("COALESCE("):]
    proxy = coalesce.index('STARTS_WITH(s.url, "https://translate.google.com/translate?")')
    assert proxy < coalesce.index("NET.HOST"), "el dominio capturado va antes que el host"
    assert ('STARTS_WITH(s.url, "https://translate.google.com/translate?") '
            "THEN NULLIF(s.domain, '') END") in coalesce


def test_translate_goog_toma_el_dominio_capturado_antes_que_su_host():
    """`<sitio>.translate.goog` no es un envoltorio, pero su host esconde el
    sitio: la captura guarda el decodificado en `domain` y ese gana al host
    de `url_final`."""
    bloque = _bloque_dominio_real(vista_fuentes.ddl("proj", "ds"))
    coalesce = bloque[bloque.index("COALESCE("):]
    goog = ('CASE WHEN ENDS_WITH(LOWER(NET.HOST(s.url)), ".translate.goog") '
            "THEN NULLIF(s.domain, '') END")
    assert goog in coalesce
    assert coalesce.index(goog) < coalesce.index("REGEXP_REPLACE("), "va antes que el host"


def test_translate_sigue_siendo_no_requeria():
    sql = vista_fuentes.ddl("proj", "ds")
    estado = sql[sql.index("AS dominio_real"):sql.index("AS estado_resolucion")]
    assert "translate.google.com" not in estado


def test_un_goto_resuelto_a_un_proxy_toma_el_dominio_capturado():
    """Caso real (lote de prueba del 2026-11-27): un `goto` de AI Mode
    resolvió a `translate.google.com/translate?u=https://news.mongabay.com/…`.
    El proxy se reconocía solo en `s.url` (el goto), así que el host de
    `url_final` ganaba y `dominio_real` pasaba de `news.mongabay.com` (ícono)
    a `translate.google.com`: resolver empeoraba el dato. El proxy y su
    destino `*.translate.goog` se reconocen también en `u.url_final`, y ahí
    gana el dominio capturado, antes que el host."""
    bloque = _bloque_dominio_real(vista_fuentes.ddl("proj", "ds"))
    coalesce = bloque[bloque.index("COALESCE("):]
    host = coalesce.index("REGEXP_REPLACE(")
    for proxy in ('STARTS_WITH(u.url_final, "https://translate.google.com/translate?")',
                  'ENDS_WITH(LOWER(NET.HOST(u.url_final)), ".translate.goog")'):
        assert proxy in coalesce, proxy
        assert coalesce.index(proxy) < host, "va antes que el host de url_final"
    # y solo para los envoltorios de ícono: en Gemini `s.domain` no es confiable
    cond = next(c for c in _respaldos_de_s_domain(coalesce) if "u.url_final" in c)
    assert 'STARTS_WITH(s.url, "https://www.google.com/goto?")' in cond
    assert "vertexaisearch" not in cond
