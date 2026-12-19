"""Las claves de los jueces salen de Secret Manager y, solo si Secret Manager
no las tiene o no está disponible, de la variable de entorno del mismo nombre.

Secret Manager gana: los jobs de captura declaran esas variables, y una clave
vieja en el entorno de un job no debe reemplazar en silencio la vigente.
Quien mide en su propio proyecto sin Secret Manager usa las variables.
"""
from __future__ import annotations

import sys
import types

import pytest
from google.api_core.exceptions import NotFound, PermissionDenied

from scripts import polaridad_piloto


def _secret_manager_falso(monkeypatch, valor="desde-secret-manager", error=None):
    pedidos: list[str] = []

    class _Cliente:
        def access_secret_version(self, request):
            pedidos.append(request["name"])
            if error is not None:
                raise error
            carga = types.SimpleNamespace(data=f"{valor}\n".encode())
            return types.SimpleNamespace(payload=carga)

    modulo = types.ModuleType("google.cloud.secretmanager")
    modulo.SecretManagerServiceClient = _Cliente
    monkeypatch.setitem(sys.modules, "google.cloud.secretmanager", modulo)
    import google.cloud
    monkeypatch.setattr(google.cloud, "secretmanager", modulo, raising=False)
    return pedidos


def test_con_los_dos_gana_secret_manager(monkeypatch):
    pedidos = _secret_manager_falso(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "clave-vieja-del-entorno")
    assert polaridad_piloto.secreto("OPENAI_API_KEY") == "desde-secret-manager"
    assert pedidos == [f"projects/{polaridad_piloto.PROJECT}/secrets/"
                       "OPENAI_API_KEY/versions/latest"]


@pytest.mark.parametrize("error", [NotFound("no hay secreto"),
                                   PermissionDenied("API deshabilitada")])
def test_sin_secret_manager_se_usa_la_variable(monkeypatch, error):
    _secret_manager_falso(monkeypatch, error=error)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "  clave-propia  ")
    assert polaridad_piloto.secreto("ANTHROPIC_API_KEY") == "clave-propia"


def test_sin_secret_manager_ni_variable_falla_con_el_error_original(monkeypatch):
    _secret_manager_falso(monkeypatch, error=NotFound("no hay secreto"))
    monkeypatch.delenv("GOOGLE_AI_API_KEY", raising=False)
    with pytest.raises(NotFound):
        polaridad_piloto.secreto("GOOGLE_AI_API_KEY")


def test_una_variable_vacia_no_cuenta_como_clave(monkeypatch):
    _secret_manager_falso(monkeypatch, error=NotFound("no hay secreto"))
    monkeypatch.setenv("GOOGLE_AI_API_KEY", "   ")
    with pytest.raises(NotFound):
        polaridad_piloto.secreto("GOOGLE_AI_API_KEY")


def test_sin_la_biblioteca_de_secret_manager_se_usa_la_variable(monkeypatch):
    monkeypatch.setitem(sys.modules, "google.cloud.secretmanager", None)
    monkeypatch.setenv("OPENAI_API_KEY", "clave-propia")
    assert polaridad_piloto.secreto("OPENAI_API_KEY") == "clave-propia"
