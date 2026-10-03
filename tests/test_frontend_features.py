"""Integration contracts for custom navigation and safe static-app installation."""

import asyncio
import io
import json
import stat
import zipfile
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.fastapi.factory import create_app
from app.config.settings import Settings
from app.core.database.applications import ApplicationRecord
from app.core.database.session import Database
from app.modules.registry import registered_metadata
from app.modules.tasks.domain import TaskPayload
from app.modules.webapps.catalog import CatalogEntry
from app.modules.webapps.migrate_legacy import migrate
from app.modules.webapps.repository import entry_values
from app.modules.webapps.service import AppManager


class Queue:
    async def dispatch(self, task_id: UUID, payload: TaskPayload) -> None:
        pass


def archive_bytes(content: str, filename: str = "index.html") -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr(filename, content)
    return output.getvalue()


@pytest.fixture
def feature_client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        _env_file=None,
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'app.db'}",
        webapps_root=tmp_path / "webapps",
        events_enabled=False,
        mount_flask=True,
        worker_registry_enabled=False,
        task_tracking_backend="database",
    )
    engine = create_engine(f"sqlite:///{tmp_path / 'app.db'}")
    registered_metadata(settings).create_all(engine)
    with Session(engine) as session:
        for slug in ("espconnect", "cyberchef"):
            entry = CatalogEntry(
                name=slug,
                source={"repo": "owner/repo"},
                install={"type": "github-release-zip", "asset": "*.zip", "strip_dir": "dist"},
            )
            session.add(ApplicationRecord(id=slug, **entry_values(entry)))
        session.commit()
    engine.dispose()
    with TestClient(create_app(settings, Queue())) as client:
        yield client


def test_menu_lifecycle_icons_frames_and_origins(feature_client: TestClient) -> None:
    client = feature_client
    payload = {"title": "Tools", "url": "/docs", "icon": "⚙", "icon_only": True, "group": "Custom"}
    response = client.post("/api/v1/menu", json=payload)
    assert response.status_code == 201
    identifier = response.json()["id"]
    page = client.get("/")
    assert 'aria-label="Tools"' in page.text and 'aria-hidden="true">⚙' in page.text
    assert f"/links/{identifier}" in page.text
    assert 'src="/docs"' in client.get(f"/links/{identifier}").text
    assert 'src="/docs"' in client.get("/tools/docs").text
    assert 'src="/legacy/"' in client.get("/tools/flask").text
    assert (
        client.put(f"/api/v1/menu/{identifier}", json={**payload, "enabled": False}).status_code
        == 200
    )
    assert client.get(f"/links/{identifier}").status_code == 404
    assert f"/links/{identifier}" not in client.get("/").text
    assert (
        client.post(
            "/api/v1/menu", json=payload, headers={"Origin": "https://untrusted.test"}
        ).status_code
        == 403
    )
    assert client.delete(f"/api/v1/menu/{identifier}").status_code == 204
    assert client.get("/api/v1/menu").json() == []


@pytest.mark.parametrize(
    "url", ["javascript:alert(1)", "//evil.test", "https://user:pass@evil.test", "/\\evil.test"]
)
def test_menu_rejects_unsafe_destinations(feature_client: TestClient, url: str) -> None:
    assert (
        feature_client.post("/api/v1/menu", json={"title": "Unsafe", "url": url}).status_code == 422
    )


def test_icon_only_requires_a_symbol(feature_client: TestClient) -> None:
    assert (
        feature_client.post(
            "/api/v1/menu", json={"title": "Empty", "url": "/docs", "icon_only": True}
        ).status_code
        == 422
    )


def test_each_frontend_page_renders_with_its_script(feature_client: TestClient) -> None:
    for route in (
        "/",
        "/tasks/workers",
        "/tasks/history",
        "/tools/websocket",
        "/settings/menu",
        "/webapps",
    ):
        response = feature_client.get(route)
        assert response.status_code == 200, route
        assert 'aria-label="Main menu"' in response.text
    assert "/static/js/app.js?v=" in feature_client.get("/tasks/history").text
    assert "/static/js/webapps.js?v=" in feature_client.get("/webapps").text
    assert feature_client.get("/static/js/webapps.js").status_code == 200
    assert feature_client.get("/static/css/custom.css").status_code == 200


