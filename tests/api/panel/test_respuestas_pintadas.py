"""La página de las respuestas de una marca, MIRADA en un navegador de verdad.

El panel corre con su servidor real y el store de ejemplo de la ficha; los dos
endpoints de las respuestas (`/respuestas/opciones` y `/respuestas`) los
contesta `respuestas_stub.mjs` en la red, con la forma del contrato. Cuando el
servidor los tenga, el stub se retira y esto corre contra él.

Lo que se asevera, todo sobre lo que la pantalla muestra:

1. La sección de entrada cierra la zona pública de la ficha: justo antes del
   separador «Zona privada» si existe, al final si no, y oculta al comparar.
2. Las seis plataformas en el orden del catálogo, con la que no midió la
   pregunta deshabilitada y con su nota; los grupos de preguntas; el perfil
   solo en las preguntas que lo tienen.
3. Las corridas: rótulo «Respuesta i de n», flechas, teclado y deslizamiento;
   con una sola, nada de eso.
4. La dirección refleja la selección y, pegada en un documento limpio, la
   restaura; lo que el catálogo no tiene es un enlace roto genérico, igual que
   un 404.
5. A 390 px no hay scroll horizontal de página.

**«No pude mirar» no es «está bien»:** sin `node` o sin Chrome el salto dice
por qué, y `PANEL_PINTURA=exigir` lo convierte en fallo.
"""
from __future__ import annotations

import json
import os
import shutil
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import parse_qs

import pytest
import uvicorn

from tests.api.navegador import chrome as _chrome
from tests.api.navegador import correr
from tests.api.panel import datos_ficha as F

RAIZ = Path(__file__).resolve().parents[3]
ARNES = Path(__file__).parent / "respuestas_arnes_panel.mjs"
EXIGIR = os.environ.get("PANEL_PINTURA") == "exigir"
CAPTURAS = os.environ.get("PANEL_CAPTURAS")
VS = "bci"

#: El orden en que el stub (y el servidor, C29) entrega las plataformas.
ORDEN = ["chatgpt", "claude", "gemini", "google_ai_mode", "perplexity", "copilot"]
ICONOS = {"chatgpt": "openai", "google_ai_mode": "google", "gemini": "gemini",
          "claude": "anthropic", "perplexity": "perplexity", "copilot": "copilot"}
ROTO = "Ese enlace no lleva a ninguna respuesta del panel."


def _falta(que: str):
    msg = (f"No se pudo MIRAR la página de respuestas: falta {que}. «No pude mirar» "
           "no es «está bien»; PANEL_PINTURA=exigir lo convierte en fallo.")
    if EXIGIR:
        pytest.fail(msg)
    pytest.skip(msg)


@contextmanager
def _servidor(invitado: bool):
    cfg = uvicorn.Config(F.servidor_de_ficha(True, invitado), host="127.0.0.1", port=0, log_level="error")
    server = uvicorn.Server(cfg)
    hilo = threading.Thread(target=server.run, daemon=True)
    hilo.start()
    try:
        limite = time.monotonic() + 30
        while time.monotonic() < limite:
            if server.started and server.servers:
                break
            time.sleep(0.05)
        else:  # pragma: no cover
            raise RuntimeError("uvicorn no arrancó")
        yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}/panel"
    finally:
        server.should_exit = True
        hilo.join(timeout=20)


@pytest.fixture(scope="module")
def visto() -> dict:
    if not shutil.which("node"):
        _falta("`node` en el PATH")
    if not _chrome():
        _falta("un Chrome/Chromium instalado")
    with _servidor(False) as url, _servidor(True) as url_inv:
        args = ["node", str(ARNES), url, url_inv, _chrome(), F.BID, VS]
        if CAPTURAS:
            args += ["--capturas", CAPTURAS]
        proc = correr(args, cwd=RAIZ, capture_output=True, text=True, timeout=300)
    if proc.returncode != 0:
        raise AssertionError(f"el arnés no pudo mirar la página:\n{proc.stderr[-3000:]}")
    return json.loads(proc.stdout)


def _consulta(h: str) -> dict:
    return {k: v[0] for k, v in parse_qs(h.split("?", 1)[1] if "?" in h else "").items()}


def _plat(v: dict, pid: str) -> dict:
    return next(p for p in v["plataformas"] if p["id"] == pid)


