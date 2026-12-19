"""Los candidatos a publicar en la grilla del panel interno, MIRADOS en Chrome
(`candidatos_admin_arnes.mjs`), detrás del mismo balanceador falso que
`test_panel_interno_navegador.py`.

* **Administración:** el botón «Pasar a producción» va arriba a la derecha, a
  la altura de la leyenda, con la cantidad de candidatos. Elegir una tarjeta
  no publicada muestra su botón; marcarla y quitarla cambia la tarjeta, la
  cantidad y la leyenda sin recargar, y queda en Firestore. El modal lista los
  candidatos. El botón de la barra lleva el trámite: «Preparar para pasar a
  producción» pide la revisión (deshabilitado, con indicador); con la
  revisión lista (un promotor falso la deja lista) se pone verde con
  advertencia, «Pasar a producción»; abre la advertencia (cancelar no
  confirma nada); confirmar pasa a «Pasando a producción…» y la grilla se
  recarga con el rubro publicado. Una tarjeta publicada ofrece «Despublicar»,
  con su advertencia; confirmada, la tarjeta vuelve a no publicada.
* **Sin Administración:** ningún botón, y la escritura forzada desde la página
  recibe 403.

Sin `node` o sin Chrome se salta; `PANEL_INTERNO_NAV=exigir` lo vuelve fallo.
`PANEL_INTERNO_CAPTURAS=<dir>` guarda capturas.
"""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from segunlaia.api.panel import candidatos as cand
from segunlaia.api.panel import store as st
from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from tests.api.navegador import chrome as _chrome
from tests.api.navegador import correr
from tests.api.panel import datos_ficha as F
from tests.api.panel.test_candidatos_admin import (ADMIN, EQUIPO, FirestoreFalso, Resolutor,
                                                   con_latido, escrito, transaccion_falsa)
from tests.api.panel.test_panel_interno_navegador import PREFIJO, Balanceador, _falta, _servidor

RAIZ = Path(__file__).resolve().parents[3]
ARNES = Path(__file__).parent / "candidatos_admin_arnes.mjs"
CAPTURAS = os.environ.get("PANEL_INTERNO_CAPTURAS")
AHORA = "2026-12-03T12:00:00+00:00"
HUELLA = "abcd1234abcd1234"
PASOS_OK = [{"paso": p, "estado": "ok", "en": AHORA, "detalle": None}
            for p in ("autorizacion", "seco", "respaldo", "copia", "verificacion", "marca",
                      "sitio_publico")]


class ConPromotorFalso(cand.Candidatos):
    """El promotor (un job de producción) avanza la solicitud entre dos
    consultas de la pantalla: la revisión lista y, confirmada, publicada o
    despublicada, con la copia de la lista que deja en el interno."""

    def solicitud(self, sid):
        d = super().solicitud(sid)
        if d is None:
            return None
        ref = self._cli.collection(cand.COLECCION_SOLICITUDES).document(sid)
        copia = self._cli.collection(cand.COLECCION).document(cand.DOC_PUBLICADOS)
        if d["estado"] == cand.SECO_PEDIDO:
            d = {**d, "estado": cand.SECO_LISTO, "pasos": PASOS_OK[:2], "plan": {
                "listo": True, "huella": HUELLA, "cortes": [],
                "avisos": ["El logo de 1 marca es distinto en producción; se mantendrá el de producción."],
                "resumen": {"respuestas": 1234, "menciones": 1, "puntajes": 0, "logos": 2}}}
            ref.set(d)
        elif d["estado"] == cand.CONFIRMADA:
            antes = set(self.publicados())
            despublicar = d.get("accion") == cand.DESPUBLICAR
            ids = sorted(antes - set(d["rubros"]) if despublicar else antes | set(d["rubros"]))
            d = {**d, "estado": "despublicada" if despublicar else "publicada", "pasos": PASOS_OK}
            ref.set(d)
            copia.set({"ids": ids, "version": 1})
        return d


