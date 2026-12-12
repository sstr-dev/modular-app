import io
import zipfile

import pytest
from fastapi import FastAPI
from httpx2 import ASGITransport, AsyncClient

from app.core.exceptions import DomainError
from app.modules.auth.dependencies import get_current_active_superuser
from app.modules.plugins import loader
from app.modules.plugins.router import dynamic_routes, get_manager
from app.modules.plugins.service import PluginManager
from tests.modules.plugins.helpers import archive, package

pytestmark = pytest.mark.anyio


async def test_discovery_install_routes_and_second_worker(manager, tmp_path):
    app = FastAPI()
    manager.plugins_dir = tmp_path
    manager.routes_changed = dynamic_routes(app, "/api/v1")
    app.dependency_overrides[get_manager] = lambda: manager
    app.dependency_overrides[get_current_active_superuser] = lambda: object()
    other = PluginManager(manager.session_factory, (), plugins_dir=tmp_path)
    try:
        await manager.install(archive(package()))
        await other.refresh()
        assert "dynamic" in other.definitions
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            assert (
                await client.get("/api/v1/plugin-api/dynamic/hello")
            ).status_code == 409
            await manager.update("dynamic", enabled=True)
            assert (await client.get("/api/v1/plugin-api/dynamic/hello")).json() == {
                "version": "1"
            }
            assert (await other.inspect("dynamic")).status == "running"
            for name, content in package("2").items():
                (tmp_path / "dynamic" / name).write_text(content)
            await manager.list_plugins()
            await other.list_plugins()
            assert (await client.get("/api/v1/plugin-api/dynamic/hello")).json() == {
                "version": "2"
            }
            assert other.definition("dynamic").manifest.version == "2"
            (tmp_path / "dynamic").rename(tmp_path / ".removed")
            await manager.refresh()
            assert (
                await client.get("/api/v1/plugin-api/dynamic/hello")
            ).status_code == 404
    finally:
        await other.close()


@pytest.mark.parametrize(
    "name", ["../escape.py", "/absolute.py", "a/../../escape.py", "a\\escape.py"]
)
async def test_reject_unsafe_archives(tmp_path, name):
    with pytest.raises(DomainError) as error:
        loader.install(tmp_path, archive({**package(), name: "bad"}), set())
    assert error.value.status_code == 422
    assert not (tmp_path / "dynamic").exists()


async def test_install_limits_and_duplicates(tmp_path, monkeypatch):
    data = archive(package())
    loader.install(tmp_path, data, set())
    with pytest.raises(DomainError) as error:
        loader.install(tmp_path, data, set())
    assert error.value.status_code == 409
    monkeypatch.setattr(loader, "MAX_ARCHIVE_BYTES", 1)
    with pytest.raises(DomainError) as error:
        loader.install(tmp_path, data, set())
    assert error.value.status_code == 413


async def test_empty_manager_watches_new_directory(manager, tmp_path):
    import asyncio

    other = PluginManager(
        manager.session_factory, (), plugins_dir=tmp_path, interval=0.01
    )
    try:
        await other.start()
        assert other.task is not None
        loader.install(tmp_path, archive(package()), set())
        async with asyncio.timeout(2):
            while "dynamic" not in other.definitions:
                await asyncio.sleep(0.01)
    finally:
        await other.close()


async def test_invalid_code_is_not_published(tmp_path):
    with pytest.raises(DomainError) as error:
        loader.install(
            tmp_path, archive({**package(), "__init__.py": "invalid python!"}), set()
        )
    assert error.value.status_code == 422
    assert not (tmp_path / "dynamic").exists()


async def test_bad_folder_reported_without_breaking_other_plugins(manager, tmp_path):
    manager.plugins_dir = tmp_path
    (tmp_path / "broken").mkdir()
    await manager.refresh()
    assert "broken" in manager.discovery_errors
    assert (await manager.inspect("example")).status == "disabled"