def test_zip_update_rollback_serving_and_failure_preservation(feature_client: TestClient) -> None:
    client = feature_client
    url = "/api/v1/webapps/sample/zip?name=Sample"
    for content in ("version one", "version two"):
        response = client.post(
            url, content=archive_bytes(content), headers={"Content-Type": "application/zip"}
        )
        assert response.status_code == 200
        assert client.get("/apps/sample/").text == content
    assert client.get("/api/v1/webapps").json()["sample"]["can_rollback"]
    assert client.post("/api/v1/webapps/sample/actions/rollback").status_code == 200
    assert client.get("/apps/sample/").text == "version one"
    bad = client.post(
        url,
        content=archive_bytes("escape", "../outside.html"),
        headers={"Content-Type": "application/zip"},
    )
    assert bad.status_code == 400
    assert client.get("/apps/sample/").text == "version one"
    assert client.get("/apps/sample/%2e%2e/%2e%2e/state.json").status_code == 404
    assert (
        client.post(
            "/api/v1/webapps/cyberchef/zip?name=Overwrite",
            content=archive_bytes("bad"),
            headers={"Content-Type": "application/zip"},
        ).status_code
        == 400
    )


def test_zip_symlink_and_upload_limit(
    feature_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        info = zipfile.ZipInfo("index.html")
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(info, "/etc/passwd")
    url = "/api/v1/webapps/unsafe/zip?name=Unsafe"
    assert (
        feature_client.post(
            url, content=output.getvalue(), headers={"Content-Type": "application/zip"}
        ).status_code
        == 400
    )
    monkeypatch.setattr("app.modules.webapps.api.MAX_ZIP_BYTES", 10)
    assert (
        feature_client.post(
            url, content=b"x" * 11, headers={"Content-Type": "application/zip"}
        ).status_code
        == 413
    )
    assert "unsafe" not in feature_client.get("/api/v1/webapps").json()


def test_release_install_update_check_and_rollback(feature_client: TestClient) -> None:
    def download(_asset: dict, destination: Path) -> str:
        destination.write_bytes(archive_bytes(version[0], "dist/index.html"))
        return "unused"

    version = ["v1"]
    with (
        patch(
            "app.modules.webapps.service.release_info", side_effect=lambda _: (version[0], {})
        ) as info,
        patch("app.modules.webapps.service.download", side_effect=download),
    ):
        url = "/api/v1/webapps/espconnect/actions"
        assert feature_client.post(f"{url}/install").json()["changed"]
        assert feature_client.get("/apps/espconnect/").text == "v1"
        assert not feature_client.post(f"{url}/install").json()["changed"]
        calls = info.call_count
        assert feature_client.post(f"{url}/check").status_code == 200
        assert info.call_count == calls
        version[0] = "v2"
        assert feature_client.post(f"{url}/check?force=true").json()["latest_version"] == "v2"
        assert feature_client.post(f"{url}/install").json()["changed"]
        assert feature_client.get("/apps/espconnect/").text == "v2"
        assert feature_client.post(f"{url}/rollback").status_code == 200
        assert feature_client.get("/apps/espconnect/").text == "v1"


async def test_failed_activation_preserves_installed_app(
    tmp_path: Path, database: Database
) -> None:
    service = AppManager(database, tmp_path / "apps")
    archive = tmp_path / "app.zip"
    await asyncio.to_thread(archive.write_bytes, archive_bytes("old"))
    await service.import_zip("sample", "Sample", archive)
    await asyncio.to_thread(archive.write_bytes, archive_bytes("new"))
    with (
        patch(
            "app.modules.webapps.repository.ApplicationRepository.change",
            side_effect=OSError("database unavailable"),
        ),
        pytest.raises(OSError),
    ):
        await service.import_zip("sample", "Sample", archive)
    assert (
        await asyncio.to_thread(
            ((await service.active_directory("sample")) / "index.html").read_text
        )
        == "old"
    )


def test_legacy_import_preserves_source_backup_and_is_repeatable(tmp_path: Path) -> None:
    source = tmp_path / "legacy"
    (source / "apps/sample").mkdir(parents=True)
    (source / "apps/sample/index.html").write_text("current")
    (source / ".sample.backup").mkdir()
    (source / ".sample.backup/index.html").write_text("previous")
    catalog = tmp_path / "catalog.json"
    catalog.write_text(json.dumps({"sample": {"name": "Sample", "install": {"type": "zip"}}}))
    (source / "state.json").write_text(
        json.dumps({"apps": {"sample": {"version": "v2", "backup_version": "v1"}}})
    )
    destination = tmp_path / "new"

    async def check():
        database = Database(f"sqlite+aiosqlite:///{tmp_path / 'migration.db'}")
        async with database.engine.begin() as connection:
            await connection.run_sync(registered_metadata().create_all)
        try:
            assert (await migrate(database, source, catalog, destination))[
                "installed_apps_copied"
            ] == 1
            assert (await migrate(database, source, catalog, destination))[
                "existing_entries_skipped"
            ] == 1
            manager = AppManager(database, destination)
            assert (await manager.rollback("sample"))["version"] == "v1"
            return await manager.active_directory("sample")
        finally:
            await database.close()

    active = asyncio.run(check())
    assert (active / "index.html").read_text() == "previous"
    assert (source / "apps/sample/index.html").read_text() == "current"


def test_jsonrpc_discovers_included_routes_and_executes(feature_client: TestClient) -> None:
    with feature_client.websocket_connect("/websocket") as socket:
        socket.send_json({"jsonrpc": "2.0", "method": "rpc.discover", "id": 1})
        methods = socket.receive_json()["result"]["methods"]
        assert {"tasks.add", "tasks.list", "workers.list"} <= {item["name"] for item in methods}
        socket.send_json(
            {
                "jsonrpc": "2.0",
                "method": "tasks.add",
                "params": {"payload": {"a": 4, "b": 6}},
                "id": 2,
            }
        )
        response = socket.receive_json()
        assert response["result"]["task_type"] == "app.tasks.add"
        assert response["result"]["payload"] == {"a": 4, "b": 6}


def test_jsonrpc_keeps_nested_router_prefixes() -> None:
    from fastapi import APIRouter, FastAPI

    from app.api.websocket.rpc import RpcRegistry
    from app.modules.tasks.api import create_router

    parent = APIRouter(prefix="/nested")
    parent.include_router(create_router())
    application = FastAPI()
    application.include_router(parent, prefix="/outer")
    methods = RpcRegistry(application.routes, ["tasks"]).discover()["methods"]
    addition = next(item for item in methods if item["name"] == "tasks.add")
    assert addition["path"] == "/outer/nested/api/v1/tasks/add"


def test_application_menu_tracks_catalog_changes(feature_client: TestClient) -> None:
    client = feature_client
    entry = {"name": "Service", "url": "https://first.test/", "install": {"type": "link"}}
    assert client.put("/api/v1/webapps/service", json=entry).status_code == 200
    response = client.post("/api/v1/menu", json={"title": "Service", "application_id": "service"})
    assert response.status_code == 201
    identifier = response.json()["id"]
    assert response.json()["url"] == entry["url"]
    entry["url"] = "https://changed.test/"
    assert client.put("/api/v1/webapps/service", json=entry).status_code == 200
    assert client.get("/api/v1/menu").json()[0]["url"] == entry["url"]
    assert 'src="https://changed.test/"' in client.get(f"/links/{identifier}").text
    assert (
        client.post(
            "/api/v1/menu", json={"title": "Missing", "application_id": "missing"}
        ).status_code
        == 404
    )
    assert client.post("/api/v1/menu", json={"title": "Empty"}).status_code == 422


async def test_json_catalog_migration_is_repeatable(tmp_path: Path, database: Database) -> None:
    from uuid import uuid4

    from app.core.database.menu import MenuLink
    from app.modules.webapps.migrate_catalog import migrate as migrate_json
    from app.modules.webapps.storage import Store

    source = tmp_path / "source"
    await asyncio.to_thread(source.mkdir)
    await asyncio.to_thread((source / "index.html").write_text, "installed")
    root = tmp_path / "apps"
    store = Store(root)
    generation = await asyncio.to_thread(store.stage, "sample", source)
    entry = {"name": "Sample", "install": {"type": "zip"}}
    state = {
        "catalog": {"sample": entry},
        "apps": {"sample": {"current": generation, "version": "v1"}},
    }
    await asyncio.to_thread((root / "state.json").write_text, json.dumps(state))
    identifier = uuid4()
    async with database.transaction() as session:
        session.add(
            MenuLink(
                id=identifier,
                title="Sample",
                url="/apps/sample/",
                position=0,
                embedded=True,
                enabled=True,
            )
        )
    result = await migrate_json(database, root)
    assert result["imported"] == result["menu_links_connected"] == 1
    manager = AppManager(database, root)
    assert (await manager.list())["sample"]["version"] == "v1"
    async with database.transaction() as session:
        link = await session.get(MenuLink, identifier)
        assert link.application_id == "sample" and link.url == ""
    await manager.save_entry("sample", CatalogEntry(name="Edited", install={"type": "zip"}))
    assert (await migrate_json(database, root))["existing_entries_skipped"] == 1
    await asyncio.to_thread((root / "state.json").write_text, "invalid JSON")
    assert (await AppManager(database, root).list())["sample"]["name"] == "Edited"
    assert await manager.active_directory("sample") == store.generation("sample", generation)


def test_application_menu_has_manager_and_nested_category(feature_client: TestClient) -> None:
    client = feature_client
    entry = {"name": "Service", "url": "https://service.test/", "install": {"type": "link"}}
    assert client.put("/api/v1/webapps/service", json=entry).status_code == 200
    assert (
        client.post(
            "/api/v1/menu",
            json={"title": "Service", "application_id": "service", "group": "Apps / Tools"},
        ).status_code
        == 201
    )
    html = client.get("/").text
    assert html.count('aria-label="Apps pages"') == 1
    assert 'aria-label="Tools pages"' in html
    assert 'aria-label="Manager"' in html
    assert 'aria-label="Apps / Tools"' not in html


def test_navigation_sort_modes_and_nested_manual_priorities(feature_client: TestClient) -> None:
    client = feature_client
    settings = client.app.state.container.settings
    paths = {}
    for title, group, position in [
        ("Zulu", "Zoo / Nested", 1),
        ("alpha", "Zoo / Nested", 20),
        ("Beta", "Zoo", 10),
        ("First", "Apple", 0),
    ]:
        response = client.post(
            "/api/v1/menu",
            json={"title": title, "url": "/docs", "group": group, "position": position},
        )
        assert response.status_code == 201
        paths[title] = f"/links/{response.json()['id']}"

    def labels(nodes: list[dict]) -> list[str]:
        return [node.get("title", node["item"].title) for node in nodes]

    def group(nodes: list[dict], title: str) -> list[dict]:
        return next(node["children"] for node in nodes if node.get("title") == title)

    tree = client.get("/").context["menu_tree"]
    assert labels(group(group(tree, "Zoo"), "Nested")) == ["Zulu", "alpha"]
    settings.menu_order = {"Zoo": -1, "Zoo / Nested": 0, paths["alpha"]: 0, "/": 5}
    tree = client.get("/").context["menu_tree"]
    assert labels(tree)[:2] == ["Zoo", "Dashboard"]
    assert labels(group(tree, "Zoo")) == ["Nested", "Beta"]
    assert labels(group(group(tree, "Zoo"), "Nested")) == ["alpha", "Zulu"]

    settings.menu_sort = "name"
    for route in ["/", "/tasks/history", "/tools/docs", paths["Zulu"]]:
        tree = client.get(route).context["menu_tree"]
        assert labels(tree) == sorted(labels(tree), key=str.casefold)
        assert labels(group(tree, "Zoo")) == ["Beta", "Nested"]
        assert labels(group(group(tree, "Zoo"), "Nested")) == ["alpha", "Zulu"]
    assert "sorted automatically by name" in client.get("/settings/menu").text

    settings.menu_sort = "manual"
    tree = client.get("/").context["menu_tree"]
    assert labels(tree)[0] == "Zoo"
    assert labels(group(tree, "Zoo")) == ["Nested", "Beta"]
    settings.menu_order = {}
    tree = client.get("/").context["menu_tree"]
    assert labels(group(group(tree, "Zoo"), "Nested")) == ["Zulu", "alpha"]
    assert "Manual sorting" in client.get("/settings/menu").text


def test_navigation_sort_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MENU_SORT", "name")
    monkeypatch.setenv("MENU_ORDER", '{"Apps":1,"/":0}')
    settings = Settings(_env_file=None)
    assert settings.menu_sort == "name"
    assert settings.menu_order == {"Apps": 1, "/": 0}


def test_menu_editor_order_is_shared_and_preserves_manual_priorities(
    feature_client: TestClient,
) -> None:
    client = feature_client
    assert client.get("/api/v1/menu/ordering").json() == {"mode": "manual", "priorities": {}}
    payload = {"mode": "manual", "priorities": {"Apps": 0, "Taskmanager": 1, "/": 2}}
    assert client.put("/api/v1/menu/ordering", json=payload).status_code == 200
    assert client.get("/api/v1/menu/ordering").json() == payload
    for route in ["/", "/settings/menu", "/tools/docs"]:
        tree = client.get(route).context["menu_tree"]
        assert [node["key"] for node in tree][:3] == ["Apps", "Taskmanager", "/"]
    assert client.put(
        "/api/v1/menu/ordering", json={**payload, "mode": "name"}
    ).status_code == 200
    tree = client.get("/").context["menu_tree"]
    labels = [node.get("title", node["item"].title) for node in tree]
    assert labels == sorted(labels, key=str.casefold)
    assert client.get("/api/v1/menu/ordering").json()["priorities"] == payload["priorities"]
    assert client.put("/api/v1/menu/ordering", json=payload).status_code == 200
    assert client.get("/").context["menu_tree"][0]["key"] == "Apps"
    assert client.put(
        "/api/v1/menu/ordering", json=payload, headers={"Origin": "https://untrusted.test"}
    ).status_code == 403
    assert client.put("/api/v1/menu/ordering", json={"mode": "invalid"}).status_code == 422
    assert client.get("/api/v1/menu/ordering").json() == payload
    # A fresh application instance reads the saved database preferences.
    with TestClient(create_app(client.app.state.container.settings, Queue())) as other:
        assert other.get("/api/v1/menu/ordering").json() == payload
        assert other.get("/").context["menu_tree"][0]["key"] == "Apps"


@pytest.mark.parametrize(
    ("kind", "logo", "expected"),
    [
        ("unicode", "★", "★"),
        ("icon", "home", '/static/images/heroicons.svg#home'),
        ("icon", "24-solid:home", '/static/images/heroicons.svg#24-solid-'),
        ("class", "fa-solid fa-house", '<i class="fa-solid fa-house"></i>'),
        ("svg", "/static/company.svg", 'src="/static/company.svg"'),
        ("image", "/static/company.png", 'src="/static/company.png"'),
        ("data", "data:image/png;base64,aGVsbG8=", 'src="data:image/png;base64,aGVsbG8="'),
        (
            "data", "data:image/svg+xml,%3Csvg%20xmlns=%22http://www.w3.org/2000/svg%22/%3E",
            'src="data:image/svg+xml,',
        ),
        (
            "svg",
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
            '<path d="M0 0h10v10"/></svg>',
            'src="data:image/svg+xml;base64,',
        ),
    ],
)
def test_brand_configuration_on_all_pages(
    feature_client: TestClient, kind: str, logo: str, expected: str
) -> None:
    values = feature_client.app.state.container.settings.model_dump()
    settings = Settings(
        _env_file=None,
        **{**values, "brand_name": "Example & Team", "brand_logo_type": kind, "brand_logo": logo},
    )
    with TestClient(create_app(settings, Queue())) as client:
        for route in ["/", "/settings/menu", "/tools/docs"]:
            html = client.get(route).text
            assert '<title>Example &amp; Team · ' in html
            assert 'aria-label="Example &amp; Team"' in html
            assert expected in html
            assert '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">' not in html


@pytest.mark.parametrize(
    ("kind", "logo"),
    [
        ("svg", "javascript:alert(1)"),
        ("svg", "//example.com/logo.svg"),
        ("svg", "<svg>broken"),
        ("svg", '<!DOCTYPE svg><svg xmlns="http://www.w3.org/2000/svg"/>'),
        ("class", 'fa-house" onclick="alert(1)'),
        ("icon", "<script>"),
        ("data", "data:text/html;base64,PHNjcmlwdD4="),
        ("data", "data:image/png;base64,%%%"),
        ("data", "https://example.com/logo.png"),
        ("file", "settings.env"),
        ("image", "javascript:alert(1)"),
    ],
)
def test_brand_rejects_invalid_configuration(kind: str, logo: str) -> None:
    with pytest.raises(ValueError):
        Settings(_env_file=None, brand_logo_type=kind, brand_logo=logo)


def test_brand_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BRAND_NAME", "  Company  ")
    monkeypatch.setenv("BRAND_LOGO_TYPE", "icon")
    monkeypatch.setenv("BRAND_LOGO", "sun")
    settings = Settings(_env_file=None)
    assert settings.brand_name == "Company"
    assert settings.brand_logo == "sun"



def test_brand_local_file_embedding(feature_client: TestClient, tmp_path: Path) -> None:
    import base64

    logo = tmp_path / "brand.png"
    image = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aZ1sAAAAASUVORK5CYII="
    )
    logo.write_bytes(image)
    values = feature_client.app.state.container.settings.model_dump()
    settings = Settings(
        _env_file=None, **{**values, "brand_logo_type": "file", "brand_logo": str(logo)}
    )
    with TestClient(create_app(settings, Queue())) as client:
        html = client.get("/tools/docs").text
        assert f'src="data:image/png;base64,{base64.b64encode(image).decode()}"' in html
        assert str(logo) not in html
    logo.write_bytes(b"x" * 1048577)
    with pytest.raises(ValueError, match="1 MiB"):
        create_app(settings, Queue())
    logo.unlink()
    with pytest.raises(ValueError, match="Could not read brand image"):
        create_app(settings, Queue())