def mirar(correo: str, capturas: str | None = None, escena: str | None = None, *,
          datos: dict | None = None, extra: tuple[str, ...] = (), latido: bool = True,
          promotor: type = None) -> tuple[dict, FirestoreFalso]:
    if not shutil.which("node"):
        _falta("`node` en el PATH")
    if not _chrome():
        _falta("un Chrome/Chromium instalado")
    fs = FirestoreFalso(con_latido(datos) if latido else datos)
    lista = cand.ListaDeProduccion(fs, semilla=lambda: st.CATEGORIAS_LISTADAS, segundos=0)
    candidatos = (promotor or ConPromotorFalso)(fs, semilla=lambda: st.CATEGORIAS_CANDIDATAS,
                                 publicados=lista.ids,
                                 transaccion=transaccion_falsa, ahora=lambda: AHORA)
    app = create_panel_app(
        PanelStoreEstatico(F.datos()), logos=CatalogoLogos(),
        token_verifier=lambda _t: {"email": correo, "email_verified": True},
        resolutor=Resolutor(), servir_front=True, jerarquia=F.jerarquia(),
        oficiales=F.Oficiales(),
        store_confiabilidad=PanelStoreEstatico(F.datos_de_confiabilidad()),
        store_recomendacion=PanelStoreEstatico(F.datos_de_recomendacion()),
        portada_publica=False, prefijo_base=PREFIJO, modo_interno=True,
        candidatos=candidatos)
    lb = Balanceador(app, PREFIJO, cabecera=True)
    with _servidor(lb) as origen:
        args = ["node", str(ARNES), f"{origen}{PREFIJO}/panel", _chrome(), F.INVERSIONES, F.CID,
                F.UCID, *extra]
        if capturas:
            Path(capturas).mkdir(parents=True, exist_ok=True)
            args += ["--capturas", capturas]
        if escena:
            args += ["--escena", escena]
        proc = correr(args, cwd=RAIZ, capture_output=True, text=True, timeout=300)
    if proc.returncode != 0:
        raise AssertionError(f"el arnés no pudo mirar la grilla:\n{proc.stderr[-3000:]}")
    return json.loads(proc.stdout), fs


@pytest.fixture(scope="module")
def admin():
    # Universidades entra como candidata (siembra); Banca es publicada y
    # Administradoras de inversión, ninguna de las dos.
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(st, "CATEGORIAS_CANDIDATAS", (F.UCID,))
        return mirar(ADMIN, capturas=f"{CAPTURAS}/candidatos-admin" if CAPTURAS else None)


@pytest.fixture(scope="module")
def equipo():
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(st, "CATEGORIAS_CANDIDATAS", (F.UCID,))
        return mirar(EQUIPO)


@pytest.fixture(scope="module")
def resincroniza():
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(st, "CATEGORIAS_CANDIDATAS", (F.UCID,))
        return mirar(ADMIN, escena=f"resincronizar:{F.UCID}")


# ── Administración ───────────────────────────────────────────────────────

def test_admin_recorre_todo_sin_errores(admin) -> None:
    v, _ = admin
    assert v["lista"] and v["errores"] == [], v["errores"]
    assert v["desborde"] <= 0


def test_el_boton_de_produccion_va_a_la_derecha_de_la_leyenda(admin) -> None:
    ini = admin[0]["inicial"]
    assert ini["boton"] == {"texto": "Preparar para pasar a producción1", "deshabilitado": False}, ini
    assert ini["leyenda"] == ["Publicado", "Candidato a publicar"]
    assert ini["misma_altura"] is True and ini["boton_a_la_derecha"] is True, ini


def test_solo_las_tarjetas_no_publicadas_tienen_boton_y_solo_al_elegirlas(admin) -> None:
    v, _ = admin
    assert sorted(v["inicial"]["chips"]) == sorted([F.UCID, F.INVERSIONES])
    assert v["publicadoSinChip"] is True
    assert v["chipVisibleSinElegir"] is False
    assert v["chipVisibleAlElegir"] is True and v["sigueEnLaGrilla"] is True
    assert v["chipTexto"] == "Marcar como candidato"


