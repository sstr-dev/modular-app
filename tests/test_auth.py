"""Exercise authentication across HTTP, RPC, events and administrative changes."""

import time
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from conftest import RecordingDispatcher
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from starlette.websockets import WebSocketDisconnect

from app.api.fastapi.factory import create_app
from app.config.settings import Settings
from app.core.auth.models import AuthControl, Credential, User
from app.core.auth.service import AuthService
from app.modules.registry import registered_metadata

PASSWORD = "correct horse battery staple"
ORIGIN = {"Origin": "http://testserver"}


@pytest.fixture
def secured(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        _env_file=None,
        auth_enabled=True,
        auth_cookie_secure=False,
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'auth.db'}",
        events_enabled=False,
        worker_registry_enabled=False,
        task_tracking_backend="database",
        webapps_root=tmp_path / "webapps",
    )
    app = create_app(settings, RecordingDispatcher())
    with TestClient(app) as client:

        async def prepare() -> None:
            database = app.state.container.database
            async with database.engine.begin() as connection:
                await connection.run_sync(registered_metadata(settings).create_all)
            async with database.transaction() as session:
                session.add(AuthControl(id=1, version=0))
            await AuthService(database).bootstrap("admin", PASSWORD)

        client.portal.call(prepare)
        yield client


def login(client: TestClient, username: str = "admin") -> None:
    response = client.post(
        "/api/v1/auth/login", headers=ORIGIN, json={"username": username, "password": PASSWORD}
    )
    assert response.status_code == 200, response.text
    assert "HttpOnly" in response.headers["set-cookie"]
    assert response.headers["cache-control"] == "no-store"
    client.headers["X-CSRF-Token"] = client.get("/api/v1/auth/csrf").json()["token"]


def role(client: TestClient, permissions: list[str], key: str = "reader") -> None:
    client.headers["X-CSRF-Token"] = client.get("/api/v1/auth/csrf").json()["token"]
    response = client.put(
        f"/api/v1/auth/admin/roles/{key}",
        headers=ORIGIN,
        json={"name": key.title(), "permissions": permissions},
    )
    assert response.status_code == 200, response.text