def test_builtin_page_overrides(feature_client: TestClient) -> None:
    client = feature_client
    base = "/api/v1/menu/pages"
    defaults = next(page for page in client.get(base).json() if page["path"] == "/notes")
    assert defaults["title"] == "Notes"
    assert not defaults["overridden"]
    payload = {"title": "My notebook", "icon": "hi:24o-pencil", "icon_only": True}
    assert client.put(base, params={"path": "/notes"}, json=payload).status_code == 200
    entry = next(page for page in client.get(base).json() if page["path"] == "/notes")
    assert entry["overridden"] and entry["title"] == "My notebook"
    assert entry["default_title"] == "Notes"
    html = client.get("/notes").text
    assert 'aria-label="My notebook"' in html
    assert "/static/images/heroicons.svg#24o-pencil" in html
    assert "My notebook</title>" in html
    stored = client.get("/api/v1/datastore/item", params={
        "namespace": "navigation.overrides", "key": "/notes"
    }).json()["value"]
    assert stored == payload
    settings = client.app.state.container.settings
    values = settings.model_dump()
    disabled = Settings(_env_file=None, **{**values, "modules": ()})
    with TestClient(create_app(disabled, Queue())) as other:
        assert all(page["path"] != "/notes" for page in other.get(base).json())
        assert other.put(base, params={"path": "/notes"}, json=payload).status_code == 404
    with TestClient(create_app(settings, Queue())) as restarted:
        assert 'aria-label="My notebook"' in restarted.get("/").text
    assert client.delete(base, params={"path": "/notes"}).status_code == 204
    assert 'aria-label="Notes"' in client.get("/").text
    assert client.get("/api/v1/datastore/item", params={
        "namespace": "navigation.overrides", "key": "/notes"
    }).status_code == 404