def test_escape_o_un_clic_fuera_sueltan_la_tarjeta_elegida(admin) -> None:
    """La tarjeta elegida (primer clic: su botón y la flecha) se suelta con
    Escape o con un clic en cualquier otro lugar de la página; el clic en su
    propio botón no la suelta."""
    s = admin[0]["soltar"]
    elegida = {"marcada": True, "pulsada": "true", "chip": True}
    suelta = {"marcada": False, "pulsada": "false", "chip": False}
    assert s["antes"] == elegida
    assert s["trasEscape"] == suelta, s
    assert s["reelegida"] == elegida
    assert s["trasClicFuera"] == suelta, s
    assert s["sigueEnLaGrilla"] is True, "el clic fuera no debe entrar a ningún rubro"
    assert s["trasClicEnSuBoton"]["marcada"] is True, s


def test_marcar_un_rubro_pone_al_dia_toda_la_grilla(resincroniza) -> None:
    """Otra sesión quitó Universidades después de cargar la página (aquí se
    sigue viendo como candidata). Al marcar Administradoras de inversión, la
    respuesta trae la lista completa y Universidades deja de verse como
    candidata, con el contador y su botón al día."""
    v, fs = resincroniza
    assert v["errores"] == [] and v["cambioAjeno"] == 200
    assert v["antesDeMarcar"]["candidatos"] == [F.UCID], "la página no sabía del cambio"
    assert v["marcado"] is True
    assert v["trasMarcar"]["candidatos"] == [F.INVERSIONES], v["trasMarcar"]
    assert v["trasMarcar"]["boton"]["texto"] == "Preparar para pasar a producción1"
    assert v["chipDelOtro"] == "Marcar como candidato"
    # Banca sigue publicada: la puesta al día no toca lo publicado.
    assert v["trasMarcar"]["leyenda"] == ["Publicado", "Candidato a publicar"]
    assert fs.datos["segunlaia_rubros_candidatos"]["vigentes"]["ids"] == [F.INVERSIONES]


def test_marcar_y_quitar_se_ve_sin_recargar(admin) -> None:
    v, _ = admin
    assert v["marcado"] is True
    assert sorted(v["trasMarcar"]["candidatos"]) == sorted([F.UCID, F.INVERSIONES])
    assert v["trasMarcar"]["boton"]["texto"] == "Preparar para pasar a producción2"
    assert v["chipTrasMarcar"] == "Quitar de candidatos"
    assert "quedó como candidato a publicar" in v["trasMarcar"]["aviso"]
    assert v["quitado"] is True
    assert v["trasQuitar"]["candidatos"] == [F.UCID]
    assert v["trasQuitar"]["boton"]["texto"] == "Preparar para pasar a producción1"
    assert "ya no es candidato" in v["trasQuitar"]["aviso"]


def test_marcar_y_quitar_quedan_en_firestore_con_quien_y_cuando(admin) -> None:
    _, fs = admin
    historial = sorted((h for h in fs.datos[cand.COLECCION_HISTORIAL].values()
                        if h["category_id"] == F.INVERSIONES), key=lambda h: not h["candidato"])
    assert historial == [
        {"category_id": F.INVERSIONES, "candidato": True, "por": ADMIN, "en": AHORA},
        {"category_id": F.INVERSIONES, "candidato": False, "por": ADMIN, "en": AHORA}]


def test_preparar_deshabilita_el_boton_y_pide_la_revision(admin) -> None:
    v, fs = admin
    assert v["inicialBoton"] == "Preparar para pasar a producción1"
    assert v["preparando"] is True
    pedidas = [s for s in fs.datos[cand.COLECCION_SOLICITUDES].values() if s.get("accion") == "publicar"]
    assert len(pedidas) == 1 and pedidas[0]["rubros"] == [F.UCID]
    assert sum("solicitudes-de-publicacion" in p for p in v["posts"]) == 1


