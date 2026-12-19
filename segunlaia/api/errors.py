"""Envelope de error del contrato C5
y su mapeo HTTP: unauthorized=401, forbidden=403, not_found=404,
invalid_request=422, internal=500."""
from __future__ import annotations

CONTRACT_VERSION = "1.0.0"

_HTTP_BY_CODE = {
    "unauthorized": 401,
    "forbidden": 403,
    "not_found": 404,
    "invalid_request": 422,
    "internal": 500,
}


class ApiError(Exception):
    """Error de negocio con forma C5. El handler del app lo convierte en
    JSONResponse con el envelope del contrato."""

    def __init__(self, code: str, message: str):
        if code not in _HTTP_BY_CODE:
            raise ValueError(f"code de error fuera del contrato C5: {code}")
        super().__init__(message)
        self.code = code
        self.message = message

    @property
    def status_code(self) -> int:
        return _HTTP_BY_CODE[self.code]

    def envelope(self) -> dict:
        return {
            "contract_version": CONTRACT_VERSION,
            "error": {"code": self.code, "message": self.message},
        }