async def test_symlink_and_extraction_limits(tmp_path, monkeypatch):
    import stat

    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as zip_file:
        link = zipfile.ZipInfo("link")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        zip_file.writestr(link, "../outside")
    with pytest.raises(DomainError):
        loader.install(tmp_path, output.getvalue(), set())
    monkeypatch.setattr(loader, "MAX_EXTRACTED_BYTES", 1)
    with pytest.raises(DomainError):
        loader.install(tmp_path, archive(package()), set())


async def test_relative_import_reload(manager, tmp_path):
    manager.plugins_dir = tmp_path
    files = package()
    files["__init__.py"] = (
        files["__init__.py"]
        .replace(
            "from fastapi import APIRouter",
            "from fastapi import APIRouter\nfrom .value import VALUE",
        )
        .replace('return {"version": "1"}', 'return {"version": VALUE}')
    )
    files["value.py"] = 'VALUE = "first"\n'
    await manager.install(archive(files))
    first = manager.definition("dynamic")
    assert (await first.router.routes[0].endpoint())["version"] == "first"
    (tmp_path / "dynamic" / "value.py").write_text('VALUE = "later"\n')
    await manager.refresh()
    second = manager.definition("dynamic")
    assert (await second.router.routes[0].endpoint())["version"] == "later"


async def test_development_folder_wins_and_reloads(manager, tmp_path):
    """PLUGINS_DEV_DIR: loaded from the source files (breakpoints apply), wins
    over an installed package of the same ID and is never installed into."""
    installed, dev = tmp_path / "installed", tmp_path / "dev"
    manager.plugins_dir = installed
    manager.dev_dir = dev
    await manager.install(archive(package("1")))
    (dev / "dynamic").mkdir(parents=True)
    for name, content in package("2").items():
        (dev / "dynamic" / name).write_text(content)
    await manager.refresh()
    definition = manager.definition("dynamic")
    assert definition.manifest.version == "2"
    assert (await manager.inspect("dynamic")).source == "development"
    assert (await manager.inspect("example")).source == "builtin"
    # Code objects carry the real path, which debuggers match breakpoints by.
    endpoint = definition.router.routes[0].endpoint
    assert endpoint.__code__.co_filename == str(dev / "dynamic" / "__init__.py")
    # Even without the installed copy, the ID stays reserved for the dev one.
    (installed / "dynamic").rename(installed / ".parked")
    with pytest.raises(DomainError) as refused:
        await manager.install(archive(package("3")))
    assert refused.value.status_code == 409
    assert not (installed / "dynamic").exists()
    (installed / ".parked").rename(installed / "dynamic")

    for name, content in package("2.1").items():
        (dev / "dynamic" / name).write_text(content)
    await manager.refresh()
    assert manager.definition("dynamic").manifest.version == "2.1"

    (dev / "dynamic").rename(dev / ".parked")
    await manager.refresh()
    assert manager.definition("dynamic").manifest.version == "1"
    assert (await manager.inspect("dynamic")).source == "installed"


async def test_development_folder_alone(manager, tmp_path):
    manager.dev_dir = tmp_path
    (tmp_path / "dynamic").mkdir()
    for name, content in package().items():
        (tmp_path / "dynamic" / name).write_text(content)
    await manager.refresh()
    assert (await manager.inspect("dynamic")).source == "development"
    with pytest.raises(DomainError) as refused:
        await manager.install(archive(package()))
    assert refused.value.status_code == 409  # no installation folder


async def test_route_changes_keep_the_lifespan(manager, tmp_path):
    """Every plugin change remounts routes; the app lifespan must not nest."""
    app = FastAPI()
    lifespan = app.router.lifespan_context
    replace = dynamic_routes(app, "/api/v1")
    manager.plugins_dir = tmp_path
    manager.routes_changed = replace
    await manager.install(archive(package("1")))
    for version in ("2", "3"):
        for name, content in package(version).items():
            (tmp_path / "dynamic" / name).write_text(content)
        await manager.refresh()
    assert app.router.lifespan_context is lifespan