def _elegida(v: dict) -> str | None:
    xs = [p["id"] for p in v["plataformas"] if p["elegida"]]
    assert len(xs) <= 1, f"más de una plataforma elegida: {xs}"
    return xs[0] if xs else None


# ── 1 · La entrada en la ficha ───────────────────────────────────────────


def test_la_entrada_va_justo_antes_del_separador_de_la_zona_privada(visto):
    e = visto["entradaArtool"]
    assert e["hay"] and e["visible"], e
    assert e["justoAntesDeLaZona"], (
        f"la entrada cierra la zona PÚBLICA: va justo antes del separador «Zona privada» ({e})")
    assert e["indice"] < e["indiceZona"]


def test_sin_zona_privada_la_entrada_va_al_final_de_la_ficha(visto):
    e = visto["entradaInvitado"]
    assert e["hay"] and e["visible"], e
    assert e["indiceZona"] == -1, "el invitado no debería tener zona privada"
    assert e["ultima"], f"sin zona privada la entrada es lo último de la ficha: {e}"


def test_la_entrada_dice_lo_que_hay_detras_con_el_nombre_de_la_marca(visto):
    e = visto["entradaArtool"]
    assert e["titulo"] == "Lo que respondió la IA"
    assert e["boton"] == "Leer las respuestas completas"
    assert e["bajada"] == "Lee tal cual lo que respondió cada plataforma sobre Banco de Chile y su rubro."


def test_al_comparar_la_entrada_no_se_muestra(visto):
    e = visto["entradaComparando"]
    assert not e["visible"], f"la entrada es de la marca sola; al comparar se oculta: {e}"


def test_el_boton_lleva_a_la_pagina_con_su_direccion(visto):
    v = visto["desdeLaFicha"]
    assert v["hay"], v["texto"][:300]
    assert v["hash"].startswith(f"#/marca/{F.BID}/respuestas"), v["hash"]
    assert v["migas"] == ["Rubros", "Banca", "Banco de Chile", "Respuestas"], v["migas"]


# ── 2 · Los selectores ───────────────────────────────────────────────────


def test_las_seis_plataformas_en_el_orden_del_catalogo_con_su_icono(visto):
    v = visto["desdeLaFicha"]
    assert [p["id"] for p in v["plataformas"]] == ORDEN
    assert [p["nombre"] for p in v["plataformas"]] == [
        "ChatGPT", "Claude", "Gemini", "Google AI Mode", "Perplexity", "Copilot"]
    for p in v["plataformas"]:
        assert p["icono"] == f"/static/iconos.svg#{ICONOS[p['id']]}", p


def test_por_defecto_la_primera_pregunta_y_la_primera_plataforma(visto):
    for clave in ("desdeLaFicha", "porDefecto"):
        v = visto[clave]
        assert v["pregunta"] == "1.1", (clave, v["pregunta"])
        assert _elegida(v) == "chatgpt", clave
        assert _consulta(v["hash"]) == {"plataforma": "chatgpt", "pregunta": "1.1"}, (clave, v["hash"])


def test_en_una_pregunta_de_rubro_ninguna_plataforma_esta_deshabilitada(visto):
    v = visto["desdeLaFicha"]
    assert not any(p["deshabilitada"] for p in v["plataformas"]), v["plataformas"]
    assert not any(p["nota"] for p in v["plataformas"]), v["plataformas"]


def test_en_una_pregunta_de_marca_copilot_va_deshabilitado_con_su_nota(visto):
    v = visto["marca21"]
    c = _plat(v, "copilot")
    assert c["deshabilitada"], c
    assert c["nota"] == "Sin medición en esta pregunta", c
    otras = [p for p in v["plataformas"] if p["id"] != "copilot"]
    assert not any(p["deshabilitada"] or p["nota"] for p in otras), otras


def test_un_clic_en_la_deshabilitada_no_cambia_nada(visto):
    v = visto["copilotEnMarca"]
    assert _elegida(v) != "copilot"
    assert _consulta(v["hash"]).get("plataforma") != "copilot"


def test_las_preguntas_van_en_grupos_con_su_texto_real(visto):
    v = visto["desdeLaFicha"]
    rotulos = [g["rotulo"] for g in v["grupos"]]
    assert rotulos == ["Preguntas sobre el rubro", "Preguntas sobre Banco de Chile", "Zona privada"], rotulos
    assert [o["id"] for o in v["grupos"][0]["opciones"]] == ["1.1", "1.2", "1.3", "1.4"]
    assert [o["id"] for o in v["grupos"][1]["opciones"]] == ["2.1", "2.2", "5.1"]
    assert [o["id"] for o in v["grupos"][2]["opciones"]] == ["3.1"]
    assert v["grupos"][1]["opciones"][0]["texto"] == "¿Qué es Banco de Chile en Chile? Descríbela."