def test_con_la_revision_lista_el_boton_se_pone_verde(admin) -> None:
    v, _ = admin
    assert v["listo"] is True and v["listoVerde"] is True


def test_la_advertencia_lista_los_rubros_y_lo_que_se_copiara(admin) -> None:
    v, _ = admin
    assert v["modal"] is True
    m = v["modalContenido"]
    assert m["titulo"].startswith("¿Seguro que quieres pasar a producción")
    assert m["rubros"] == ["Universidades"]
    assert m["resumen"] == ["1.234 respuestas", "1 mención", "2 logos"]   # sin los ceros
    assert any("logo" in n for n in m["notas"])
    assert m["botones"] == ["Cancelar", "Sí, pasar a producción"]


#: El aviso, con la ortografía corregida.
AVISO_PUBLICO = ("Si pasas estos rubros a producción, serán visibles públicamente "
                 "en segunlaia.mi-dominio.example y los podrá ver cualquier persona.")


def test_la_advertencia_avisa_que_los_rubros_quedan_publicos(admin) -> None:
    """Después de la lista y antes de los botones, como párrafo normal del
    modal (mismo color que el texto, no un aviso de error)."""
    m = admin[0]["modalContenido"]
    assert m["publico"] == AVISO_PUBLICO
    b = m["bloques"]
    assert b.index("cg-dlg-lista") < b.index("cg-dlg-texto", b.index("cg-dlg-lista")) < b.index("cg-dlg-botones"), b
    assert m["publicoColor"] is True


def test_cancelar_la_advertencia_no_confirma_y_sigue_listo(admin) -> None:
    v, _ = admin
    assert v["modalCerrado"] is True and v["sigueListo"] is True
    assert v["postsTrasCancelar"] == 0


def test_confirmar_manda_la_huella_y_publica(admin) -> None:
    v, fs = admin
    assert v["pasando"] is True and v["recargada"] is True
    s = next(x for x in fs.datos[cand.COLECCION_SOLICITUDES].values() if x.get("accion") == "publicar")
    assert s["huella_confirmada"] == HUELLA and s["confirmada_por"] == ADMIN
    assert F.UCID not in v["trasPublicar"]["candidatos"]


def test_sin_candidatos_el_boton_queda_deshabilitado(admin) -> None:
    v, _ = admin
    sin = v["sinCandidatos"]
    assert sin["candidatos"] == [] and sin["boton"] == {
        "texto": "Preparar para pasar a producción0", "deshabilitado": True}, sin
    # La leyenda deja de nombrar a los candidatos cuando no queda ninguno.
    assert sin["leyenda"] == ["Publicado"]


def test_despublicar_con_advertencia_y_la_tarjeta_vuelve_a_no_publicada(admin) -> None:
    v, fs = admin
    assert v["despubVisible"] is True and v["despubTexto"] == "Despublicar"
    m = v["modalDespubContenido"]
    assert m["titulo"].startswith("¿Seguro que quieres despublicar «")
    assert m["texto"] == ("El rubro dejará de verse públicamente en segunlaia.mi-dominio.example. "
                          "No se borra ningún dato.")
    assert m["botones"] == ["Cancelar", "Sí, despublicar"]
    assert v["despubTrasCancelar"] == 0
    assert v["despublicando"] is True and v["despublicada"] is True
    d = next(x for x in fs.datos[cand.COLECCION_SOLICITUDES].values() if x.get("accion") == "despublicar")
    assert (d["rubros"], d["solicitado_por"], d["confirmada_por"]) == ([F.CID], ADMIN, ADMIN)
    assert F.CID not in fs.datos[cand.COLECCION][cand.DOC_PUBLICADOS]["ids"]


# ── Retomar al cargar la página ──────────────────────────────────────────

def _con_revision_lista(rubros):
    return {cand.COLECCION_SOLICITUDES: {"s1": {
        "rubros": rubros, "solicitado_por": ADMIN, "solicitado_en": AHORA,
        "estado": cand.SECO_LISTO, "accion": "publicar",
        "plan": {"listo": True, "huella": HUELLA, "resumen": {}, "cortes": [], "avisos": []}}}}


