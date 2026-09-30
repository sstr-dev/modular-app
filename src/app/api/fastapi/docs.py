"""Document middleware authentication and enable session writes in Swagger UI."""

from html import escape
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import FileResponse, HTMLResponse


def configure_auth_docs(application: FastAPI) -> None:
    original_openapi = application.openapi

    def openapi() -> dict[str, Any]:
        schema = original_openapi()
        schema.setdefault("components", {}).setdefault("securitySchemes", {}).update({
            "BearerAuth": {
                "type": "http", "scheme": "bearer",
                "description": "API key created on the Account page. Enter only the token.",
            },
            "SessionAuth": {
                "type": "apiKey", "in": "cookie", "name": "app_session",
                "description": (
                    "Sign in at /login or POST /api/v1/auth/login. The browser sends the "
                    "HttpOnly cookie automatically; do not enter it in Authorize. Writes "
                    "require the same Origin and X-CSRF-Token from GET /api/v1/auth/csrf. "
                    "Swagger UI supplies this token automatically."
                ),
            },
        })
        schema["info"]["description"] = (
            "Documentation access requires auth:manage. Sign in at /login first when the "
            "frontend is enabled. API-only clients can log in with the configured Origin "
            "and retain the session cookie. Use Authorize to test API keys; account and "
            "authentication endpoints require a browser session. API keys need no CSRF "
            "token and remain limited by their scopes and current role permissions. "
            "OIDC sign-in is not implemented."
        )
        for path, operations in schema["paths"].items():
            for method, operation in operations.items():
                if method not in {"get", "post", "put", "patch", "delete", "head", "options"}:
                    continue
                if path == "/health" or (path == "/api/v1/auth/login" and method == "post"):
                    operation["security"] = []
                    if path.endswith("/login"):
                        operation["description"] = (
                            "Local username/password sign-in. Requires a matching Origin "
                            "header and sets an HttpOnly session cookie. Clear BearerAuth "
                            "in Authorize before calling other account endpoints."
                        )
                    continue
                security = [{"SessionAuth": []}]
                if not path.startswith("/api/v1/auth/"):
                    security.append({"BearerAuth": []})
                operation.setdefault("security", security)
                responses = operation.setdefault("responses", {})
                responses.setdefault("401", {"description": "Authentication required or expired"})
                responses.setdefault("403", {"description": "Permission or CSRF check failed"})
        return schema

    application.openapi = openapi
    csrf_path = Path(__file__).resolve().parents[2] / "frontend/static/js/csrf.js"

    @application.get("/docs/csrf.js", include_in_schema=False)
    async def csrf_script() -> FileResponse:
        return FileResponse(
            csrf_path,
            media_type="text/javascript",
        )

    @application.get("/docs", include_in_schema=False)
    async def swagger(request: Request) -> HTMLResponse:
        root = request.scope.get("root_path", "").rstrip("/")
        page = get_swagger_ui_html(openapi_url=f"{root}/openapi.json", title="Modular App API")
        return HTMLResponse(page.body.decode().replace(
            "<head>", f'<head><script src="{escape(root, quote=True)}/docs/csrf.js"></script>', 1
        ))
