import pytest
from fastapi import APIRouter

from app.main import app
from app.modules.plugins.router import get_manager, register_plugin_routes

pytestmark = pytest.mark.anyio
BASE = "/api/v1/plugins"


@pytest.fixture
async def plugin_client(client, manager):
    app.dependency_overrides[get_manager] = lambda: manager
    try:
        yield client
    finally:
        app.dependency_overrides.pop(get_manager, None)


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/"),
        ("GET", "/example"),
        ("POST", "/example/start"),
        ("POST", "/example/stop"),
        ("PUT", "/example/config"),
        ("PUT", "/example/navigation"),
    ],
)
async def test_admin_only(plugin_client, normal_user_token_headers, method, path):
    for headers, status in (({}, 401), (normal_user_token_headers, 403)):
        response = await plugin_client.request(
            method, BASE + path, headers=headers, json={"config": {}}
        )
        assert response.status_code == status


async def test_management_api(plugin_client, superuser_token_headers):
    headers = superuser_token_headers
    listing = await plugin_client.get(BASE + "/", headers=headers)
    assert listing.status_code == 200
    assert listing.json()["count"] == 1
    assert listing.json()["data"][0]["status"] == "disabled"
    assert "message" in listing.json()["data"][0]["config_schema"]["properties"]
    response = await plugin_client.put(
        BASE + "/example/config",
        headers=headers,
        json={"config": {"message": "configured"}},
    )
    assert response.status_code == 200
    assert response.json()["config"] == {"message": "configured"}
    response = await plugin_client.post(BASE + "/example/start", headers=headers)
    assert response.status_code == 200 and response.json()["status"] == "running"
    response = await plugin_client.put(
        BASE + "/example/config", headers=headers, json={"config": {"unknown": True}}
    )
    assert response.status_code == 422
    assert (await plugin_client.post(BASE + "/example/stop", headers=headers)).json()[
        "status"
    ] == "disabled"
    assert (
        await plugin_client.get(BASE + "/missing", headers=headers)
    ).status_code == 404


async def test_plugin_routes_are_gated(
    plugin_client,
    manager,
    plugin_type,
    superuser_token_headers,
    normal_user_token_headers,
):
    assert plugin_client is not None
    from fastapi import FastAPI
    from httpx2 import ASGITransport, AsyncClient

    from app.core.dependencies import get_session

    route = APIRouter()

    @route.get("/ping")
    async def ping():
        return {"ok": True}

    plugin_type.router = route
    plugin_app = FastAPI()
    parent = APIRouter()
    register_plugin_routes(parent, (plugin_type,))
    plugin_app.include_router(parent)
    plugin_app.dependency_overrides[get_manager] = lambda: manager
    plugin_app.dependency_overrides[get_session] = app.dependency_overrides[get_session]
    async with AsyncClient(
        transport=ASGITransport(app=plugin_app), base_url="http://test"
    ) as client:
        url = "/plugin-api/example/ping"
        assert (await client.get(url)).status_code == 401
        assert (
            await client.get(url, headers=normal_user_token_headers)
        ).status_code == 403
        assert (
            await client.get(url, headers=superuser_token_headers)
        ).status_code == 409
        await manager.update("example", enabled=True)
        assert (await client.get(url, headers=superuser_token_headers)).json() == {
            "ok": True
        }
        await manager.update("example", enabled=False)
        assert (
            await client.get(url, headers=superuser_token_headers)
        ).status_code == 409


async def test_plugin_navigation_respects_visibility_and_both_permissions(
    plugin_client,
    manager,
    plugin_type,
    db,
    superuser_token_headers,
    normal_user_token_headers,
):
    from sqlmodel import select

    from app.modules.apps.models import ApplicationRecord
    from app.modules.rbac.models import Permission, UserPermission
    from app.modules.users.models import User
    from tests.utils.utils import TEST_USER_EMAIL

    plugin_type.manifest = plugin_type.manifest.model_copy(
        update={"app_id": "sample", "permission": "plugins:example"}
    )
    application = ApplicationRecord(
        id="sample", name="Sample", install_method="external", url="https://example.com"
    )
    db.add(application)
    await db.commit()
    url = "/api/v1/plugin-menu/"
    assert (await plugin_client.get(url)).status_code == 401
    await manager.update("example", enabled=True)
    assert (await plugin_client.get(url, headers=superuser_token_headers)).json() == {
        "data": []
    }
    response = await plugin_client.put(
        BASE + "/example/navigation",
        headers=superuser_token_headers,
        json={"show_in_nav": True},
    )
    assert response.status_code == 200
    expected = {"data": [{"id": "example", "name": "Example", "app_id": "sample"}]}
    assert (
        await plugin_client.get(url, headers=superuser_token_headers)
    ).json() == expected
    user = (await db.exec(select(User).where(User.email == TEST_USER_EMAIL))).one()
    for key in ("apps:read", "apps:launch:sample", "plugins:example"):
        assert (
            await plugin_client.get(url, headers=normal_user_token_headers)
        ).json() == {"data": []}
        permission = Permission(key=key)
        db.add(permission)
        await db.flush()
        db.add(UserPermission(user_id=user.id, permission_id=permission.id))
        await db.commit()
    assert (
        await plugin_client.get(url, headers=normal_user_token_headers)
    ).json() == expected
    application.is_enabled = False
    db.add(application)
    await db.commit()
    assert (await plugin_client.get(url, headers=superuser_token_headers)).json() == {
        "data": []
    }
    application.is_enabled = True
    db.add(application)
    await db.commit()
    await manager.update("example", enabled=False)
    assert (await plugin_client.get(url, headers=superuser_token_headers)).json() == {
        "data": []
    }


async def test_zip_install_api(
    plugin_client, manager, tmp_path, superuser_token_headers, normal_user_token_headers
):
    from tests.modules.plugins.helpers import archive, package

    manager.plugins_dir = tmp_path
    files = {"file": ("plugin.zip", archive(package()), "application/zip")}
    for headers, status in (({}, 401), (normal_user_token_headers, 403)):
        response = await plugin_client.post(
            BASE + "/install", headers=headers, files=files
        )
        assert response.status_code == status
        response = await plugin_client.get(BASE + "/settings", headers=headers)
        assert response.status_code == status
    settings = await plugin_client.get(
        BASE + "/settings", headers=superuser_token_headers
    )
    assert settings.json()["plugins_dir"] == str(tmp_path)
    response = await plugin_client.post(
        BASE + "/install", headers=superuser_token_headers, files=files
    )
    assert response.status_code == 200
    assert any(plugin["id"] == "dynamic" for plugin in response.json()["data"])
    duplicate = await plugin_client.post(
        BASE + "/install", headers=superuser_token_headers, files=files
    )
    assert duplicate.status_code == 409
