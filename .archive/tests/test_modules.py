"""Verify deterministic module and metadata registration."""

from pathlib import Path

import pytest
from fastapi import FastAPI

from app.modules.registry import installed_modules, register_modules, registered_metadata


def test_duplicate_module_names_fail_before_routes_are_registered() -> None:
    application = FastAPI()
    modules = installed_modules()
    original = len(application.routes)
    with pytest.raises(ValueError, match="Duplicate"):
        register_modules(application, modules + modules)
    assert len(application.routes) == original


def test_explicit_registry_exposes_task_metadata() -> None:
    assert "task_records" in registered_metadata().tables
    assert installed_modules()[0].router is not installed_modules()[0].router


def test_runtime_modules_can_be_disabled_without_losing_schema() -> None:
    from app.api.fastapi.factory import create_app
    from app.config.settings import Settings
    from app.workers.main import build_worker

    settings = Settings(_env_file=None, modules=(), serve_frontend=False, mount_flask=False)
    application = create_app(settings)
    paths = application.openapi()["paths"]
    assert "/api/v1/tasks/example" not in paths
    assert "/" not in paths
    assert "/legacy" not in paths
    assert "task_records" in registered_metadata(settings).tables
    enabled_worker = build_worker(Settings(_env_file=None))
    try:
        assert "app.tasks.example" in enabled_worker.tasks
    finally:
        enabled_worker.close()
    worker = build_worker(settings)
    try:
        assert "app.tasks.example" not in worker.tasks
    finally:
        worker.close()


def test_dynamic_module_registers_api_and_worker_hooks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.api.fastapi.factory import create_app
    from app.config.settings import Settings
    from app.workers.main import build_worker

    (tmp_path / "extension_module.py").write_text("""
from fastapi import APIRouter
from app.modules.registry import Module

def register_worker(application, settings):
    def echo():
        return "ok"
    application.task(name="extension.echo", shared=False)(echo)

def create_module(role):
    router = APIRouter()
    router.add_api_route("/extension", lambda: {"status": "ok"})
    return Module(name="extension", router=router if role == "api" else None,
                  register_worker=register_worker if role == "worker" else None)
""")
    monkeypatch.syspath_prepend(str(tmp_path))
    settings = Settings(_env_file=None, modules=("extension_module",))
    application = create_app(settings)
    assert "/extension" in application.openapi()["paths"]
    worker = build_worker(settings)
    try:
        assert worker.tasks["extension.echo"].run() == "ok"
        assert "app.tasks.example" not in worker.tasks
    finally:
        worker.close()


@pytest.mark.parametrize(
    "paths",
    [
        ("app.modules.tasks.module", "app.modules.tasks.module"),
        ("invalid/path",),
        ("app.config.settings",),
    ],
)
def test_invalid_module_configuration_fails_startup(paths: tuple[str, ...]) -> None:
    with pytest.raises(ValueError):
        installed_modules(paths)


def test_external_module_static_assets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from app.api.fastapi.factory import create_app
    from app.config.settings import Settings

    package = tmp_path / "mounted_frontend"
    package.mkdir()
    (package / "__init__.py").write_text("")
    (package / "module.py").write_text('''
from pathlib import Path
from app.modules.registry import Module, FrontendPage

def create_module(role):
    root = Path(__file__).parent
    return Module(name="mounted", static_dir=root / "static", frontend_pages=(
        FrontendPage("Mounted", "/mounted", root / "page.html"),
    ))
''')
    (package / "page.html").write_text('''{% extends "index.html" %}
{% block content %}<link rel="stylesheet" href="{{ module_assets['mounted'] }}/css/style.css">
<script src="{{ module_assets['mounted'] }}/js/app.js" defer></script>{% endblock %}''')
    assets = package / "static"
    for folder, name, content in [
        ("css", "style.css", "body { color: red; }"),
        ("js", "app.js", "window.mounted = true;"),
        ("images", "icon.svg", '<svg xmlns="http://www.w3.org/2000/svg"></svg>'),
        ("fonts", "example.woff2", "test-font"),
    ]:
        (assets / folder).mkdir(parents=True)
        (assets / folder / name).write_text(content)
    secret = package / "private.txt"
    secret.write_text("private")
    (assets / "escape.txt").symlink_to(secret)
    monkeypatch.syspath_prepend(str(tmp_path))
    settings = Settings(
        _env_file=None, modules=("mounted_frontend.module",),
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'db.sqlite'}",
        events_enabled=False, worker_registry_enabled=False, mount_flask=False,
    )
    with TestClient(create_app(settings)) as client:
        page = client.get("/mounted")
        assert page.status_code == 200
        assert 'http://testserver/module-assets/mounted/css/style.css' in page.text
        css = client.get("/module-assets/mounted/css/style.css")
        assert css.status_code == 200
        assert css.headers["content-type"].startswith("text/css")
        js = client.get("/module-assets/mounted/js/app.js")
        assert js.status_code == 200 and "javascript" in js.headers["content-type"]
        assert client.get("/module-assets/mounted/images/icon.svg").status_code == 200
        assert client.get("/module-assets/mounted/fonts/example.woff2").status_code == 200
        for path in ["escape.txt", "%2e%2e/private.txt", "css/", "missing.js"]:
            assert client.get("/module-assets/mounted/" + path).status_code == 404
    for changes in [{"modules": ()}, {"serve_frontend": False}]:
        other = settings.model_copy(update=changes)
        with TestClient(create_app(other)) as client:
            assert client.get("/module-assets/mounted/js/app.js").status_code == 404


def test_static_module_configuration_fails_early(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fastapi import APIRouter

    from app.api.fastapi.factory import create_app
    from app.config.settings import Settings
    from app.modules.registry import FrontendPage, Module

    settings = Settings(_env_file=None, mount_flask=False)
    assets = tmp_path / "static"
    assets.mkdir()
    for name in ["../escape", "bad/name", "bad name"]:
        monkeypatch.setattr("app.api.fastapi.factory.installed_modules",
                            lambda _, name=name: (Module(name=name, static_dir=assets),))
        with pytest.raises(ValueError, match="Invalid module name"):
            create_app(settings)
    monkeypatch.setattr("app.api.fastapi.factory.installed_modules", lambda _: (
        Module(name="missing", static_dir=tmp_path / "missing"),
    ))
    with pytest.raises(RuntimeError, match="does not exist"):
        create_app(settings)
    router = APIRouter()
    router.add_api_route("/module-assets/conflict/file.js", lambda: "conflict")
    monkeypatch.setattr("app.api.fastapi.factory.installed_modules", lambda _: (
        Module(name="conflict", router=router, static_dir=assets),
    ))
    with pytest.raises(ValueError, match="route conflict"):
        create_app(settings)
    monkeypatch.setattr("app.api.fastapi.factory.installed_modules", lambda _: (
        Module(name="page", frontend_pages=(
            FrontendPage("Bad", "/module-assets/page/new", tmp_path / "page.html"),
        )),
    ))
    with pytest.raises(ValueError, match="frontend path"):
        create_app(settings)
