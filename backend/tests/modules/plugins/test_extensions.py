import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from celery import Celery
from fastapi import APIRouter, Depends, FastAPI
from httpx2 import ASGITransport, AsyncClient

from app.modules.auth.dependencies import get_current_user
from app.modules.plugins.examples.activity_bridge import ActivityBridge
from app.modules.plugins.router import get_manager, register_plugin_routes
from app.modules.plugins.tasks import register_tasks
from app.modules.rbac.dependencies import (
    get_current_permission_keys,
    require_permission,
)
from tests.modules.plugins.helpers import package


@pytest.mark.anyio
async def test_example_public_permission_and_lifecycle():
    app = FastAPI()
    router = APIRouter()
    endpoints = APIRouter(routes=list(ActivityBridge.router.routes))

    @endpoints.get("/other", dependencies=[Depends(require_permission("users:read"))])
    async def other():
        return {"ok": True}

    @endpoints.get("/authenticated", dependencies=[Depends(get_current_user)])
    async def authenticated():
        return {"ok": True}

    @endpoints.get("/default")
    async def default():
        return {"ok": True}

    class Example(ActivityBridge):
        router = endpoints
        manifest = ActivityBridge.manifest.model_copy(
            update={"permission": "unrelated:right"}
        )

    register_plugin_routes(router, (Example,))
    app.include_router(router)
    manager = SimpleNamespace(
        inspect=AsyncMock(return_value=SimpleNamespace(enabled=True, status="running"))
    )
    app.dependency_overrides[get_manager] = lambda: manager
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        prefix = "/plugin-api/activity_bridge"
        assert (await client.get("/integrations/activity/info")).status_code == 200
        # Override the DB dependency: anonymous authentication must still reject access.
        from app.core.dependencies import get_session

        app.dependency_overrides[get_session] = lambda: None
        assert (await client.get("/activity/events")).status_code == 401
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
            is_superuser=False
        )
        app.dependency_overrides[get_current_permission_keys] = lambda: frozenset()
        assert (await client.get("/activity/events")).status_code == 403
        app.dependency_overrides[get_current_permission_keys] = lambda: frozenset(
            {"apps:read"}
        )
        response = await client.get("/activity/events")
        assert response.status_code == 200
        assert "apps.created" in response.json()["events"]
        assert (await client.get(prefix + "/other")).status_code == 403
        assert (await client.get(prefix + "/authenticated")).status_code == 200
        assert (await client.get(prefix + "/default")).status_code == 403
        app.dependency_overrides[get_current_permission_keys] = lambda: frozenset(
            {"users:read"}
        )
        assert (await client.get(prefix + "/other")).status_code == 200
        assert (await client.get("/activity/events")).status_code == 403
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
            is_superuser=True
        )
        assert (await client.get(prefix + "/default")).status_code == 200
        manager.inspect.return_value = SimpleNamespace(enabled=False, status="disabled")
        for path in ("/integrations/activity/info", "/activity/events"):
            assert (await client.get(path)).status_code == 409


def test_discovers_builtin_and_user_tasks_without_plugin_start(tmp_path):
    files = package()
    files["__init__.py"] = (
        files["__init__.py"]
        .replace(
            "class Plugin(Base):",
            "def echo(value): return value\nclass Plugin(Base):\n    tasks = (echo,)",
        )
        .replace(
            "async def start(self, context, config): pass",
            "async def start(self, context, config): raise AssertionError('API lifecycle called')",
        )
    )
    folder = tmp_path / "dynamic"
    folder.mkdir()
    for name, content in files.items():
        (folder / name).write_text(content)
    with Celery("plugin-test", broker="memory://", set_as_current=False) as app:
        register_tasks(app, tmp_path)
        result = app.tasks["plugin.activity_bridge.summarize_activity"].apply(
            args=[["apps.created", "apps.created"]], throw=True
        )
        assert result.result == {"apps.created": 2}
        assert (
            app.tasks["plugin.dynamic.echo"].apply(args=["hello"], throw=True).result
            == "hello"
        )
        with pytest.raises(ValueError, match="Duplicate plugin task"):
            register_tasks(app, tmp_path)


def test_invalid_package_fails_registration(tmp_path):
    folder = tmp_path / "invalid"
    folder.mkdir()
    (folder / "plugin.json").write_text(json.dumps({}))
    with Celery("invalid-plugin-test", set_as_current=False) as app:
        with pytest.raises(ValueError, match="Invalid plugin packages"):
            register_tasks(app, tmp_path)


@pytest.mark.parametrize(
    "prefix", ["relative", "/trailing/", "/../bad", "/a//b", "/{id}", "/bad?query"]
)
def test_invalid_route_prefix(prefix):
    from app.modules.plugins.base import route_prefix

    with pytest.raises(ValueError, match="Route prefix"):
        route_prefix(prefix)


def test_empty_route_prefix_keeps_endpoint_path():
    from app.modules.plugins.base import route_prefix

    def endpoint():
        pass

    assert route_prefix("")(endpoint).__plugin_prefix__ == ""
