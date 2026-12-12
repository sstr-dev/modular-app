"""Plugin catalogs: the default Forgejo catalog and added ones (Forgejo or URL),
index and install with checksum, against fake servers."""

import hashlib
import json
import uuid

import httpx2 as httpx
import pytest
from pydantic import SecretStr
from sqlmodel import select

from app.core.config import get_app_settings
from app.integrations.forgejo.config import get_settings as forgejo_settings
from app.integrations.forgejo.settings import split_repository_url
from app.modules.audit.models import AuditLog
from app.modules.plugins.catalog import compatibility
from app.modules.plugins.models import PluginCatalogSource
from tests.integrations.fakes import mock_http
from tests.modules.plugins.helpers import archive, package

pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("encryption_key")]
BASE = "/api/v1/plugins/catalog"
SOURCES = BASE + "/sources"
FORGEJO = "https://git.example.com"
INDEX = "/api/v1/repos/acme/modular-app-plugins/raw/index-v1.json"
FILES = "/api/packages/acme/generic/plugin-dynamic/"
TEAM_INDEX = "/api/v1/repos/team/catalog/raw/index-v1.json"
WEB = "https://plugins.example.com"
URL_CATALOG = {
    "name": "Web",
    "kind": "url",
    "url": WEB + "/catalog/index-v1.json",
    "file_url": WEB + "/files/{package}/{version}/{file}",
    "token": "web-secret",
}


def release(content: bytes, version: str, min_app: str = "0.1.0") -> dict:
    return {
        "version": version,
        "file": f"dynamic-{version}.zip",
        "sha256": hashlib.sha256(content).hexdigest(),
        "size": len(content),
        "min_app_version": min_app,
    }


@pytest.fixture
def catalog(monkeypatch, manager, tmp_path):
    """Forgejo (default catalog) and a web server, both listing "dynamic" in
    versions 2.0.0 (needs app 9.0.0) and 1.0.0."""
    settings = forgejo_settings()
    monkeypatch.setattr(settings, "FORGEJO_URL", FORGEJO)
    monkeypatch.setattr(settings, "FORGEJO_OWNER", "acme")
    monkeypatch.setattr(settings, "FORGEJO_TOKEN", SecretStr("tok"))
    monkeypatch.setattr(get_app_settings(), "APP_VERSION", "1.0.0")
    manager.plugins_dir = tmp_path
    files = {
        "dynamic-2.0.0.zip": archive(package("2.0.0")),
        "dynamic-1.0.0.zip": archive(package("1.0.0")),
    }
    served = dict(files)  # what downloads return (a test may change it)
    index = {
        "schema": 1,
        "plugins": {
            "dynamic": {
                "name": "Dynamic",
                "description": "Test plugin",
                "license": "MIT",
                "package": "plugin-dynamic",
                "releases": [
                    release(files["dynamic-2.0.0.zip"], "2.0.0", min_app="9.0.0"),
                    release(files["dynamic-1.0.0.zip"], "1.0.0"),
                ],
            }
        },
    }
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url.copy_with(query=None))
        seen.append(url)
        if request.url.host.endswith(("github.com", "githubusercontent.com")):
            return github(request, index, served)
        if url.startswith(WEB):
            assert request.headers["authorization"] == "Bearer web-secret"
            path = request.url.path
            if path == "/catalog/index-v1.json":
                return httpx.Response(200, content=json.dumps(index).encode())
            if path.startswith("/files/plugin-dynamic/"):
                return httpx.Response(200, content=served[path.rsplit("/", 1)[1]])
            return httpx.Response(404)
        if request.url.host == "other.example.net":
            # Another host than FORGEJO_URL never receives the Forgejo token.
            assert "authorization" not in request.headers
            if request.url.path == "/forge/api/v1/repos/team/catalog/raw/index-v1.json":
                return httpx.Response(200, content=json.dumps(index).encode())
            return httpx.Response(404)
        assert request.headers["authorization"] == "token tok"
        if request.url.path in (INDEX, TEAM_INDEX):
            assert request.url.params["ref"] == "main"
            return httpx.Response(200, content=json.dumps(index).encode())
        if request.url.path.startswith(FILES):
            version, name = request.url.path.removeprefix(FILES).split("/")
            assert name == f"dynamic-{version}.zip"
            return httpx.Response(200, content=served[name])
        return httpx.Response(404)

    mock_http(monkeypatch, handler)
    return index, served, seen


