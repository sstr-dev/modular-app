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