def _retomar(rubros):
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(st, "CATEGORIAS_CANDIDATAS", (F.UCID,))
        return mirar(ADMIN, datos=_con_revision_lista(rubros), extra=("--solo-retomar",))


def test_al_recargar_con_la_revision_lista_el_boton_sigue_verde() -> None:
    v, fs = _retomar([F.UCID])
    assert v["errores"] == [], v["errores"]
    assert v["retomadoVerde"] is True
    assert v["retomado"]["boton"]["texto"] == "⚠Pasar a producción"
    assert fs.datos[cand.COLECCION_SOLICITUDES]["s1"]["estado"] == cand.SECO_LISTO


def test_al_recargar_con_otros_candidatos_vuelve_al_inicio_y_descarta() -> None:
    """La revisión se preparó con otros candidatos (alguien los cambió y
    recargó): no se ofrece pasar a producción."""
    v, fs = _retomar([F.INVERSIONES])
    assert v["retomadoVerde"] is False
    assert v["retomado"]["boton"]["texto"] == "Preparar para pasar a producción1"
    assert fs.datos[cand.COLECCION_SOLICITUDES]["s1"]["estado"] == cand.DESCARTADA
    assert sum("/descartar" in p for p in v["posts"]) == 1


# ── Sin promotor activo, y un promotor que no responde ───────────────────

def test_sin_latido_el_boton_no_esta_disponible_y_no_hay_despublicar() -> None:
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(st, "CATEGORIAS_CANDIDATAS", (F.UCID,))
        v, fs = mirar(ADMIN, latido=False, extra=("--solo-retomar",))
    assert v["errores"] == [], v["errores"]
    assert v["retomado"]["boton"] == {"texto": "Pasar a producción no está disponible todavía",
                                      "deshabilitado": True}
    assert v["despubEnPagina"] == 0
    # Marcar candidatos sigue igual.
    assert sorted(v["retomado"]["chips"]) == sorted([F.UCID, F.INVERSIONES])
    assert cand.COLECCION_SOLICITUDES not in fs.datos


def test_si_el_promotor_no_responde_la_pantalla_se_rinde_y_descarta() -> None:
    """Con latido pero sin que nadie avance la solicitud: pasado el tope (3 s
    aquí; 20 min de verdad) el botón vuelve al inicio con el aviso y la
    solicitud queda descartada."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(st, "CATEGORIAS_CANDIDATAS", (F.UCID,))
        mp.setattr(cand, "SEGUNDOS_DE_TOPE_EN_PANTALLA", 3)
        v, fs = mirar(ADMIN, escena="tope", promotor=cand.Candidatos)
    assert v["errores"] == [], v["errores"]
    assert v["rendido"] is True
    assert v["trasRendirse"]["aviso"] == "El proceso de publicación no respondió."
    assert v["trasRendirse"]["boton"] == {"texto": "Preparar para pasar a producción1",
                                          "deshabilitado": False}
    (s,) = fs.datos[cand.COLECCION_SOLICITUDES].values()
    assert s["estado"] == cand.DESCARTADA


# ── Sin Administración ───────────────────────────────────────────────────

def test_sin_admin_no_hay_botones_y_el_servidor_rechaza(equipo) -> None:
    v, fs = equipo
    assert v["errores"] == [], v["errores"]
    assert v["inicial"]["boton"] is None and v["inicial"]["chips"] == []
    assert v["chipsTrasElegir"] == 0
    assert v["despubSinAdmin"] == 0
    # La grilla sigue marcando (leyenda incluida): solo faltan los botones.
    assert v["inicial"]["candidatos"] == [F.UCID]
    assert v["inicial"]["leyenda"] == ["Publicado", "Candidato a publicar"]
    assert v["forzado"] == [403, 403]
    assert escrito(fs.datos) == {}
