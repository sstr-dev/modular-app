"""HTTP authentication, administration and default-deny ASGI enforcement."""

from dataclasses import asdict
from typing import Annotated, Any
from urllib.parse import urlencode, urlsplit

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from starlette.requests import HTTPConnection
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config.settings import Settings
from app.core.auth.models import Credential, Role, User, UserRole
from app.core.auth.policy import permission_for_scope
from app.core.auth.service import AuthError, AuthService, Principal
from app.core.lifecycle.container import get_container

Username = Annotated[str, Field(min_length=1, max_length=100, pattern=r"^[a-z0-9_.@-]+$")]
Password = Annotated[str, Field(min_length=12, max_length=128)]
RoleKey = Annotated[str, Field(min_length=1, max_length=80, pattern=r"^[a-z0-9_.-]+$")]


class IdentityInput(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)
    username: Username

    @field_validator("username", mode="before")
    @classmethod
    def normalize(cls, value: Any) -> Any:
        return value.strip().lower() if isinstance(value, str) else value


class LoginInput(IdentityInput):
    password: Password = Field(repr=False)


class UserInput(IdentityInput):
    password: Password | None = Field(default=None, repr=False)
    display_name: str = Field(min_length=1, max_length=100)
    active: bool = True
    roles: list[RoleKey] = Field(default_factory=lambda: ["user"], max_length=100)