def test_builtin_override_validation_and_isolation(feature_client: TestClient) -> None:
    client = feature_client
    base = "/api/v1/menu/pages"
    params = {"path": "/notes"}
    for payload in [
        {"title": " "}, {"title": "x", "icon_only": True},
        {"title": "x", "url": "/elsewhere"}, {"title": "x", "icon": "x" * 33},
    ]:
        assert client.put(base, params=params, json=payload).status_code == 422
    assert client.put(base, params={"path": "/unknown"}, json={"title": "x"}).status_code == 404
    assert client.put(base, params=params, json={"title": "x"}, headers={
        "origin": "https://foreign.example"
    }).status_code == 403
    assert client.delete(base, params=params, headers={
        "sec-fetch-site": "cross-site"
    }).status_code == 403
    link = client.post("/api/v1/menu", json={
        "title": "Custom notes link", "url": "/notes", "embedded": False
    }).json()
    assert client.put(base, params=params, json={"title": "Renamed"}).status_code == 200
    html = client.get("/").text
    assert 'aria-label="Custom notes link"' in html
    assert 'aria-label="Renamed"' in html
    assert next(row for row in client.get("/api/v1/menu").json()
                if row["id"] == link["id"])["title"] == "Custom notes link"
    # Invalid generic DataStore edits fall back to the module's defaults.
    assert client.post("/api/v1/datastore/item", json={
        "namespace": "navigation.overrides", "key": "/notes", "value": ["invalid"]
    }).status_code == 200
    assert 'aria-label="Notes"' in client.get("/").text