def user(client: TestClient, roles: list[str], username: str = "reader") -> str:
    response = client.post(
        "/api/v1/auth/admin/users",
        headers=ORIGIN,
        json={
            "username": username,
            "password": PASSWORD,
            "display_name": username,
            "roles": roles,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_swagger_authentication(secured: TestClient) -> None:
    assert secured.get("/docs").status_code == 401
    login(secured)
    page = secured.get("/docs")
    assert page.status_code == 200
    assert '/docs/csrf.js' in page.text
    assert page.text.index('/docs/csrf.js') < page.text.index('SwaggerUIBundle')
    script = secured.get("/docs/csrf.js")
    assert script.status_code == 200
    assert 'X-CSRF-Token' in script.text
    schema = secured.get("/openapi.json").json()
    schemes = schema["components"]["securitySchemes"]
    assert schemes["BearerAuth"]["scheme"] == "bearer"
    assert schemes["SessionAuth"]["name"] == "app_session"
    paths = schema["paths"]
    assert paths["/health"]["get"]["security"] == []
    assert paths["/api/v1/auth/login"]["post"]["security"] == []
    assert paths["/api/v1/auth/keys"]["post"]["security"] == [{"SessionAuth": []}]
    assert paths["/api/v1/notes"]["get"]["security"] == [
        {"SessionAuth": []}, {"BearerAuth": []},
    ]
    assert secured.get("/openapi.json").json() == schema
    token = secured.post(
        "/api/v1/auth/keys", headers=ORIGIN,
        json={"name": "Swagger", "scopes": ["module:notes:read"]},
    ).json()["token"]
    assert secured.get(
        "/api/v1/notes", headers={"Authorization": f"Bearer {token}"},
    ).status_code == 200


def test_login_csrf_logout_and_closed_defaults(secured: TestClient) -> None:
    assert 'id="user-menu"' not in secured.get("/login").text
    assert secured.get("/health").status_code == 200
    assert secured.get("/api/v1/notes").status_code == 401
    for path in ("/api/v1/notes", "/api/v1/auth/me", "/openapi.json"):
        response = secured.get(path, headers={"Accept": "text/html"}, follow_redirects=False)
        assert response.status_code == 401
        assert response.json() == {"detail": "Authentication required"}
        assert "location" not in response.headers
    assert (
        secured.get("/notes", headers={"Accept": "text/html"}, follow_redirects=False).headers[
            "location"
        ]
        == "/login?next=%2Fnotes"
    )
    assert (
        secured.post(
            "/api/v1/auth/login",
            json={
                "username": "admin",
                "password": PASSWORD,
            },
        ).status_code
        == 403
    )
    login(secured)
    assert secured.get("/settings/access").status_code == 200
    assert secured.get("/account").status_code == 200
    assert 'id="user-menu"' in secured.get("/").text
    assert 'id="navbar-logout"' in secured.get("/").text
    assert secured.get("/api/v1/auth/me").json()["roles"] == ["admin"]
    assert secured.post("/api/v1/auth/logout").status_code == 403
    token = secured.cookies.get("app_session")
    assert secured.post("/api/v1/auth/logout", headers=ORIGIN).status_code == 200
    secured.cookies.set("app_session", token)
    assert secured.get("/api/v1/auth/me").status_code == 401


def test_roles_protect_read_write_datastore_and_navigation(secured: TestClient) -> None:
    login(secured)
    role(secured, ["module:notes:read"])
    user(secured, ["reader"])
    login(secured, "reader")
    assert secured.get("/api/v1/notes").status_code == 200
    page = secured.get("/notes")
    assert page.status_code == 200
    assert "/settings/access" not in page.text
    assert secured.get("/static/js/auth.js").status_code == 200
    assert secured.get("/static/js/app.js").status_code == 200
    for path in (
        "/api/v1/tasks",
        "/api/v1/datastore/list",
        "/api/v1/auth/admin/users",
        "/api/v1/menu",
        "/legacy/",
        "/docs",
    ):
        assert secured.get(path).status_code == 403, path
    assert (
        secured.post(
            "/api/v1/notes", headers=ORIGIN, json={"title": "Denied", "content": ""}
        ).status_code
        == 403
    )
    assert secured.get("/api/v1/auth/permissions").json() == ["module:notes:read"]


def test_last_admin_and_role_integrity(secured: TestClient) -> None:
    login(secured)
    admin = secured.get("/api/v1/auth/admin/users").json()[0]
    for changes in ({"active": False}, {"roles": []}):
        assert (
            secured.put(
                f"/api/v1/auth/admin/users/{admin['id']}", headers=ORIGIN, json={**admin, **changes}
            ).status_code
            == 409
        )
    assert secured.delete("/api/v1/auth/admin/roles/admin", headers=ORIGIN).status_code == 409
    assert (
        secured.put(
            "/api/v1/auth/admin/roles/fake",
            headers=ORIGIN,
            json={"name": "fake", "permissions": ["invalid permission"]},
        ).status_code
        == 422
    )
    role(secured, ["module:notes:read"])
    user(secured, ["reader"])
    assert secured.delete("/api/v1/auth/admin/roles/reader", headers=ORIGIN).status_code == 409
    assert (
        secured.post(
            "/api/v1/auth/admin/users",
            headers=ORIGIN,
            json={
                "username": "reader",
                "display_name": "duplicate",
                "password": PASSWORD,
            },
        ).status_code
        == 409
    )


def test_keys_intersect_live_roles_expire_and_cannot_mint_credentials(secured: TestClient) -> None:
    login(secured)
    role(secured, ["module:notes:read", "module:notes:write"])
    user(secured, ["reader"])
    admin_cookie = secured.cookies.get("app_session")
    login(secured, "reader")
    assert (
        secured.post(
            "/api/v1/auth/keys",
            headers=ORIGIN,
            json={
                "name": "Escalation",
                "scopes": ["auth:manage"],
            },
        ).status_code
        == 403
    )
    token = secured.post(
        "/api/v1/auth/keys",
        headers=ORIGIN,
        json={
            "name": "Automation",
            "scopes": ["module:notes:read"],
        },
    ).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    assert secured.get("/api/v1/notes", headers=headers).status_code == 200
    assert secured.post("/api/v1/notes", headers=headers, json={}).status_code == 403
    assert secured.get("/api/v1/auth/credentials", headers=headers).status_code == 403
    secured.cookies.clear()
    secured.cookies.set("app_session", admin_cookie)
    role(secured, [])
    assert secured.get("/api/v1/notes", headers=headers).status_code == 403
    role(secured, ["module:notes:read"])
    assert secured.get("/api/v1/notes", headers=headers).status_code == 200

    async def expire() -> None:
        async with secured.app.state.container.database.transaction() as session:
            await session.execute(
                update(Credential)
                .where(Credential.kind == "key")
                .values(expires_at=int(time.time()) - 1)
            )

    secured.portal.call(expire)
    assert secured.get("/api/v1/notes", headers=headers).status_code == 401


def test_password_change_revokes_all_credentials(secured: TestClient) -> None:
    login(secured)
    cookie = secured.cookies.get("app_session")
    key = secured.post(
        "/api/v1/auth/keys",
        headers=ORIGIN,
        json={
            "name": "Automation",
            "scopes": ["module:notes:read"],
        },
    ).json()["token"]
    response = secured.put(
        "/api/v1/auth/password",
        headers=ORIGIN,
        json={
            "current_password": PASSWORD,
            "password": "another sufficiently long password",
        },
    )
    assert response.status_code == 200
    secured.cookies.set("app_session", cookie)
    assert secured.get("/api/v1/auth/me").status_code == 401
    assert (
        secured.get("/api/v1/notes", headers={"Authorization": f"Bearer {key}"}).status_code == 401
    )


def test_lockout_persists(secured: TestClient) -> None:
    for _ in range(5):
        assert (
            secured.post(
                "/api/v1/auth/login",
                headers=ORIGIN,
                json={
                    "username": "admin",
                    "password": "incorrect password",
                },
            ).status_code
            == 401
        )
    assert (
        secured.post(
            "/api/v1/auth/login",
            headers=ORIGIN,
            json={
                "username": "admin",
                "password": PASSWORD,
            },
        ).status_code
        == 429
    )

    async def check() -> None:
        async with secured.app.state.container.database.transaction() as session:
            admin = await session.scalar(select(User).where(User.username == "admin"))
            assert admin.locked_until > int(time.time())

    secured.portal.call(check)


def test_websocket_handshake_rpc_permissions_and_revocation(secured: TestClient) -> None:
    with pytest.raises(WebSocketDisconnect), secured.websocket_connect("/websocket"):
        pass
    login(secured)
    role(secured, ["module:tasks:read"])
    user(secured, ["reader"])
    login(secured, "reader")
    with (
        pytest.raises(WebSocketDisconnect),
        secured.websocket_connect("/websocket", headers={"Origin": "https://evil.example"}),
    ):
        pass
    with secured.websocket_connect("/websocket", headers=ORIGIN) as ws:
        ws.send_json({"jsonrpc": "2.0", "id": 1, "method": "rpc.discover"})
        methods = ws.receive_json()["result"]["methods"]
        assert methods
        assert all(item["http_method"] == "GET" for item in methods)
        ws.send_json({"jsonrpc": "2.0", "id": 2, "method": "tasks.list"})
        assert "result" in ws.receive_json()
        write = next(
            name for name, route in secured.app.state.rpc.methods.items() if "POST" in route.methods
        )
        ws.send_json({"jsonrpc": "2.0", "id": 3, "method": write})
        assert ws.receive_json()["error"]["code"] == -32003
        assert secured.post("/api/v1/auth/logout", headers=ORIGIN).status_code == 200
        ws.send_json({"jsonrpc": "2.0", "id": 4, "method": "rpc.discover"})
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()


def test_live_events_follow_role_changes_and_account_disable(secured: TestClient) -> None:
    from uuid import uuid4

    from app.core.events.bus import TaskChanged
    from app.modules.tasks.domain import TaskStatus

    login(secured)
    admin_cookie = secured.cookies.get("app_session")
    role(secured, ["module:notes:read"])
    user_id = user(secured, ["reader"])
    login(secured, "reader")
    event = TaskChanged(task_id=uuid4(), status=TaskStatus.SUCCESS)
    with secured.websocket_connect("/ws", headers=ORIGIN) as ws:
        secured.portal.call(secured.app.state.container.events.publish, event)
        ws.send_json({"type": "ping"})
        assert ws.receive_json()["type"] == "pong"  # No task event was queued.
        secured.cookies.clear()
        secured.cookies.set("app_session", admin_cookie)
        role(secured, ["module:notes:read", "module:tasks:read"])
        secured.portal.call(secured.app.state.container.events.publish, event)
        assert ws.receive_json()["type"] == "event"
        response = secured.put(
            f"/api/v1/auth/admin/users/{user_id}",
            headers=ORIGIN,
            json={
                "username": "reader",
                "display_name": "Reader",
                "active": False,
                "roles": ["reader"],
            },
        )
        assert response.status_code == 200
        secured.portal.call(secured.app.state.container.events.publish, event)
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()


def test_credentials_are_owned_and_sessions_expire(secured: TestClient) -> None:
    login(secured)
    admin_id = secured.get("/api/v1/auth/me").json()["credential_id"]
    user(secured, [])
    login(secured, "reader")
    assert secured.delete(f"/api/v1/auth/credentials/{admin_id}", headers=ORIGIN).status_code == 404
    assert all(item["id"] != admin_id for item in secured.get("/api/v1/auth/credentials").json())

    async def expire() -> None:
        async with secured.app.state.container.database.transaction() as session:
            await session.execute(update(Credential).values(expires_at=1))

    secured.portal.call(expire)
    assert secured.get("/account").status_code == 401


def test_standalone_flask_requires_authenticated_gateway() -> None:
    from app.flask_app.factory import create_flask_app

    app = create_flask_app(Settings(_env_file=None, auth_enabled=True))
    client = app.test_client()
    assert client.get("/health").status_code == 200
    assert client.get("/").status_code == 403


def test_external_module_automatically_gets_permissions(tmp_path: Path, monkeypatch) -> None:
    import sys
    import types

    from fastapi import APIRouter

    from app.core.auth.policy import permission_for_scope
    from app.modules.registry import Module

    router = APIRouter(prefix="/extension")

    @router.get("/read")
    def read() -> dict[str, bool]:
        return {"ok": True}

    @router.post("/write", openapi_extra={"x-permission": "extension:operate"})
    def write() -> dict[str, bool]:
        return {"ok": True}

    extension = types.ModuleType("auth_extension")
    extension.create_module = lambda role: Module(name="extension", router=router)
    monkeypatch.setitem(sys.modules, "auth_extension", extension)
    app = create_app(
        Settings(
            _env_file=None,
            modules=("auth_extension",),
            auth_enabled=True,
            serve_frontend=False,
            mount_flask=False,
        )
    )
    assert (
        permission_for_scope(
            app.routes,
            {
                "type": "http",
                "path": "/extension/read",
                "method": "GET",
                "root_path": "",
            },
        )
        == "module:extension:read"
    )
    assert (
        permission_for_scope(
            app.routes,
            {
                "type": "http",
                "path": "/extension/write",
                "method": "POST",
                "root_path": "",
            },
        )
        == "extension:operate"
    )
    assert "extension:operate" in app.state.permissions


def test_default_roles_and_default_user_assignment(secured: TestClient) -> None:
    login(secured)
    roles = {item["key"]: item for item in secured.get("/api/v1/auth/admin/roles").json()}
    assert set(roles) == {"guest", "user", "admin", "api"}
    assert roles["api"]["permissions"] == []
    assert roles["guest"]["permissions"] == []
    assert roles["admin"]["permissions"] == ["*"]
    assert "module:notes:write" in roles["user"]["permissions"]
    response = secured.post("/api/v1/auth/admin/users", headers=ORIGIN, json={
        "username": "ordinary", "display_name": "Ordinary user", "password": PASSWORD,
    })
    assert response.status_code == 201
    users = secured.get("/api/v1/auth/admin/users").json()
    assert next(item for item in users if item["username"] == "ordinary")["roles"] == ["user"]
    for key in ("guest", "user", "admin", "api"):
        assert secured.delete(f"/api/v1/auth/admin/roles/{key}", headers=ORIGIN).status_code == 409
    assert secured.post("/api/v1/auth/admin/users", headers=ORIGIN, json={
        "username": "invalid", "display_name": "Invalid", "password": PASSWORD, "roles": ["guest"],
    }).status_code == 422
    login(secured, "ordinary")
    assert secured.get("/api/v1/notes").status_code == 200
    assert secured.get("/api/v1/auth/admin/users").status_code == 403


def test_guest_http_rpc_events_and_invalid_credentials(secured: TestClient) -> None:
    from uuid import uuid4

    from app.core.events.bus import TaskChanged
    from app.modules.tasks.domain import TaskStatus

    assert secured.get("/api/v1/notes").status_code == 401
    login(secured)
    admin_cookie = secured.cookies.get("app_session")
    assert secured.put("/api/v1/auth/admin/roles/guest", headers=ORIGIN, json={
        "name": "Guests", "permissions": ["module:notes:write"],
    }).status_code == 422
    role(secured, ["module:notes:read", "module:tasks:read"], "guest")
    secured.cookies.clear()
    assert secured.get("/api/v1/notes").status_code == 200
    assert secured.get("/notes").status_code == 200
    assert secured.get("/api/v1/auth/me").status_code == 401
    assert secured.get("/account").status_code == 401
    assert secured.get("/api/v1/auth/admin/users").status_code == 401
    assert secured.post("/api/v1/notes", headers=ORIGIN, json={}).status_code == 403
    assert secured.get("/api/v1/datastore/list").status_code == 403
    assert secured.get(
        "/api/v1/notes", headers={"Authorization": "Bearer invalid"}
    ).status_code == 401
    secured.cookies.set("app_session", "invalid")
    assert secured.get("/api/v1/notes").status_code == 401
    secured.cookies.clear()
    with pytest.raises(WebSocketDisconnect), secured.websocket_connect("/ws"):
        pass
    with secured.websocket_connect("/websocket", headers=ORIGIN) as ws:
        ws.send_json({"jsonrpc": "2.0", "id": 1, "method": "tasks.list"})
        assert "result" in ws.receive_json()
        write = next(name for name, route in secured.app.state.rpc.methods.items()
                     if "POST" in route.methods)
        ws.send_json({"jsonrpc": "2.0", "id": 2, "method": write})
        assert ws.receive_json()["error"]["code"] == -32003
        secured.portal.call(secured.app.state.container.events.publish,
                           TaskChanged(task_id=uuid4(), status=TaskStatus.SUCCESS))
        assert ws.receive_json()["method"] == "notify_task_changed"
        secured.cookies.set("app_session", admin_cookie)
        role(secured, [], "guest")
        ws.send_json({"jsonrpc": "2.0", "id": 3, "method": "tasks.list"})
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()
    secured.cookies.clear()
    assert secured.get("/api/v1/notes").status_code == 401


def test_env_bootstrap_configuration_and_secret_redaction(monkeypatch, tmp_path) -> None:
    from pydantic import ValidationError

    from app.core.auth.bootstrap import read_password

    monkeypatch.setenv("ADMIN_USERNAME", " ADMIN ")
    monkeypatch.setenv("ADMIN_PASSWORD", PASSWORD)
    settings = Settings(_env_file=None)
    assert settings.admin_username == "admin"
    assert read_password(settings) == PASSWORD
    assert PASSWORD not in repr(settings)
    assert PASSWORD not in settings.model_dump_json()
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None, admin_password_file=tmp_path / "secret")
    assert PASSWORD not in str(error.value)
    monkeypatch.delenv("ADMIN_PASSWORD")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)
    secret = tmp_path / "secret"
    secret.write_text(PASSWORD + "\n")
    settings = Settings(_env_file=None, admin_password_file=secret)
    assert read_password(settings) == PASSWORD
    secret.write_text("too short")
    from app.core.auth.service import AuthError

    with pytest.raises(AuthError, match="12 to 128"):
        read_password(settings)


