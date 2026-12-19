"""La guardia de `tests/conftest.py`: lo que no lleva `servicio_real` no puede
pedir credenciales de Google ni conectar fuera de la máquina."""
import socket

import google.auth
import pytest
from google.auth.exceptions import DefaultCredentialsError


def test_sin_marca_las_credenciales_de_google_no_existen():
    with pytest.raises(DefaultCredentialsError):
        google.auth.default()


def test_sin_marca_la_red_externa_se_rechaza_sin_salir_de_la_maquina():
    with socket.socket() as s:
        with pytest.raises(ConnectionRefusedError):
            s.connect(("8.8.8.8", 53))
        with pytest.raises(ConnectionRefusedError):
            s.connect(("bigquery.googleapis.com", 443))


def test_sin_marca_la_maquina_local_sigue_alcanzable():
    with socket.socket() as servidor:
        servidor.bind(("127.0.0.1", 0))
        servidor.listen(1)
        with socket.socket() as cliente:
            cliente.connect(servidor.getsockname())


@pytest.mark.servicio_real
def test_con_marca_la_guardia_no_interviene():
    assert google.auth.default.__module__ == "google.auth._default"