def test_menu_group_overrides_keep_identity_and_children(feature_client: TestClient) -> None:
    client = feature_client
    base = "/api/v1/menu/pages"
    link = client.post("/api/v1/menu", json={
        "title": "Example", "url": "/health", "group": "Apps / Tools"
    }).json()
    entries = {entry["path"]: entry for entry in client.get(base).json()}
    assert {"group:Apps", "group:Apps / Tools", "group:Taskmanager"} <= entries.keys()
    for path, title in [("group:Apps", "Applications"), ("group:Apps / Tools", "Utilities"),
                        ("group:Taskmanager", "Jobs")]:
        assert client.put(base, params={"path": path}, json={
            "title": title, "icon": "⚙", "icon_only": False
        }).status_code == 200
    page = client.get("/settings/menu")
    assert 'data-page-path="group:Apps / Tools"' in page.text
    assert 'aria-label="Applications"' in page.text
    assert 'aria-label="Utilities"' in page.text
    assert 'aria-label="Jobs"' in page.text
    assert 'data-order-key="Apps / Tools"' in page.text
    assert 'data-order-key="Taskmanager"' in page.text
    assert 'aria-label="Example tasks"' in page.text
    assert next(row for row in client.get("/api/v1/menu").json()
                if row["id"] == link["id"])["group"] == "Apps / Tools"
    assert client.delete(base, params={"path": "group:Apps"}).status_code == 204
    assert 'aria-label="Apps"' in client.get("/").text
    assert client.put(base, params={"path": "group:Missing"}, json={
        "title": "Unknown"
    }).status_code == 404