class RoleInput(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    permissions: list[str] = Field(max_length=500)


class PasswordInput(BaseModel):
    current_password: Password = Field(repr=False)
    password: Password = Field(repr=False)


class KeyInput(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    scopes: list[str] = Field(min_length=1, max_length=500)
    days: int = Field(default=30, ge=1, le=365)


def principal(request: HTTPConnection) -> Principal:
    value = request.scope.get("principal")
    if not isinstance(value, Principal) or value.kind == "guest":
        raise AuthError(401, "Authentication required")
    return value


def service(request: HTTPConnection) -> AuthService:
    return AuthService(get_container(request.app).database)


def same_origin(connection: HTTPConnection, settings: Settings) -> bool:
    origin = connection.headers.get("origin")
    base = urlsplit(str(connection.base_url))
    scheme = {"ws": "http", "wss": "https"}.get(base.scheme, base.scheme)
    expected = settings.auth_origin or f"{scheme}://{base.netloc}"
    return origin is not None and origin == expected


async def authenticated(connection: HTTPConnection) -> Principal | None:
    header = connection.headers.get("authorization", "")
    if "authorization" in connection.headers:
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer":
            return None
        return await service(connection).authenticate(token, "key")
    if "app_session" in connection.cookies:
        return await service(connection).authenticate(connection.cookies["app_session"], "session")
    return await service(connection).guest()


class AuthMiddleware:
    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app, self.settings = app, settings

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket") or not self.settings.auth_enabled:
            await self.app(scope, receive, send)
            return
        if scope["type"] == "websocket":
            connection = HTTPConnection(scope)
            identity = await authenticated(connection)
            if identity is None or (
                (identity.kind != "key" or connection.headers.get("origin"))
                and not same_origin(connection, self.settings)
            ):
                await send({"type": "websocket.close", "code": 1008})
                return
            required = (
                None
                if scope["path"] in ("/ws", "/websocket")
                else permission_for_scope(connection.app.routes, scope)
            )
            if required and not identity.allows(required):
                await send({"type": "websocket.close", "code": 1008})
                return
            scope["principal"] = identity
            await self.app(scope, receive, send)
            return
        original_send = send

        async def private_send(message: Message) -> None:
            if message["type"] == "http.response.start":
                message["headers"] = [
                    (key, value)
                    for key, value in message.get("headers", [])
                    if key.lower() != b"cache-control"
                ] + [
                    (b"cache-control", b"no-store"),
                    (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"same-origin"),
                    (b"x-frame-options", b"SAMEORIGIN"),
                ]
            await original_send(message)

        send = private_send
        request = Request(scope, receive)
        path, method = scope["path"], scope["method"]
        public = path in (
            "/health",
            "/login",
            "/static/js/auth.js",
            "/static/js/csrf.js",
        ) or path.startswith(("/static/css/", "/static/images/"))
        try:
            if path == "/api/v1/auth/login" and method == "POST":
                if not same_origin(request, self.settings):
                    raise AuthError(403, "Same-origin login required")
            elif not public:
                identity = await authenticated(request)
                if identity is None or (
                    identity.kind == "guest"
                    and (path.startswith("/api/v1/auth/") or path == "/account")
                ):
                    if (
                        self.settings.serve_frontend
                        and method == "GET"
                        and "text/html" in request.headers.get("accept", "")
                        and (
                            any(
                                page.path == path
                                for page in getattr(request.app.state, "frontend_pages", ())
                            )
                            or path.startswith("/links/")
                        )
                    ):
                        target = request.url.path
                        if request.url.query:
                            target += f"?{request.url.query}"
                        login_url = "/login?" + urlencode({"next": target})
                        await RedirectResponse(login_url, status_code=303)(scope, receive, send)
                        return
                    raise AuthError(401, "Authentication required")
                if identity.kind == "guest" and method not in ("GET", "HEAD", "OPTIONS"):
                    raise AuthError(403, "Guests have read-only access")
                scope["principal"] = identity
                if identity.kind == "key" and path.startswith("/api/v1/auth/"):
                    raise AuthError(403, "Use a browser session for account management")
                if (
                    identity.kind == "session"
                    and method not in ("GET", "HEAD", "OPTIONS")
                    and not same_origin(request, self.settings)
                ):
                    raise AuthError(403, "Same-origin request required")
                if identity.kind == "session" and method not in ("GET", "HEAD", "OPTIONS"):
                    await service(request).check_csrf(
                        identity, request.headers.get("x-csrf-token", "")
                    )
                required = permission_for_scope(request.app.routes, scope)
                if required:
                    identity.require(required)
            await self.app(scope, receive, send)
        except AuthError as error:
            await JSONResponse({"detail": error.message}, status_code=error.status)(
                scope, receive, send
            )


def create_router(settings: Settings) -> APIRouter:
    router = APIRouter()

    @router.post("/api/v1/auth/login")
    async def login(data: LoginInput, request: Request) -> Response:
        token = await service(request).login(
            data.username,
            data.password,
            settings.auth_session_seconds,
            max_attempts=settings.auth_login_max_attempts,
            lockout_seconds=settings.auth_login_lockout_seconds,
        )
        response = JSONResponse({"ok": True})
        response.set_cookie(
            "app_session",
            token,
            httponly=True,
            secure=settings.auth_cookie_secure,
            samesite="strict",
            max_age=settings.auth_session_seconds,
            path="/",
        )
        return response

    @router.get("/api/v1/auth/csrf")
    async def csrf(request: Request) -> dict[str, str]:
        return {"token": await service(request).csrf_token(principal(request))}

    @router.post("/api/v1/auth/logout")
    async def logout(request: Request) -> Response:
        identity = principal(request)
        await service(request).revoke(identity, identity.credential_id)
        response = JSONResponse({"ok": True})
        response.delete_cookie("app_session", path="/")
        return response

    @router.put("/api/v1/auth/password")
    async def password(data: PasswordInput, request: Request) -> Response:
        await service(request).change_password(
            principal(request), data.current_password, data.password
        )
        response = JSONResponse({"ok": True})
        response.delete_cookie("app_session", path="/")
        return response

    @router.get("/api/v1/auth/me")
    async def me(request: Request) -> dict[str, Any]:
        identity = principal(request)
        async with get_container(request.app).database.transaction() as session:
            user = await session.get(User, identity.user_id)
            has_local_password = bool(user and user.password_hash)
        return {
            **asdict(identity),
            "permissions": sorted(identity.permissions),
            "has_local_password": has_local_password,
        }

    @router.get("/api/v1/auth/permissions")
    async def permissions(request: Request) -> list[str]:
        identity = principal(request)
        catalog = await service(request).permission_catalog(request.app.state.permissions)
        return sorted(p for p in catalog if identity.allows(p))

    @router.get("/api/v1/auth/credentials")
    async def credentials(request: Request) -> list[dict[str, Any]]:
        identity = principal(request)
        async with get_container(request.app).database.transaction() as session:
            rows = (
                await session.scalars(
                    select(Credential).where(Credential.user_id == identity.user_id)
                )
            ).all()
            return [
                {
                    "id": row.id,
                    "name": row.name,
                    "kind": row.kind,
                    "scopes": row.scopes,
                    "expires_at": row.expires_at,
                    "current": row.id == identity.credential_id,
                }
                for row in rows
            ]

    @router.post("/api/v1/auth/keys", status_code=201)
    async def key(data: KeyInput, request: Request) -> dict[str, str]:
        token = await service(request).issue_key(
            principal(request),
            data.name,
            data.scopes,
            data.days * 86400,
            await service(request).permission_catalog(request.app.state.permissions),
        )
        return {"token": token}

    @router.delete("/api/v1/auth/credentials/{credential_id}", status_code=204)
    async def revoke(credential_id: str, request: Request) -> Response:
        await service(request).revoke(principal(request), credential_id)
        return Response(status_code=204)

    @router.get("/api/v1/auth/admin/users")
    async def users(request: Request) -> list[dict[str, Any]]:
        async with get_container(request.app).database.transaction() as session:
            assignments = (await session.execute(select(UserRole))).scalars().all()
            return [
                {
                    "id": user.id,
                    "username": user.username,
                    "display_name": user.display_name,
                    "active": user.active,
                    "has_local_password": bool(user.password_hash),
                    "roles": [role.role_key for role in assignments if role.user_id == user.id],
                }
                for user in (await session.scalars(select(User).order_by(User.username))).all()
            ]

    @router.post("/api/v1/auth/admin/users", status_code=201)
    async def create_user(data: UserInput, request: Request) -> dict[str, str]:
        return {"id": await service(request).save_user(None, **data.model_dump())}

    @router.put("/api/v1/auth/admin/users/{user_id}")
    async def update_user(user_id: str, data: UserInput, request: Request) -> dict[str, str]:
        return {"id": await service(request).save_user(user_id, **data.model_dump())}

    @router.get("/api/v1/auth/admin/roles")
    async def roles(request: Request) -> list[dict[str, Any]]:
        async with get_container(request.app).database.transaction() as session:
            return [
                {"key": role.key, "name": role.name, "permissions": role.permissions}
                for role in (await session.scalars(select(Role).order_by(Role.key))).all()
            ]

    @router.put("/api/v1/auth/admin/roles/{key}")
    async def save_role(key: RoleKey, data: RoleInput, request: Request) -> dict[str, bool]:
        await service(request).save_role(
            key, data.name, data.permissions, request.app.state.permissions
        )
        return {"ok": True}

    @router.delete("/api/v1/auth/admin/roles/{key}", status_code=204)
    async def delete_role(key: str, request: Request) -> Response:
        await service(request).delete_role(key)
        return Response(status_code=204)

    return router