GITHUB_ASSET = "https://release-assets.githubusercontent.com/signed/"


def github(request: httpx.Request, index: dict, served: dict) -> httpx.Response:
    """Fake GitHub: public raw files and release downloads, and the API with a
    token. Release downloads redirect to the asset host, which must never see
    the token."""
    host, path = request.url.host, request.url.path
    auth = request.headers.get("authorization")
    if host == "release-assets.githubusercontent.com":
        assert auth is None
        return httpx.Response(200, content=served[path.rsplit("/", 1)[1]])
    if host == "raw.githubusercontent.com":
        assert auth is None
        if path == "/team/plugins/main/index-v1.json":
            return httpx.Response(200, content=json.dumps(index).encode())
    if host == "github.com":
        assert auth is None
        prefix = "/team/plugins/releases/download/"
        if path.startswith(prefix):
            tag, name = path.removeprefix(prefix).split("/")
            assert tag == "dynamic-v" + name.removeprefix("dynamic-").removesuffix(
                ".zip"
            )
            return httpx.Response(302, headers={"location": GITHUB_ASSET + name})
    if host == "api.github.com":
        assert auth == "Bearer gh-secret"
        if path == "/repos/team/plugins/contents/index-v1.json":
            assert request.headers["accept"] == "application/vnd.github.raw"
            assert request.url.params["ref"] == "main"
            return httpx.Response(200, content=json.dumps(index).encode())
        if path == "/repos/team/plugins/releases/tags/dynamic-v1.0.0":
            return httpx.Response(
                200, json={"assets": [{"id": 7, "name": "dynamic-1.0.0.zip"}]}
            )
        if path == "/repos/team/plugins/releases/assets/7":
            assert request.headers["accept"] == "application/octet-stream"
            return httpx.Response(
                302, headers={"location": GITHUB_ASSET + "dynamic-1.0.0.zip"}
            )
    return httpx.Response(404)


def test_compatibility():
    assert compatibility("1.2.0", "1.10.0") == "compatible"
    assert compatibility("1.2.0", "1.1.9") == "incompatible"
    # Development and main builds cannot be compared.
    assert compatibility("1.2.0", "dev") == "unknown"
    assert compatibility("1.2.0", "main-abc1234") == "unknown"


def test_split_repository_url():
    assert split_repository_url("https://git.example.com/acme/plugins") == (
        "https://git.example.com",
        "acme",
        "plugins",
    )
    assert split_repository_url("https://example.com/forge/acme/plugins.git") == (
        "https://example.com/forge",
        "acme",
        "plugins",
    )
    for wrong in ("https://git.example.com/acme", "https://h/a/b?x=1"):
        with pytest.raises(ValueError):
            split_repository_url(wrong)


@pytest.mark.usefixtures("catalog")
@pytest.mark.parametrize(
    "url,location",
    [
        # Same host as FORGEJO_URL: the token is sent.
        ("https://git.example.com/team/catalog/", "team/catalog@main"),
        # Another host: public access only.
        ("https://other.example.net/forge/team/catalog", "team/catalog@main"),
    ],
)
async def test_default_catalog_repository_url(
    plugin_client, superuser_token_headers, monkeypatch, url, location
):
    monkeypatch.setattr(forgejo_settings(), "FORGEJO_PLUGIN_REPOSITORY_URL", url)
    listed = (await plugin_client.get(BASE, headers=superuser_token_headers)).json()
    [default] = listed["catalogs"]
    assert (default["location"], default["error"]) == (location, None)
    assert default["plugins"][0]["id"] == "dynamic"


async def test_repository_url_works_without_forgejo_url(
    plugin_client, superuser_token_headers, monkeypatch, catalog
):
    _index, _served, seen = catalog
    settings = forgejo_settings()
    monkeypatch.setattr(settings, "FORGEJO_URL", None)
    monkeypatch.setattr(
        settings,
        "FORGEJO_PLUGIN_REPOSITORY_URL",
        "https://other.example.net/forge/team/catalog",
    )
    listed = (await plugin_client.get(BASE, headers=superuser_token_headers)).json()
    assert listed["catalogs"][0]["error"] is None
    assert seen == [
        "https://other.example.net/forge/api/v1/repos/team/catalog/raw/index-v1.json"
    ]


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", ""),
        ("POST", "/install"),
        ("GET", "/sources"),
        ("POST", "/sources"),
        ("PUT", "/sources/00000000-0000-0000-0000-000000000000"),
        ("DELETE", "/sources/00000000-0000-0000-0000-000000000000"),
    ],
)
async def test_admin_only(plugin_client, normal_user_token_headers, method, path):
    for headers, status in (({}, 401), (normal_user_token_headers, 403)):
        response = await plugin_client.request(
            method, BASE + path, headers=headers, json={}
        )
        assert response.status_code == status