def test_navigation_icon_defaults_and_reset(feature_client: TestClient) -> None:
    client = feature_client
    for key, icon in [
        ("/notes", "heroicons:home"), ("group:Taskmanager", "heroicons:code-bracket")
    ]:
        assert client.post("/api/v1/datastore/item", json={
            "namespace": "navigation.defaults", "key": key, "value": {"icon": icon}
        }).status_code == 200
    entries = {entry["path"]: entry for entry in client.get("/api/v1/menu/pages").json()}
    assert entries["/notes"]["default_icon"] == "heroicons:home"
    assert entries["group:Taskmanager"]["icon"] == "heroicons:code-bracket"
    html = client.get("/").text
    assert "/static/images/heroicons.svg#home" in html
    assert "/static/images/heroicons.svg#code-bracket" in html
    params = {"path": "/notes"}
    assert client.put("/api/v1/menu/pages", params=params, json={
        "title": "Notebook", "icon": "★"
    }).status_code == 200
    assert next(entry for entry in client.get("/api/v1/menu/pages").json()
                if entry["path"] == "/notes")["icon"] == "★"
    assert client.delete("/api/v1/menu/pages", params=params).status_code == 204
    assert next(entry for entry in client.get("/api/v1/menu/pages").json()
                if entry["path"] == "/notes")["icon"] == "heroicons:home"
    # Automatic icon keeps the stored default while allowing a name override.
    assert client.put("/api/v1/menu/pages", params=params, json={
        "title": "Notebook", "icon": None
    }).status_code == 200
    assert next(entry for entry in client.get("/api/v1/menu/pages").json()
                if entry["path"] == "/notes")["icon"] == "heroicons:home"


