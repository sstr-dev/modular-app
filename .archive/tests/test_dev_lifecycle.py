"""Selected local lifecycle operations must not start or stop unrelated services."""

import importlib.util
from pathlib import Path
from unittest.mock import Mock

import pytest

from app.config.settings import Settings

spec = importlib.util.spec_from_file_location("dev", Path(__file__).parents[1] / "scripts/dev.py")
assert spec and spec.loader
dev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dev)


@pytest.mark.parametrize("arguments, expected", [
    ([], {"containers", "api", "worker", "agent"}),
    (["containers"], {"containers"}),
    (["api"], {"api"}),
    (["api,", "worker"], {"api", "worker"}),
    (["api,worker"], {"api", "worker"}),
    (["worker", "api", "api"], {"api", "worker"}),
])
def test_targets(arguments: list[str], expected: set[str]) -> None:
    assert dev.targets(arguments) == expected


@pytest.mark.parametrize("arguments", [["unknown"], [","], ["api", "unknown"]])
def test_invalid_targets(arguments: list[str]) -> None:
    with pytest.raises(SystemExit):
        dev.targets(arguments)


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> dict[str, Mock]:
    mocks = {name: Mock() for name in ("compose", "launch", "stop_process", "wait_api",
                                      "wait_worker", "running")}
    mocks["running"].return_value = None
    for name, mock in mocks.items():
        monkeypatch.setattr(dev, name, mock)
    return mocks


def test_containers_only(calls: dict[str, Mock], monkeypatch: pytest.MonkeyPatch) -> None:
    migrate = Mock()
    monkeypatch.setattr(dev.subprocess, "run", migrate)
    dev.start(Settings(_env_file=None, auto_migrate=True), {"containers"})
    calls["compose"].assert_called_once_with("up", "-d", "valkey")
    calls["launch"].assert_not_called()
    calls["wait_api"].assert_not_called()
    calls["wait_worker"].assert_not_called()
    migrate.assert_not_called()


@pytest.mark.parametrize("selected, order", [({"api"}, ["api"]),
                                             ({"api", "worker"}, ["worker", "api"])])
def test_selected_processes(calls: dict[str, Mock], selected: set[str], order: list[str]) -> None:
    dev.start(Settings(_env_file=None, auto_migrate=False), selected)
    assert [call.args[0] for call in calls["launch"].call_args_list] == order
    calls["compose"].assert_not_called()
    assert calls["wait_worker"].called == ("worker" in selected)
    assert calls["wait_api"].called == ("api" in selected)


def test_failure_preserves_existing_worker(calls: dict[str, Mock]) -> None:
    calls["running"].side_effect = lambda name: 123 if name == "worker" else None
    calls["wait_api"].side_effect = RuntimeError("API failed")
    with pytest.raises(RuntimeError, match="API failed"):
        dev.start(Settings(_env_file=None, auto_migrate=False), {"api", "worker"})
    calls["stop_process"].assert_called_once_with("api")


def test_stop_selected(calls: dict[str, Mock]) -> None:
    dev.stop({"api"})
    calls["stop_process"].assert_called_once_with("api")
    calls["compose"].assert_not_called()


def test_status_selected(calls: dict[str, Mock]) -> None:
    calls["running"].return_value = 123
    dev.status({"api"})
    calls["running"].assert_called_once_with("api")
    calls["compose"].assert_not_called()