async def test_without_catalogs(plugin_client, superuser_token_headers, monkeypatch):
    monkeypatch.setattr(forgejo_settings(), "FORGEJO_URL", None)
    response = await plugin_client.get(BASE, headers=superuser_token_headers)
    assert response.status_code == 200
    assert response.json()["catalogs"] == []
    response = await plugin_client.post(
        BASE + "/install",
        headers=superuser_token_headers,
        json={"catalog": "default", "id": "dynamic", "version": "1.0.0"},
    )
    assert response.status_code == 404


@pytest.mark.usefixtures("catalog")
async def test_default_catalog_can_be_turned_off(
    plugin_client, superuser_token_headers, monkeypatch
):
    listed = (await plugin_client.get(BASE, headers=superuser_token_headers)).json()
    # On by default with the default repository name, once Forgejo is set up.
    assert [(item["key"], item["location"]) for item in listed["catalogs"]] == [
        ("default", "acme/modular-app-plugins@main")
    ]
    monkeypatch.setattr(forgejo_settings(), "FORGEJO_PLUGIN_CATALOG", False)
    listed = (await plugin_client.get(BASE, headers=superuser_token_headers)).json()
    assert listed["catalogs"] == []


@pytest.mark.usefixtures("catalog")
async def test_list_and_install(plugin_client, superuser_token_headers, db):
    headers = superuser_token_headers
    listed = (await plugin_client.get(BASE, headers=headers)).json()
    [default] = listed["catalogs"]
    assert default["error"] is None
    [entry] = default["plugins"]
    # 2.0.0 needs a newer application: the newest fitting release is offered.
    assert (entry["version"], entry["compatibility"]) == ("1.0.0", "compatible")
    assert entry["installed_version"] is None

    body = {"catalog": "default", "id": "dynamic", "version": "1.0.0"}
    response = await plugin_client.post(BASE + "/install", headers=headers, json=body)
    assert response.status_code == 200, response.text
    assert [(item["id"], item["version"]) for item in response.json()["data"]] == [
        ("dynamic", "1.0.0"),
        ("example", "1.0.0"),
    ]
    listed = (await plugin_client.get(BASE, headers=headers)).json()
    assert listed["catalogs"][0]["plugins"][0]["installed_version"] == "1.0.0"
    assert listed["catalogs"][0]["plugins"][0]["update_available"] is False
    audit = (
        await db.exec(select(AuditLog).where(AuditLog.action == "plugin.installed"))
    ).one()
    assert "dynamic 1.0.0 from plugin catalog Default" in audit.message

    again = await plugin_client.post(BASE + "/install", headers=headers, json=body)
    assert again.status_code == 409


async def test_install_refusals(plugin_client, superuser_token_headers, catalog):
    _index, served, seen = catalog
    headers = superuser_token_headers

    async def install(plugin_id: str, version: str) -> httpx.Response:
        return await plugin_client.post(
            BASE + "/install",
            headers=headers,
            json={"catalog": "default", "id": plugin_id, "version": version},
        )

    assert (await install("dynamic", "3.0.0")).status_code == 404
    assert (await install("unknown", "1.0.0")).status_code == 404
    incompatible = await install("dynamic", "2.0.0")
    assert incompatible.status_code == 409
    assert "9.0.0" in incompatible.json()["detail"]
    assert not any("/api/packages/" in url for url in seen)

    # A file that does not match the catalog is never unpacked.
    served["dynamic-1.0.0.zip"] = archive(package("1.0.1"))
    mismatch = await install("dynamic", "1.0.0")
    assert mismatch.status_code == 502
    assert "checksum" in mismatch.json()["detail"]
    listed = (await plugin_client.get("/api/v1/plugins/", headers=headers)).json()
    assert [item["id"] for item in listed["data"]] == ["example"]