async def test_env_bootstrap_concurrent_and_preserves_accounts(database, tmp_path) -> None:
    import asyncio

    from app.core.auth.bootstrap import bootstrap_from_env
    from app.core.auth.models import UserRole

    async with database.transaction() as session:
        session.add(AuthControl(id=1, version=0))
    settings = Settings(_env_file=None, admin_username="initial", admin_password=PASSWORD,
                        admin_display_name="Initial Administrator")
    results = await asyncio.gather(bootstrap_from_env(database, settings),
                                   bootstrap_from_env(database, settings))
    assert sorted(results) == [False, True]
    async with database.transaction() as session:
        account = (await session.scalars(select(User))).one()
        original_hash = account.password_hash
        assert account.display_name == "Initial Administrator"
        assert (await session.scalars(select(UserRole.role_key))).all() == ["admin"]
        account.active = False
    changed = Settings(_env_file=None, admin_username="different",
                       admin_password_file=tmp_path / "removed-secret")
    assert await bootstrap_from_env(database, changed) is False
    async with database.transaction() as session:
        account = (await session.scalars(select(User))).one()
        assert account.username == "initial"
        assert not account.active
        assert account.password_hash == original_hash


def test_env_bootstrap_at_api_startup(tmp_path, monkeypatch) -> None:
    from sqlalchemy import create_engine

    monkeypatch.setenv("ADMIN_USERNAME", "initial")
    monkeypatch.setenv("ADMIN_PASSWORD", PASSWORD)
    settings = Settings(_env_file=None, auth_enabled=True, auth_cookie_secure=False,
                        database_url=f"sqlite+aiosqlite:///{tmp_path / 'startup.db'}",
                        events_enabled=False, worker_registry_enabled=False, modules=(),
                        task_tracking_backend="database", mount_flask=False)
    engine = create_engine(f"sqlite:///{tmp_path / 'startup.db'}")
    try:
        registered_metadata(settings).create_all(engine)
        with engine.begin() as connection:
            connection.execute(AuthControl.__table__.insert().values(id=1, version=0))
    finally:
        engine.dispose()
    with TestClient(create_app(settings, RecordingDispatcher())) as client:
        login(client, "initial")
        assert client.get("/api/v1/auth/me").json()["roles"] == ["admin"]