def test_sin_preguntas_privadas_en_el_catalogo_no_hay_grupo_privado(visto):
    v = visto["invitado"]
    assert [g["rotulo"] for g in v["grupos"]] == ["Preguntas sobre el rubro", "Preguntas sobre Banco de Chile"]
    assert "Zona privada" not in v["texto"]


def test_el_perfil_aparece_solo_en_las_preguntas_que_lo_tienen(visto):
    assert visto["desdeLaFicha"]["perfiles"] is None
    p = visto["marca21"]["perfiles"]
    assert [x["nombre"] for x in p] == ["Ciudadano", "Financiero", "Laboral"], p
    assert [x["elegido"] for x in p] == [True, False, False], p
    assert visto["marca22"]["perfiles"] is None, "2.2 no tiene perfiles y quedó el selector"


def test_elegir_un_perfil_pide_y_muestra_ese_perfil(visto):
    v = visto["financiero"]
    assert [x["elegido"] for x in v["perfiles"]] == [False, True, False]
    assert v["tarjetas"][0]["firma"] == "firma:chatgpt|2.1|financiero|1", v["tarjetas"]
    assert "Perfil financiero" in v["tarjetas"][0]["meta"]
    assert _consulta(v["hash"]) == {"plataforma": "chatgpt", "pregunta": "2.1", "perfil": "financiero"}
    assert any("perfil=financiero" in u for u in visto["pedidosFinanciero"]), visto["pedidosFinanciero"]


def test_al_pasar_a_una_pregunta_sin_perfiles_el_perfil_sale_de_la_direccion(visto):
    assert "perfil" not in _consulta(visto["marca22"]["hash"]), visto["marca22"]["hash"]


def test_elegir_una_plataforma_la_marca_y_la_pide(visto):
    v = visto["gemini"]
    assert _elegida(v) == "gemini"
    assert v["tarjetas"][0]["firma"] == "firma:gemini|2.2|-|1"
    assert _consulta(v["hash"])["plataforma"] == "gemini"


def test_una_pregunta_que_la_plataforma_no_midio_pasa_a_la_primera_que_si(visto):
    v = visto["cambioSinGemini"]
    assert v["pregunta"] == "5.1"
    assert _plat(v, "gemini")["deshabilitada"]
    assert _elegida(v) == "chatgpt", "quedó elegida una plataforma deshabilitada"
    assert v["tarjetas"] and v["tarjetas"][0]["firma"] == "firma:chatgpt|5.1|-|1"


# ── 3 · Las corridas ─────────────────────────────────────────────────────


def test_tres_corridas_con_rotulo_flechas_y_en_orden(visto):
    v = visto["desdeLaFicha"]
    assert v["cuenta"] == "Respuesta 1 de 3"
    assert [f["texto"] for f in v["flechas"]] == ["‹", "›"]
    assert [f["deshabilitada"] for f in v["flechas"]] == [True, False]
    assert [t["firma"] for t in v["tarjetas"]] == [f"firma:chatgpt|1.1|-|{i}" for i in (1, 2, 3)]
    assert v["tarjetaVisible"] == 0


def test_las_tres_corridas_llegan_en_una_sola_llamada(visto):
    ps = [u for u in visto["pedidosDeLaPrimera"] if "/opciones" not in u]
    assert len(ps) == 1, ps
    assert sum("/opciones" in u for u in visto["pedidosDeLaPrimera"]) == 1


def test_la_flecha_y_el_teclado_mueven_la_corrida(visto):
    assert visto["siguiente"]["cuenta"] == "Respuesta 2 de 3"
    assert visto["siguiente"]["tarjetaVisible"] == 1
    assert visto["teclaDerecha"]["cuenta"] == "Respuesta 3 de 3"
    assert visto["teclaDerecha"]["tarjetaVisible"] == 2
    # Ya no es el extremo: sigue Claude, así que › queda habilitada.
    assert [f["deshabilitada"] for f in visto["teclaDerecha"]["flechas"]] == [False, False]