async def test_package_must_match_entry(
    plugin_client, superuser_token_headers, catalog
):
    """A correctly hashed file whose manifest names another version is rejected."""
    index, served, _seen = catalog
    other = archive(package("1.5.0"))
    served["dynamic-1.0.0.zip"] = other
    index["plugins"]["dynamic"]["releases"][1] = release(other, "1.0.0")
    response = await plugin_client.post(
        BASE + "/install",
        headers=superuser_token_headers,
        json={"catalog": "default", "id": "dynamic", "version": "1.0.0"},
    )
    assert response.status_code == 422


async def test_invalid_index_is_reported_per_catalog(
    plugin_client, superuser_token_headers, catalog
):
    index, _served, _seen = catalog
    index["schema"] = 2
    response = await plugin_client.get(BASE, headers=superuser_token_headers)
    assert response.status_code == 200
    [default] = response.json()["catalogs"]
    assert "unsupported format" in default["error"]
    assert default["plugins"] == []


async def test_url_catalog(plugin_client, superuser_token_headers, catalog, db):
    _index, _served, seen = catalog
    headers = superuser_token_headers
    created = await plugin_client.post(SOURCES, headers=headers, json=URL_CATALOG)
    assert created.status_code == 201, created.text
    source = created.json()
    assert source["has_token"] is True
    assert "token" not in source
    row = await db.get(PluginCatalogSource, uuid.UUID(source["id"]))
    assert row is not None and row.token and "web-secret" not in row.token

    listed = (await plugin_client.get(BASE, headers=headers)).json()
    assert [(item["key"], item["name"]) for item in listed["catalogs"]] == [
        ("default", "Default"),
        (source["id"], "Web"),
    ]
    assert listed["catalogs"][1]["location"] == URL_CATALOG["url"]
    response = await plugin_client.post(
        BASE + "/install",
        headers=headers,
        json={"catalog": source["id"], "id": "dynamic", "version": "1.0.0"},
    )
    assert response.status_code == 200, response.text
    assert WEB + "/files/plugin-dynamic/1.0.0/dynamic-1.0.0.zip" in seen
    assert not any("/api/packages/" in url for url in seen)


@pytest.mark.usefixtures("catalog")
async def test_unreachable_catalog_does_not_hide_others(
    plugin_client, superuser_token_headers
):
    headers = superuser_token_headers
    broken = {**URL_CATALOG, "name": "Broken", "url": WEB + "/missing.json"}
    assert (await plugin_client.post(SOURCES, headers=headers, json=broken)).is_success
    listed = (await plugin_client.get(BASE, headers=headers)).json()
    by_name = {item["name"]: item for item in listed["catalogs"]}
    assert by_name["Broken"]["error"] == "Not found in Plugin catalog Broken"
    assert by_name["Default"]["error"] is None
    assert by_name["Default"]["plugins"]


async def test_added_forgejo_catalog(plugin_client, superuser_token_headers):
    response = await plugin_client.post(
        SOURCES,
        headers=superuser_token_headers,
        json={
            "name": "Team",
            "kind": "forgejo",
            "url": "https://forge.example.org/",
            "owner": "team",
            "repository": "plugins",
            "file_url": WEB + "/ignored/{file}",
        },
    )
    assert response.status_code == 201, response.text
    source = response.json()
    assert (source["url"], source["ref"], source["file_url"]) == (
        "https://forge.example.org",
        "main",
        None,
    )
    assert source["has_token"] is False


@pytest.mark.parametrize(
    "change",
    [
        {"kind": "forgejo"},  # without owner and repository
        {"file_url": WEB + "/files/{package}"},  # without {file}
        {"file_url": WEB + "/{file}/{secret}"},  # unknown placeholder
        {"file_url": WEB + "/{file"},  # broken pattern
        {"url": "ftp://plugins.example.com/index-v1.json"},
    ],
)
async def test_source_validation(plugin_client, superuser_token_headers, change):
    response = await plugin_client.post(
        SOURCES, headers=superuser_token_headers, json={**URL_CATALOG, **change}
    )
    assert response.status_code == 422


