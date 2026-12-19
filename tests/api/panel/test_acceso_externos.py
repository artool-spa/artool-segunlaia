"""Quién entra al panel de producto: @ejemplo.org, o una cuenta de fuera dada
de alta en `segunlaia_roles` con el rol `panel`.

**El test que importa acá es el negativo.** Lo que falla en silencio en una
puerta no es que alguien no entre —eso lo reporta el que no entró, el mismo
día— es que entre alguien que no debía, que no lo reporta nadie. De ahí el
orden de este archivo: primero quién NO entra, después quién sí.

Y el negativo más caro no está en este panel. `make_require_user` la usan
cuatro aplicaciones, y una de ellas —`segunlaia-api`— está en Cloud Run con
`allUsers` en `roles/run.invoker` y expone el `POST /runs` que dispara el
harvester: una corrida completa pagada. Si la admisión de externos
ensanchara la regla ahí adentro, un externo del panel ganaría acceso a ese
servicio. `TestLaAdmisionNoSaleDelPanel` lo comprueba con un externo dado
de alta con todos los roles.

Los resolutores son el `ResolutorDeRoles` real sobre un Firestore falso
(`altas_falsas.py`): la caché y la denegación ante fallas son las de
producción.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from segunlaia.api.auth import ACCESO_RESTRINGIDO, make_require_user, normalizar_correo
from segunlaia.api.errors import ApiError
from segunlaia.api.panel.app import create_panel_app
from segunlaia.api.panel.logos import CatalogoLogos
from segunlaia.api.panel.store import PanelStoreEstatico
from segunlaia.api.roles import (
    ROL_ADMIN,
    ROL_CLASIFICADOR,
    ROL_EDITOR_FICHAS,
    ROL_LECTOR,
    ROL_PANEL,
    TODOS_LOS_ROLES,
)
from tests.api.panel.altas_falsas import fila, resolutor_con_altas
from tests.api.panel.datos_panel import DATOS

INVITADA = "invitada@cliente.cl"
AJENA = "cualquiera@gmail.com"
DEL_EQUIPO = "miembro-1@ejemplo.org"


class _Reloj:
    def __init__(self):
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def _verificador(correos_validos: dict[str, dict]):
    """Un verificador de ID tokens que mapea token -> claims.

    No se inventa claims: devuelve lo que diría Firebase para esa cuenta, y
    levanta para un token que no conoce (eso es un 401, no un 403)."""

    def verificar(token: str) -> dict:
        if token not in correos_validos:
            raise ValueError("token desconocido")
        return correos_validos[token]

    return verificar


def _claims(correo: str, verificado: bool = True) -> dict:
    return {"email": correo, "email_verified": verificado}


TOKENS = {
    "t-invitada": _claims(INVITADA),
    "t-ajena": _claims(AJENA),
    "t-equipo": _claims(DEL_EQUIPO),
    "t-invitada-sin-verificar": _claims(INVITADA, verificado=False),
}


def _panel(altas=(), *, resolutor=None, **kw):
    return create_panel_app(
        PanelStoreEstatico(DATOS),
        logos=CatalogoLogos(),
        token_verifier=_verificador(TOKENS),
        resolutor=resolutor if resolutor is not None else resolutor_con_altas(altas),
        **kw,
    )


def _cliente(app, token: str) -> TestClient:
    c = TestClient(app)
    c.headers.update({"Authorization": f"Bearer {token}"})
    return c


def _grilla(app, token: str) -> int:
    return _cliente(app, token).get("/api/grilla").status_code


# ── 1 · Quién NO entra ────────────────────────────────────────────────────


class TestElNegativo:
    """Lo que esta tanda no puede romper: que entre quien no debía."""

    def test_un_externo_sin_fila_no_entra(self):
        assert _grilla(_panel([INVITADA]), "t-ajena") == 403

    def test_tampoco_entra_sin_ninguna_alta(self):
        assert _grilla(_panel([]), "t-ajena") == 403

    def test_sin_resolutor_no_entra_nadie(self):
        """Sin resolutor no hay quién diga quién tiene el rol: falla cerrado,
        también para @ejemplo.org."""
        app = create_panel_app(PanelStoreEstatico(DATOS), logos=CatalogoLogos(),
                               token_verifier=_verificador(TOKENS), resolutor=None)
        assert _grilla(app, "t-invitada") == 403
        assert _grilla(app, "t-equipo") == 403

    @pytest.mark.parametrize("rol", [ROL_LECTOR, ROL_CLASIFICADOR,
                                     ROL_EDITOR_FICHAS, ROL_ADMIN])
    def test_un_rol_del_administrador_NO_abre_el_panel(self, rol):
        """«Panel da el panel»: un externo con Lector (o cualquier rol del
        back-office) y sin `panel` entra al back-office pero no al panel.
        Mutante: aceptar un rol del administrador como si fuera Panel."""
        app = _panel({INVITADA: fila(rol)})
        assert _grilla(app, "t-invitada") == 403, (
            f"un externo con solo {rol!r} entró al panel: el panel pide el rol "
            "`panel` y ningún otro lo implica")

    def test_ni_todos_los_roles_del_administrador_juntos(self):
        app = _panel({INVITADA: fila(ROL_ADMIN, ROL_CLASIFICADOR, ROL_EDITOR_FICHAS)})
        assert _grilla(app, "t-invitada") == 403

    def test_una_fila_revocada_no_entra(self):
        app = _panel({INVITADA: fila(ROL_PANEL, activo=False)})
        assert _grilla(app, "t-invitada") == 403

    def test_una_fila_sin_campo_activo_no_entra(self):
        app = _panel({INVITADA: {"roles": [ROL_PANEL]}})
        assert _grilla(app, "t-invitada") == 403

    def test_una_fila_con_roles_mal_formados_no_entra(self):
        app = _panel({INVITADA: {"roles": ROL_PANEL, "activo": True}})
        assert _grilla(app, "t-invitada") == 403

    def test_un_externo_sin_el_correo_verificado_no_entra(self):
        """Estar dado de alta no salta la verificación del correo. Las altas
        se escriben con direcciones, y una dirección sin verificar es una
        que cualquiera pudo declarar en su cuenta."""
        app = _panel([INVITADA])
        assert _grilla(app, "t-invitada-sin-verificar") == 403

    def test_email_verified_se_mira_ANTES_que_la_fila(self):
        """Ni siquiera se consulta Firestore para un correo sin verificar."""
        r = resolutor_con_altas([INVITADA])
        _grilla(_panel(resolutor=r), "t-invitada-sin-verificar")
        assert r.client.lecturas == []

    def test_sin_credencial_sigue_siendo_401(self):
        assert TestClient(_panel([INVITADA])).get("/api/grilla").status_code == 401

    def test_una_credencial_que_no_vale_es_401_y_no_403(self):
        """«Entra de nuevo» y «tu cuenta no entra» son pantallas distintas:
        el front reintenta una y no la otra."""
        assert _grilla(_panel([INVITADA]), "t-inventado") == 401

    def test_el_alta_no_abre_rutas_nuevas(self):
        """El alta mueve quién es un usuario válido, no qué hay detrás de la
        puerta: un externo ve el panel, no más que el panel."""
        app = _panel([INVITADA])
        assert set(app.openapi()["paths"]) == {
            "/health", "/api/grilla", "/api/categorias", "/api/categorias/orden",
            "/api/categoria/{category_id}", "/api/marca/{brand_id}",
            "/api/marca/{brand_id}/superficie/{plataforma}", "/api/validacion",
            # Las respuestas de la IA por marca (C29): las privadas las cierra
            # el servidor al externo.
            "/api/marca/{brand_id}/respuestas",
            "/api/marca/{brand_id}/respuestas/opciones",
            "/api/marca/{brand_id}/fuentes",
            # La respuesta completa de una cita (C22): lectura, con la misma
            # puerta; las zonas privadas las cierra el servidor al externo.
            "/api/respuesta/{response_id}",
            # La zona cualitativa (C22/C19): un externo recibe solo lo público.
            "/api/marca/{brand_id}/cualitativa",
            # La cartera (C22 §8): solo índice y fuentes, sin zona privada.
            "/api/marca/{brand_id}/cartera", "/api/marca/{brand_id}/cartera/fuentes",
            # El botón de opinar (C13), que es la única ruta de escritura.
            "/api/feedback",
            # La foto de una ficha de lugar de AI Mode: la ve igual cualquiera
            # con el rol, dentro del tope de gasto del mes.
            "/api/foto-lugar/{data_cid}",
        }


class TestFirestoreCaido:
    """Si no se puede consultar quién está dado de alta, un externo NO entra.
    Fallar abierto convertiría una caída de infraestructura en un bypass, y
    justo cuando nadie mira los logs por ese motivo."""

    def test_un_externo_dado_de_alta_recibe_403_si_firestore_no_contesta(self):
        r = resolutor_con_altas([INVITADA], caido=True)
        assert _grilla(_panel(resolutor=r), "t-invitada") == 403

    def test_aunque_la_falla_sea_un_error_de_programacion(self):
        """El resolutor clasifica distinto un bug propio (AttributeError…),
        pero deniega igual."""
        r = resolutor_con_altas([INVITADA], caido=True)
        r.client.excepcion = AttributeError
        assert _grilla(_panel(resolutor=r), "t-invitada") == 403

    def test_el_equipo_tampoco_entra_con_firestore_caido(self):
        """El panel exige el rol también a @ejemplo.org: sin poder consultarlo,
        nadie entra."""
        r = resolutor_con_altas([DEL_EQUIPO], caido=True)
        assert _grilla(_panel(resolutor=r), "t-equipo") == 403

    def test_al_equipo_se_le_consulta_el_rol(self):
        r = resolutor_con_altas([DEL_EQUIPO])
        assert _grilla(_panel(resolutor=r), "t-equipo") == 200
        assert r.client.lecturas == [DEL_EQUIPO]

    def test_si_el_resolutor_mismo_lanza_tampoco_entra(self):
        """Defensa en la capa de identidad: un predicado que lanza es un 403,
        no un 500 ni un 200. Mutante: fallar abierto ante la excepción."""

        class Roto:
            def roles_de(self, _correo):
                raise RuntimeError("roto")

        r = _cliente(_panel(resolutor=Roto()), "t-invitada").get("/api/grilla")
        assert r.status_code == 403
        assert r.json()["error"]["message"] == ACCESO_RESTRINGIDO


class TestCache:
    """La misma caché acotada del back-office (`TTL_CACHE_SEGUNDOS`, 30 s),
    sin caché negativa más larga: un alta o una revocación se ven en ese
    plazo, sin deploy."""

    def test_una_revocacion_se_ve_pasado_el_ttl(self):
        reloj = _Reloj()
        r = resolutor_con_altas([INVITADA], reloj=reloj)
        app = _panel(resolutor=r)
        assert _grilla(app, "t-invitada") == 200
        r.client.docs[INVITADA] = fila(ROL_PANEL, activo=False)
        reloj.t += 29
        assert _grilla(app, "t-invitada") == 200, "dentro del TTL vale la caché"
        reloj.t += 2
        assert _grilla(app, "t-invitada") == 403, "pasado el TTL se revoca"

    def test_un_alta_se_ve_pasado_el_ttl_sin_cache_negativa_mas_larga(self):
        reloj = _Reloj()
        r = resolutor_con_altas([], reloj=reloj)
        app = _panel(resolutor=r)
        assert _grilla(app, "t-invitada") == 403
        r.client.docs[INVITADA] = fila(ROL_PANEL)
        reloj.t += 31
        assert _grilla(app, "t-invitada") == 200

    def test_pasado_el_ttl_firestore_caido_deniega(self):
        """La entrada vencida no se resucita ante una falla."""
        reloj = _Reloj()
        r = resolutor_con_altas([INVITADA], reloj=reloj)
        app = _panel(resolutor=r)
        assert _grilla(app, "t-invitada") == 200
        r.client.caido = True
        reloj.t += 31
        assert _grilla(app, "t-invitada") == 403


class TestEl403NoDiceQuienEstaDadoDeAlta:
    """Un mensaje que distinguiera «no hay altas», «no estás», «no tienes el
    rol» y «te revocaron» convierte la puerta en un buscador de personas
    para cualquiera con una cuenta de Google."""

    def _mensaje(self, altas, token="t-ajena"):
        r = _cliente(_panel(altas), token).get("/api/grilla")
        return r.json()["error"]["message"]

    def test_el_mensaje_no_nombra_a_nadie(self):
        msg = self._mensaje([INVITADA, "otra@cliente.cl"])
        assert INVITADA not in msg and "otra@cliente.cl" not in msg

    def test_el_mensaje_no_dice_que_exista_un_registro(self):
        msg = self._mensaje([INVITADA])
        for palabra in ("lista", "invitad", "alta", "rol", "firestore",
                        "segunlaia_roles"):
            assert palabra not in msg.lower(), (
                f"el 403 nombra {palabra!r}: eso le dice a cualquiera con una "
                "cuenta de Google cómo se decide quién entra")

    def test_es_EL_MISMO_mensaje_en_todos_los_motivos(self):
        """Sin fila, sin el rol, revocada, Firestore caído: un solo texto."""
        sin_fila = self._mensaje([])
        sin_rol = self._mensaje({INVITADA: fila(ROL_LECTOR)}, "t-invitada")
        revocada = self._mensaje({INVITADA: fila(ROL_PANEL, activo=False)}, "t-invitada")
        caido = _cliente(_panel(resolutor=resolutor_con_altas([INVITADA], caido=True)),
                         "t-invitada").get("/api/grilla").json()["error"]["message"]
        assert sin_fila == sin_rol == revocada == caido == ACCESO_RESTRINGIDO

    def test_el_codigo_del_envelope_sigue_siendo_forbidden(self):
        r = _cliente(_panel([INVITADA]), "t-ajena").get("/api/grilla")
        assert r.json()["error"]["code"] == "forbidden"

    def test_el_mensaje_dice_que_el_acceso_es_restringido(self):
        assert "restringido" in self._mensaje([INVITADA]).lower()


# ── 2 · La admisión no sale del panel ─────────────────────────────────────


class TestLaAdmisionNoSaleDelPanel:
    """Un externo dado de alta con TODOS los roles: el panel lo deja entrar."""

    def test_y_el_panel_de_producto_SI_lo_deja_entrar(self):
        """La otra mitad de la pinza: si esto fuera rojo, los de arriba
        serían verdes por la razón equivocada."""
        app = _panel({INVITADA: fila(*sorted(TODOS_LOS_ROLES))})
        assert _grilla(app, "t-invitada") == 200


    def test_la_regla_por_defecto_de_la_factory_es_dominio_puro(self):
        """Sin `admite_externo`, `make_require_user` deja pasar solo el
        dominio."""
        require = make_require_user(_verificador(TOKENS))
        with pytest.raises(ApiError) as e:
            require("Bearer t-invitada")
        assert e.value.status_code == 403
        assert require("Bearer t-equipo")["email"] == DEL_EQUIPO

    def test_y_su_403_sigue_nombrando_el_dominio(self):
        """El mensaje de las apps sin admisión no cambió: ahí no hay nada
        que esconder, y decir el dominio hace diagnosticable el 403."""
        require = make_require_user(_verificador(TOKENS))
        with pytest.raises(ApiError) as e:
            require("Bearer t-ajena")
        assert "ejemplo.org" in e.value.message

    @pytest.mark.parametrize("correo", ["a@xejemplo.org", "a@ejemplo.org.otro.com",
                                        "ejemplo.org@gmail.com"])
    def test_el_dominio_se_compara_completo(self, correo):
        require = make_require_user(_verificador({"t": _claims(correo)}))
        with pytest.raises(ApiError) as e:
            require("Bearer t")
        assert e.value.status_code == 403


# ── 3 · Quién SÍ entra ────────────────────────────────────────────────────


class TestQuienEntra:

    def test_un_externo_con_el_rol_panel_entra(self):
        assert _grilla(_panel([INVITADA]), "t-invitada") == 200

    def test_panel_combinado_con_lector_tambien_entra(self):
        assert _grilla(_panel({INVITADA: fila(ROL_PANEL, ROL_LECTOR)}), "t-invitada") == 200

    def test_una_cuenta_del_dominio_SIN_fila_no_entra(self):
        assert _grilla(_panel([INVITADA]), "t-equipo") == 403

    def test_una_cuenta_del_dominio_CON_el_rol_panel_entra(self):
        assert _grilla(_panel([INVITADA, DEL_EQUIPO]), "t-equipo") == 200

    def test_la_del_dominio_con_fila_revocada_no_entra(self):
        app = _panel({DEL_EQUIPO: fila(ROL_PANEL, activo=False)})
        assert _grilla(app, "t-equipo") == 403

    @pytest.mark.parametrize("rol", [ROL_LECTOR, ROL_CLASIFICADOR,
                                     ROL_EDITOR_FICHAS, ROL_ADMIN])
    def test_ni_siquiera_un_admin_del_dominio_entra_sin_el_rol_panel(self, rol):
        """Ser de @ejemplo.org, o tener un rol del back-office, no abre el panel."""
        assert _grilla(_panel({DEL_EQUIPO: fila(rol)}), "t-equipo") == 403

    def test_una_cuenta_del_dominio_sin_verificar_no_entra_ni_con_el_rol(self):
        app = create_panel_app(
            PanelStoreEstatico(DATOS), logos=CatalogoLogos(),
            token_verifier=_verificador({"t": _claims(DEL_EQUIPO, verificado=False)}),
            resolutor=resolutor_con_altas([DEL_EQUIPO]))
        assert _grilla(app, "t") == 403

    def test_el_403_de_la_del_dominio_es_el_mismo_texto_que_el_de_fuera(self):
        sin_rol = _cliente(_panel([INVITADA]), "t-equipo").get("/api/grilla").json()
        de_fuera = _cliente(_panel([INVITADA]), "t-ajena").get("/api/grilla").json()
        assert sin_rol == de_fuera
        assert sin_rol["error"]["message"] == ACCESO_RESTRINGIDO

    def test_el_externo_ve_LOS_MISMOS_datos_de_la_grilla_que_el_equipo(self):
        app = _panel([INVITADA, DEL_EQUIPO])
        assert (_cliente(app, "t-invitada").get("/api/grilla").json()
                == _cliente(app, "t-equipo").get("/api/grilla").json())


# ── 4 · La puerta que el front consulta ───────────────────────────────────


class TestLaPuerta:
    """`/auth/puerta` no sale en `openapi()`, y una ruta que no sale ahí es
    justo la que puede quedarse fuera del auth-gate sin que nadie lo note."""

    def test_sin_credencial_no_contesta(self):
        assert TestClient(_panel([INVITADA])).get("/auth/puerta").status_code == 401

    def test_una_credencial_que_no_vale_es_401(self):
        assert _cliente(_panel([INVITADA]), "t-inventado").get(
            "/auth/puerta").status_code == 401

    def test_al_externo_con_panel_le_abre(self):
        assert _cliente(_panel([INVITADA]), "t-invitada").get(
            "/auth/puerta").status_code == 200

    def test_al_externo_sin_panel_le_contesta_403(self):
        app = _panel({INVITADA: fila(ROL_LECTOR)})
        assert _cliente(app, "t-invitada").get("/auth/puerta").status_code == 403

    def test_al_equipo_con_el_rol_le_abre(self):
        assert _cliente(_panel([DEL_EQUIPO]), "t-equipo").get(
            "/auth/puerta").status_code == 200

    def test_al_equipo_sin_el_rol_le_contesta_403(self):
        assert _cliente(_panel([INVITADA]), "t-equipo").get(
            "/auth/puerta").status_code == 403

    def test_a_una_cuenta_de_fuera_le_contesta_403(self):
        assert _cliente(_panel([INVITADA]), "t-ajena").get(
            "/auth/puerta").status_code == 403

    def test_su_403_tampoco_dice_quien_esta_dado_de_alta(self):
        r = _cliente(_panel([INVITADA]), "t-ajena").get("/auth/puerta")
        assert INVITADA not in r.text
        assert "lista" not in r.text.lower() and "rol" not in r.text.lower()

    def test_no_devuelve_ni_un_dato_del_panel_ni_el_correo(self):
        r = _cliente(_panel([INVITADA]), "t-invitada").get("/auth/puerta")
        assert r.json() == {"abre": True}

    def test_auth_config_NO_declara_que_haya_externos(self):
        """Es público: lo lee cualquiera con la URL, sin cuenta."""
        cfg = TestClient(_panel([INVITADA])).get("/auth/config").json()
        # Modificado (seguridad, 2026-11-24, modo público): `publico` dice si
        # ESTE host se lee sin sesión; no dice nada de cuentas de fuera.
        # Modificado (paquete de datos): `con_respuestas` dice si el panel
        # sirve respuestas completas; tampoco dice nada de cuentas.
        assert set(cfg) == {"firebase", "hosted_domain", "auth_desactivada",
                            "nota_dominio", "publico", "con_respuestas"}
        crudo = TestClient(_panel([INVITADA])).get("/auth/config").text
        assert INVITADA not in crudo
        for palabra in ("invitad", "allowlist", "lista", "externo"):
            assert palabra not in crudo.lower()


# ── 5 · Normalizar, en los dos lados ──────────────────────────────────────


class TestNormalizacion:
    """Una mayúscula que no entra se reporta como «no me deja entrar», que
    es el mismo síntoma que una credencial vencida, que un dominio
    equivocado y que un deploy viejo."""

    @pytest.mark.parametrize("en_el_token", [
        "Invitada@Cliente.cl", " invitada@cliente.cl ", "INVITADA@cliente.CL",
    ])
    def test_el_correo_del_token_se_normaliza_antes_de_buscar_la_fila(
            self, en_el_token: str):
        r = resolutor_con_altas([INVITADA])
        app = create_panel_app(
            PanelStoreEstatico(DATOS), logos=CatalogoLogos(),
            token_verifier=_verificador({"t": _claims(en_el_token)}),
            resolutor=r)
        assert _grilla(app, "t") == 200
        assert r.client.lecturas == [INVITADA]

    def test_el_predicado_recibe_el_correo_ya_normalizado(self):
        """La normalización es de `make_require_user`, no del predicado: un
        predicado que no normaliza por su cuenta (el resolutor sí lo hace)
        igual compara contra el id del documento, que se guarda normalizado.

        Mutante: pasarle al predicado el correo tal como viene en el token."""
        recibidos = []
        require = make_require_user(
            _verificador({"t": _claims("  Invitada@Cliente.CL ")}),
            admite_externo=lambda c: recibidos.append(c) or c == INVITADA)
        assert require("Bearer t")["email"] == "  Invitada@Cliente.CL "
        assert recibidos == [INVITADA]

    def test_normalizar_no_toca_los_puntos_ni_el_mas(self):
        """`a.b+x@gmail.com` y `ab@gmail.com` son la misma bandeja en Gmail
        y direcciones distintas en todos lados."""
        assert normalizar_correo("A.B+x@Gmail.com ") == "a.b+x@gmail.com"

    def test_lo_que_no_es_texto_no_es_un_correo(self):
        for basura in (None, 3, [], {}, object()):
            assert normalizar_correo(basura) == ""


class TestLaFactoryCompartida:
    """`rol_para_todos` es del panel; el comportamiento por defecto no cambió."""

    def _entra(self, correo, **kw):
        require = make_require_user(_verificador({"t": _claims(correo)}), **kw)
        try:
            require("Bearer t")
            return True
        except ApiError:
            return False

    def test_por_defecto_el_dominio_entra_aunque_haya_predicado(self):
        # Back-office: dominio, o externo admitido. Sin `rol_para_todos` el
        # predicado solo se pregunta a quien NO es del dominio.
        assert self._entra(DEL_EQUIPO, admite_externo=lambda c: False) is True
        assert self._entra(INVITADA, admite_externo=lambda c: True) is True

    def test_con_rol_para_todos_el_dominio_tambien_pasa_por_el_predicado(self):
        assert self._entra(DEL_EQUIPO, admite_externo=lambda c: False,
                           rol_para_todos=True) is False
        assert self._entra(DEL_EQUIPO, admite_externo=lambda c: True,
                           rol_para_todos=True) is True

    def test_si_el_predicado_lanza_el_del_dominio_tampoco_entra(self):
        def roto(_c):
            raise RuntimeError("x")
        assert self._entra(DEL_EQUIPO, admite_externo=roto, rol_para_todos=True) is False

    @pytest.mark.parametrize("respuesta", [None, 1, "si", [], 0])
    def test_solo_un_True_de_verdad_admite(self, respuesta):
        """Un predicado que no contesta `True` (None, un número, un texto)
        no admite: falla cerrado, también para el dominio."""
        for correo in (DEL_EQUIPO, INVITADA):
            assert self._entra(correo, admite_externo=lambda c: respuesta,
                               rol_para_todos=True) is False

    def test_sin_predicado_rol_para_todos_no_cambia_nada(self):
        assert self._entra(DEL_EQUIPO, rol_para_todos=True) is True

    def test_el_correo_sin_verificar_no_llega_al_predicado(self):
        visto = []
        require = make_require_user(
            _verificador({"t": _claims(DEL_EQUIPO, verificado=False)}),
            admite_externo=lambda c: visto.append(c) or True, rol_para_todos=True)
        with pytest.raises(ApiError):
            require("Bearer t")
        assert visto == []

    def test_solo_el_panel_la_enciende(self):
        """Ninguna otra aplicación pasa el argumento. Se busca el nombre del
        argumento y no `=True`: el panel lo pasa con una variable (lo apaga
        en la aplicación de los hosts con login), y un `=True` literal dejaría
        de verlo."""
        raiz = Path(__file__).resolve().parents[3]
        usan = [str(f.relative_to(raiz)) for f in (raiz / "segunlaia").rglob("*.py")
                if f.name != "auth.py"
                and "rol_para_todos=" in f.read_text(encoding="utf-8")]
        assert usan == ["segunlaia/api/panel/app.py"], usan


# ── 6 · El arranque ───────────────────────────────────────────────────────


class TestElArranque:
    """En un despliegue el panel construye su resolutor o no arranca."""

    def test_con_la_auth_real_sin_proyecto_no_arranca(self):
        from segunlaia.api.panel.__main__ import resolutor_de_roles

        with pytest.raises(ValueError):
            resolutor_de_roles({})

    def test_en_el_modo_local_no_se_consulta_firestore_y_entra_la_cuenta_local(self):
        from segunlaia.api.panel.__main__ import resolutor_de_roles
        from segunlaia.api.roles import ROL_PANEL

        r = resolutor_de_roles({}, token_verifier=lambda t: {})
        assert ROL_PANEL in r.roles_de("local@ejemplo.org")
        assert r.roles_de("otra@ejemplo.org") == frozenset()
        assert r.roles_de("alguien@gmail.com") == frozenset()

    def test_el_archivo_de_invitados_ya_no_existe(self):
        raiz = Path(__file__).resolve().parents[3]
        assert not (raiz / "segunlaia/api/panel/invitados.yaml").exists()
        assert not (raiz / "segunlaia/api/panel/invitados.py").exists()


# ── 7 · El front no decide ────────────────────────────────────────────────


class TestElFrontNoDecide:
    """El navegador no puede decidir esto: quién está dado de alta vive en
    el servidor y se queda ahí.

    Estos tests leen el texto del JS. No dicen que la función corra —de eso
    se encarga el arnés de `tests/api/test_login_firebase_navegador.py`—
    pero sí pueden PROHIBIR.
    """

    JS = (Path(__file__).resolve().parents[3]
          / "segunlaia/api/panel/static/app.js").read_text(encoding="utf-8")
    # Sin comentarios: los comentarios EXPLICAN la regla y nombran justo lo
    # que el código no puede nombrar.
    CODIGO = re.sub(r"(?m)^\s*//.*$", "",
                    re.sub(r"/\*.*?\*/", "", JS, flags=re.S))

    def test_el_front_no_nombra_el_registro(self):
        for palabra in ("invitado", "invitada", "allowlist", "lista blanca",
                        "segunlaia_roles"):
            assert palabra not in self.CODIGO.lower()

    def test_el_front_no_decide_el_dominio_por_su_cuenta(self):
        assert "DOMINIO" not in self.CODIGO
        assert "hosted_domain" not in self.CODIGO

    def test_el_front_le_PREGUNTA_al_servidor(self):
        assert "/auth/puerta" in self.JS
        assert "laPuertaSeAbre" in self.JS

    def test_la_pregunta_va_con_la_credencial(self):
        bloque = self.JS.split("async function laPuertaSeAbre")[1][:400]
        assert "Authorization" in bloque and "Bearer" in bloque

    def test_un_403_es_que_no_entra_y_cualquier_otro_error_NO(self):
        bloque = self.JS.split("async function laPuertaSeAbre")[1][:600]
        assert "r.status === 403" in bloque
        assert "throw" in bloque

    def test_el_selector_de_cuentas_no_filtra_por_dominio(self):
        assert "setCustomParameters" not in self.JS

    def test_la_credencial_rechazada_cierra_la_sesion_y_lo_dice_en_llano(self):
        bloque = self.CODIGO.split(
            "if (!(await laPuertaSeAbre(credencial)))")[1][:400]
        assert "auth.signOut()" in bloque
        assert "PIDE_EL_ACCESO" in bloque
        assert "Pide el acceso a quien te invitó." in self.CODIGO

    def test_el_403_con_la_sesion_viva_ofrece_cerrar_sesion_y_no_nombra_roles(self):
        """El 403 llega por la vía silenciosa: el gate dice qué pasó en
        llano y trae «Cerrar sesión». Sin rutas, roles ni nombres de código."""
        usos = self.CODIGO.split("TEXTO_SIN_ACCESO_EN_SESION, true")
        assert len(usos) == 2, "el 403 de `pedir` debe abrir el gate con cierre"
        assert '"Cerrar sesión"' in self.CODIGO
        texto = self.CODIGO.split("const PIDE_EL_ACCESO")[1].split("async function entrar")[0].lower()
        for jerga in ("rol", "panel`", "admin", "firestore", "segunlaia", "403", "/api"):
            assert jerga not in texto, jerga

    def test_y_no_se_pide_un_dato_con_una_credencial_rechazada(self):
        bloque = self.CODIGO.split("signInWithPopup(proveedor)")[1].split(
            "} catch (e) {")[0]
        assert bloque.index("laPuertaSeAbre(") < bloque.index("TOKEN =")


# ── 8 · De dónde salen los roles del panel ────────────────────────────────


class TestElModuloComun:
    RAIZ = Path(__file__).resolve().parents[3]

    def _importados(self, archivo: Path) -> list[str]:
        import ast

        nombres: list[str] = []
        for nodo in ast.walk(ast.parse(archivo.read_text(encoding="utf-8"))):
            if isinstance(nodo, ast.ImportFrom) and nodo.module:
                nombres.append(nodo.module)
            elif isinstance(nodo, ast.Import):
                nombres.extend(a.name for a in nodo.names)
        return nombres

    def test_el_panel_importa_los_roles_de_segunlaia_api_roles(self):
        """Contrato C14: el panel no importa nada del back-office. Si un
        día importara `segunlaia.api.backoffice.roles` (que hoy es un alias),
        mover o borrar ese alias le quitaría la puerta al panel sin que nada
        del back-office se pusiera rojo.

        Mutante: cambiar el import de `panel/app.py` al del back-office."""
        panel = self.RAIZ / "segunlaia/api/panel"
        del_backoffice = {
            str(a.relative_to(self.RAIZ)): m
            for a in panel.rglob("*.py")
            for m in self._importados(a) if "backoffice" in m}
        assert del_backoffice == {}, del_backoffice
        assert "segunlaia.api.roles" in self._importados(panel / "app.py")
        assert "segunlaia.api.roles" in self._importados(panel / "__main__.py")