def test_pasada_la_ultima_corrida_sigue_la_primera_de_la_plataforma_siguiente(visto):
    v = visto["teclaDerechaOtraVez"]
    assert _elegida(v) == "claude" and v["cuenta"] == "Respuesta 1 de 3"
    assert v["tarjetaVisible"] == 0
    assert v["tarjetas"][0]["firma"] == "firma:claude|1.1|-|1"
    assert _consulta(v["hash"])["plataforma"] == "claude"
    # Volver desde la primera de Claude lleva a la última de ChatGPT.
    w = visto["teclaIzquierda"]
    assert _elegida(w) == "chatgpt" and w["cuenta"] == "Respuesta 3 de 3"
    assert w["tarjetaVisible"] == 2
    assert _consulta(w["hash"])["plataforma"] == "chatgpt"
    assert visto["anterior"]["cuenta"] == "Respuesta 2 de 3"
    assert visto["anterior"]["tarjetaVisible"] == 1


def test_la_corrida_no_viaja_en_la_direccion(visto):
    assert set(_consulta(visto["teclaDerecha"]["hash"])) == {"plataforma", "pregunta"}


def test_una_sola_corrida_deja_las_flechas_solo_si_hay_otra_plataforma(visto):
    v = visto["marca22"]
    assert len(v["tarjetas"]) == 1
    assert _elegida(v) == "chatgpt"
    # ChatGPT es la primera plataforma: no hay anterior; Claude sigue.
    assert v["cuenta"] == "Respuesta 1 de 1"
    assert [f["deshabilitada"] for f in v["flechas"]] == [True, False], v


def test_deslizar_la_pista_en_el_telefono_mueve_el_rotulo(visto):
    assert visto["telefono"]["cuenta"] == "Respuesta 1 de 3"
    assert visto["telefono"]["flechas"] == [], "en el teléfono se desliza con el dedo"
    assert visto["deslizada"]["cuenta"] == "Respuesta 2 de 3"


# ── 4 · La tarjeta ───────────────────────────────────────────────────────


def test_la_marca_llega_resaltada_al_dom(visto):
    t = visto["desdeLaFicha"]["tarjetas"]
    assert t[0]["marcas"] == ["Banco de Chile"], t[0]


def test_la_tarjeta_lleva_la_pregunta_la_plataforma_y_la_fecha(visto):
    t = visto["desdeLaFicha"]["tarjetas"][0]
    assert t["pregunta"] == "¿Cuáles son los banca en Chile?"
    assert "ChatGPT" in t["meta"] and "20 de octubre de 2026" in t["meta"], t["meta"]


def test_si_la_respuesta_no_nombra_a_la_marca_se_dice_y_se_muestra_igual(visto):
    t = visto["desdeLaFicha"]["tarjetas"]
    assert t[1]["aviso"] == "Esta respuesta no nombra a Banco de Chile"
    assert t[1]["firma"] and t[1]["marcas"] == []
    assert t[0]["aviso"] is None and t[2]["aviso"] is None


def test_sin_respuestas_se_dice_que_no_respondio(visto):
    v = visto["pegadaCopilot"]
    assert v["sinRespuesta"] == "Esta plataforma no respondió esta pregunta en la medición.", v["texto"][:300]
    assert v["tarjetas"] == []
    assert _elegida(v) == "copilot", "la dirección pedía Copilot y se respetó"


def test_la_respuesta_va_en_la_letra_del_panel(visto):
    assert "Outfit" in visto["desdeLaFicha"]["letraTexto"], visto["desdeLaFicha"]["letraTexto"]


# ── 5 · Estados ──────────────────────────────────────────────────────────


def test_mientras_llega_la_respuesta_dice_cargando(visto):
    assert visto["cargando"]["cargando"], visto["cargando"]["texto"][:200]


def test_un_error_del_servidor_no_se_confunde_con_un_enlace_roto(visto):
    v = visto["errorServidor"]
    assert v["hay"], "un error del servidor no tumba la página"
    assert v["error"] and "servidor" in v["error"], v
    assert ROTO not in v["texto"]


def test_un_404_de_pregunta_privada_es_el_mismo_enlace_roto_que_una_pregunta_que_no_existe(visto):
    a, b = visto["prohibida"], visto["pegadaPreguntaDesconocida"]
    assert a["vacio"] == ROTO and b["vacio"] == ROTO, (a["vacio"], b["vacio"])
    assert a["notas"] == b["notas"]
    assert not a["hay"]