async def test_update_keeps_or_drops_token(plugin_client, superuser_token_headers, db):
    headers = superuser_token_headers
    source = (
        await plugin_client.post(SOURCES, headers=headers, json=URL_CATALOG)
    ).json()
    url = f"{SOURCES}/{source['id']}"
    stored = (await db.get(PluginCatalogSource, uuid.UUID(source["id"]))).token

    unchanged = {key: value for key, value in URL_CATALOG.items() if key != "token"}
    renamed = await plugin_client.put(
        url, headers=headers, json={**unchanged, "name": "Renamed"}
    )
    assert renamed.json()["has_token"] is True
    await db.refresh(row := await db.get(PluginCatalogSource, uuid.UUID(source["id"])))
    assert row.token == stored

    # Another server must not receive the old token.
    moved = await plugin_client.put(
        url, headers=headers, json={**unchanged, "url": WEB + "/other/index-v1.json"}
    )
    assert moved.json()["has_token"] is False

    replaced = await plugin_client.put(
        url, headers=headers, json={**unchanged, "token": "new-secret"}
    )
    assert replaced.json()["has_token"] is True
    removed = await plugin_client.put(
        url, headers=headers, json={**unchanged, "remove_token": True}
    )
    assert removed.json()["has_token"] is False

    listing = (await plugin_client.get(SOURCES, headers=headers)).json()["data"]
    assert [item["name"] for item in listing] == ["Web"]
    assert (await plugin_client.delete(url, headers=headers)).status_code == 204
    assert (await plugin_client.get(SOURCES, headers=headers)).json()["data"] == []
    assert (await plugin_client.delete(url, headers=headers)).status_code == 404
    actions = (
        await db.exec(
            select(AuditLog.action).where(
                AuditLog.action.startswith("plugin.catalog.")  # type: ignore[attr-defined]
            )
        )
    ).all()
    assert sorted(set(actions)) == [
        "plugin.catalog.create",
        "plugin.catalog.delete",
        "plugin.catalog.update",
    ]


GITHUB_CATALOG = {
    "name": "Hub",
    "kind": "github",
    "owner": "team",
    "repository": "plugins",
}


@pytest.mark.parametrize("token", [None, "gh-secret"])
async def test_github_catalog(
    plugin_client, superuser_token_headers, catalog, monkeypatch, token
):
    """Without a token: raw files and release downloads (no API quota); with
    the token of the GitHub settings: the API (private repositories)."""
    from app.integrations.github.config import get_settings as github_settings

    _index, _served, seen = catalog
    if token:
        monkeypatch.setattr(github_settings(), "GITHUB_ACCESS_TOKEN", SecretStr(token))
    headers = superuser_token_headers
    created = await plugin_client.post(SOURCES, headers=headers, json=GITHUB_CATALOG)
    assert created.status_code == 201, created.text
    source = created.json()
    assert source["url"] == "https://github.com/team/plugins"
    assert source["has_token"] is False

    listed = (await plugin_client.get(BASE, headers=headers)).json()
    hub = next(item for item in listed["catalogs"] if item["key"] == source["id"])
    assert (hub["location"], hub["error"]) == ("github.com/team/plugins@main", None)
    response = await plugin_client.post(
        BASE + "/install",
        headers=headers,
        json={"catalog": source["id"], "id": "dynamic", "version": "1.0.0"},
    )
    assert response.status_code == 200, response.text
    assert GITHUB_ASSET + "dynamic-1.0.0.zip" in seen
    api = [url for url in seen if "api.github.com" in url]
    assert bool(api) == bool(token)


async def test_github_catalog_own_token(
    plugin_client, superuser_token_headers, catalog
):
    _index, _served, seen = catalog
    response = await plugin_client.post(
        SOURCES,
        headers=superuser_token_headers,
        json={**GITHUB_CATALOG, "token": "gh-secret"},
    )
    source = response.json()
    assert source["has_token"] is True
    response = await plugin_client.post(
        BASE + "/install",
        headers=superuser_token_headers,
        json={"catalog": source["id"], "id": "dynamic", "version": "1.0.0"},
    )
    assert response.status_code == 200, response.text
    assert "https://api.github.com/repos/team/plugins/releases/assets/7" in seen


async def test_redirect_only_to_allowed_hosts(monkeypatch):
    from app.integrations.base import IntegrationError, request_bytes

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "start.example.com":
            return httpx.Response(
                302, headers={"location": "https://evil.example.net/x"}
            )
        return httpx.Response(200, content=b"x")

    mock_http(monkeypatch, handler)
    with pytest.raises(IntegrationError, match="unexpected address"):
        await request_bytes(
            "Test",
            "https://start.example.com/a",
            timeout=5,
            max_bytes=10,
            redirect_hosts=frozenset({"ok.example.com"}),
        )
    # Without allowed hosts a redirect is an error, as before.
    with pytest.raises(IntegrationError, match="HTTP 302"):
        await request_bytes(
            "Test", "https://start.example.com/a", timeout=5, max_bytes=10
        )
