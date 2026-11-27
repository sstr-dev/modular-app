"""Expected domain failures and their HTTP translation.

Services raise `DomainError`; one exception handler (registered in
`app.main.create_app`) answers HTTP requests with `{"detail": ...}` and the
error's status, like `HTTPException`. Routers therefore do not catch it. Code
outside requests (background loops, RPC streams) still handles it itself.
"""

import math
from typing import Any

from fastapi import Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class DomainError(Exception):
    def __init__(self, *, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


async def domain_error_handler(_request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, DomainError):  # pragma: no cover - registration guard
        raise exc
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)


def _finite(value: Any) -> Any:
    """Replace non-finite floats (not JSON) by their text, e.g. "inf"."""
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, dict):
        return {key: _finite(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_finite(item) for item in value]
    return value


async def validation_error_handler(_request: Request, exc: Exception) -> JSONResponse:
    """FastAPI's 422 response, also for inputs such as 1e400 (inf), which the
    default handler cannot serialise and turns into a 500."""
    if not isinstance(exc, RequestValidationError):  # pragma: no cover
        raise exc
    return JSONResponse(
        {"detail": _finite(jsonable_encoder(exc.errors()))}, status_code=422
    )
