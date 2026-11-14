"""Expected domain failures and their HTTP translation.

Services raise `DomainError`; one exception handler (registered in
`app.main.create_app`) answers HTTP requests with `{"detail": ...}` and the
error's status, like `HTTPException`. Routers therefore do not catch it. Code
outside requests (background loops, RPC streams) still handles it itself.
"""

from fastapi import Request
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