def test_security_headers_and_configured_login_lockout(secured: TestClient) -> None:
    settings = secured.app.state.container.settings
    settings.auth_login_max_attempts = 1
    settings.auth_login_lockout_seconds = 30
    started = int(time.time())
    response = secured.post("/api/v1/auth/login", headers=ORIGIN, json={
        "username": "admin", "password": "incorrect password",
    })
    assert response.status_code == 401
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "SAMEORIGIN"
    assert response.headers["referrer-policy"] == "same-origin"
    assert secured.post("/api/v1/auth/login", headers=ORIGIN, json={
        "username": "admin", "password": PASSWORD,
    }).status_code == 429
    async def check() -> None:
        async with secured.app.state.container.database.transaction() as session:
            admin = await session.scalar(select(User).where(User.username == "admin"))
            assert started + 30 <= admin.locked_until <= int(time.time()) + 30
    secured.portal.call(check)


def test_csrf_shared_between_instances_and_bound_to_session(secured: TestClient) -> None:
    login(secured)
    cookie = secured.cookies.get("app_session")
    first_token = secured.get("/api/v1/auth/csrf").json()["token"]
    settings = secured.app.state.container.settings
    with TestClient(create_app(settings, RecordingDispatcher())) as second:
        second.cookies.set("app_session", cookie)
        assert second.get("/api/v1/auth/csrf").json()["token"] == first_token
        route = "/api/v1/auth/admin/roles/csrf-test"
        data = {"name": "CSRF test", "permissions": []}
        assert second.put(route, headers=ORIGIN, json=data).status_code == 403
        assert second.put(route, headers={**ORIGIN, "X-CSRF-Token": "invalid"},
                          json=data).status_code == 403
        assert second.put(route, headers={**ORIGIN, "X-CSRF-Token": first_token},
                          json=data).status_code == 200
        assert second.put(route, headers={"Origin": "https://evil.example",
                          "X-CSRF-Token": first_token}, json=data).status_code == 403
        second.cookies.clear()
        login(second)
        assert second.headers["X-CSRF-Token"] != first_token
        assert second.put(route, headers={**ORIGIN, "X-CSRF-Token": first_token},
                          json=data).status_code == 403
        # The load balancer can send logout to either instance.
        second.cookies.clear()
        second.cookies.set("app_session", cookie)
        assert second.post("/api/v1/auth/logout", headers={
            **ORIGIN, "X-CSRF-Token": first_token,
        }).status_code == 200
        assert secured.get("/api/v1/auth/me").status_code == 401