def test_module_icon_default_and_generic_fallback() -> None:
    from app.api.fastapi.navigation import override_page
    from app.modules.registry import FrontendPage

    page = FrontendPage("Extension", "/extension", Path("extension.html"), icon="★")
    assert override_page(page, {}).icon == "★"
    assert override_page(page, {}, {"/extension": "✓"}).icon == "✓"
    assert override_page(FrontendPage("Other", "/other", Path("other.html")), {}).icon == (
        "heroicons:link"
    )


def test_repository_files_install_update_and_rollback(feature_client: TestClient) -> None:
    client = feature_client
    entry = {"name": "PaintPort", "source": {"repo": "perspektive3D/paintport"},
             "install": {"type": "github-repo-files", "asset": "index.html"}}
    assert client.put("/api/v1/webapps/paintport", json=entry).status_code == 200
    assert client.get("/api/v1/webapps").json()["paintport"]["install"]["asset"] == "index.html"
    version = ["commit-one"]

    def prepare(entry: CatalogEntry, snapshot: dict, target: Path) -> Path:
        target.mkdir()
        (target / "index.html").write_text(version[0])
        return target

    with (
        patch("app.modules.webapps.service.repository_info",
              side_effect=lambda _: (version[0], {})),
        patch("app.modules.webapps.service.download_repository", side_effect=prepare),
    ):
        actions = "/api/v1/webapps/paintport/actions"
        assert client.post(f"{actions}/install").json()["changed"]
        assert client.get("/apps/paintport/").text == "commit-one"
        assert not client.post(f"{actions}/install").json()["changed"]
        version[0] = "commit-two"
        assert client.post(f"{actions}/check?force=true").json()["latest_version"] == "commit-two"
        assert client.post(f"{actions}/install").json()["changed"]
        assert client.get("/apps/paintport/").text == "commit-two"
        assert client.post(f"{actions}/rollback").status_code == 200
        assert client.get("/apps/paintport/").text == "commit-one"
        with patch("app.modules.webapps.service.download_repository",
                   side_effect=ValueError("Selected file missing")):
            assert client.post(f"{actions}/install").status_code == 400
        assert client.get("/apps/paintport/").text == "commit-one"


def test_repository_file_picker_endpoint(feature_client: TestClient) -> None:
    snapshot = {"commit": "a" * 40, "files": [{"path": "index.html", "size": 5}]}
    with patch("app.modules.webapps.api.repository_files", return_value=snapshot) as lookup:
        response = feature_client.get("/api/v1/webapps/repository-files?repo=owner/repo")
    assert response.status_code == 200
    assert response.json() == snapshot
    lookup.assert_called_once_with("owner/repo")