def test_las_respuestas_se_piden_con_pedir_como_el_resto_del_panel(visto):
    """Un 403 en `/respuestas` tiene que disparar la misma reacción que en
    cualquier otra llamada: por eso el pedido pasa por `pedir`, el de app.js."""
    ps = visto["porPedir"]
    assert any("/respuestas?" in u and "pregunta=1.1" in u for u in ps), ps


def test_un_403_en_las_respuestas_no_se_toma_por_enlace_roto(visto):
    """El 403 es «la cuenta perdió el acceso», no «ese enlace no existe»: la
    página no lo disfraza de enlace roto (en modo local `pedir` lo deja como
    error visible)."""
    v = visto["cuentaPerdida"]
    assert ROTO not in v["texto"], v["texto"][:200]
    assert v["error"], v


def test_una_pregunta_privada_por_direccion_sin_cuenta_de_artool_es_enlace_roto(visto):
    v = visto["invitadoPrivada"]
    assert v["vacio"] == ROTO and not v["hay"]
    assert "controversias" not in v["texto"]


def test_una_plataforma_desconocida_es_enlace_roto(visto):
    assert visto["pegadaPlataformaDesconocida"]["vacio"] == ROTO


def test_una_plataforma_desconocida_no_llega_a_pedir_una_respuesta(visto):
    """La decide el catálogo: el enlace roto sale sin preguntarle al servidor
    por una plataforma que no existe."""
    ps = visto["pedidosPlataformaDesconocida"]
    assert ps and all("/opciones" in u for u in ps), ps


def test_sin_perfil_en_la_direccion_va_el_primero_del_catalogo(visto):
    v = visto["pegadaSinPerfil"]
    assert [x["elegido"] for x in v["perfiles"]] == [True, False, False], v["perfiles"]
    assert _consulta(v["hash"])["perfil"] == "base", v["hash"]


# ── 6 · La dirección ─────────────────────────────────────────────────────


def test_la_direccion_pegada_restaura_la_seleccion(visto):
    v = visto["pegadaPerfil"]
    assert _elegida(v) == "claude"
    assert v["pregunta"] == "2.1"
    assert [x["elegido"] for x in v["perfiles"]] == [False, False, True]
    assert v["tarjetas"][0]["firma"] == "firma:claude|2.1|laboral|1"
    assert _consulta(v["hash"]) == {"plataforma": "claude", "pregunta": "2.1", "perfil": "laboral"}


def test_un_perfil_sobre_una_pregunta_sin_perfiles_se_descarta(visto):
    v = visto["pegadaPerfilSobrante"]
    assert v["tarjetas"][0]["firma"] == "firma:chatgpt|2.2|-|1"
    assert "perfil" not in _consulta(v["hash"])


def test_atras_desde_la_pagina_vuelve_a_la_ficha(visto):
    a = visto["atras"]
    assert a["ficha"] and a["hash"] == f"#/marca/{F.BID}", a


# ── 7 · Teléfono ─────────────────────────────────────────────────────────


def test_a_390_px_no_hay_scroll_horizontal(visto):
    v = visto["telefono"]
    assert v["ancho"]["pagina"] <= v["ancho"]["ventana"], v["ancho"]
    assert v["desbordes"] == [], v["desbordes"]
    assert v["columnasPlat"] == 2, "en el teléfono las plataformas van en dos columnas"


def test_la_pagina_no_deja_errores_en_la_consola(visto):
    """Un `console.error` o una excepción que nadie declaró reprueba: tres
    defectos de una tarde pasaban la suite en verde y solo se veían ahí."""
    assert visto["errores"] == [], visto["errores"]


def test_la_tarjeta_no_pinta_huecos_como_texto(visto):
    """`append(null)` escribe «null» en pantalla: lo que no va, no se dibuja."""
    for clave in ("desdeLaFicha", "marca22", "financiero", "pegadaPerfil"):
        for t in visto[clave]["tarjetas"]:
            assert "null" not in t["texto"] and "undefined" not in t["texto"], (clave, t["texto"][:200])


def test_cambiar_de_pregunta_no_tapa_la_pagina_con_la_precarga(visto):
    """La espera de una tarjeta es de la tarjeta: los selectores siguen a la vista."""
    v = visto["cargando"]
    assert v["cargando"] and not v["tapada"], v