def test_csrf_backfills_existing_sessions_and_bearer_exemption(secured: TestClient) -> None:
    login(secured)
    async def legacy_session() -> None:
        async with secured.app.state.container.database.transaction() as session:
            await session.execute(update(Credential).values(csrf_token=None))
    secured.portal.call(legacy_session)
    token = secured.get("/api/v1/auth/csrf").json()["token"]
    assert token == secured.get("/api/v1/auth/csrf").json()["token"]
    assert len(token) >= 32
    secured.headers["X-CSRF-Token"] = token
    key = secured.post("/api/v1/auth/keys", headers=ORIGIN, json={
        "name": "Write API", "scopes": ["module:notes:write"],
    }).json()["token"]
    secured.headers.pop("X-CSRF-Token")
    response = secured.post("/api/v1/notes", headers={"Authorization": f"Bearer {key}"},
                            json={"title": "Bearer needs no CSRF token", "text": ""})
    assert response.status_code == 201


def test_api_role_custom_permissions_are_enforced_and_scope_keys(secured: TestClient) -> None:
    def export_report() -> dict[str, bool]:
        return {"exported": True}

    secured.app.add_api_route("/api/v1/reports/export", export_report, methods=["POST"],
                             openapi_extra={"x-permission": "reports:export"})
    login(secured)
    admin_cookie = secured.cookies.get("app_session")
    user(secured, ["api"], "automation")
    login(secured, "automation")
    assert secured.post("/api/v1/reports/export", headers=ORIGIN).status_code == 403
    assert "reports:export" not in secured.get("/api/v1/auth/permissions").json()
    secured.cookies.clear()
    secured.cookies.set("app_session", admin_cookie)
    role(secured, ["reports:export"], "api")
    login(secured, "automation")
    assert "reports:export" in secured.get("/api/v1/auth/permissions").json()
    assert secured.post("/api/v1/reports/export", headers=ORIGIN).status_code == 200
    assert secured.post("/api/v1/auth/keys", headers=ORIGIN, json={
        "name": "Too broad", "scopes": ["reports:export", "auth:manage"],
    }).status_code == 403
    token = secured.post("/api/v1/auth/keys", headers=ORIGIN, json={
        "name": "Reports", "scopes": ["reports:export"],
    }).json()["token"]
    bearer = {"Authorization": f"Bearer {token}"}
    assert secured.post("/api/v1/reports/export", headers=bearer).status_code == 200
    assert secured.get("/api/v1/notes", headers=bearer).status_code == 403
    secured.cookies.clear()
    secured.cookies.set("app_session", admin_cookie)
    role(secured, [], "api")
    assert secured.post("/api/v1/reports/export", headers=bearer).status_code == 403
    for permission in ("*", "reports:*", "invalid permission", "x" * 129):
        assert secured.put("/api/v1/auth/admin/roles/api", headers=ORIGIN, json={
            "name": "API users", "permissions": [permission],
        }).status_code == 422


def test_login_redirect_preserves_query(secured: TestClient) -> None:
    response = secured.get(
        "/notes?tag=a%26b&page=2", headers={"Accept": "text/html"}, follow_redirects=False,
    )
    assert response.status_code == 303
    assert parse_qs(urlsplit(response.headers["location"]).query) == {
        "next": ["/notes?tag=a%26b&page=2"],
    }
