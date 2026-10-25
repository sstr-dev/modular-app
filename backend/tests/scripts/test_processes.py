import importlib.util
import json
import os
import signal
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "processes.py"


@pytest.fixture
def manager(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("local_process_manager", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "RUN", tmp_path)
    return module


def test_selection_order_and_invalid_names(manager, monkeypatch):
    actions = []
    monkeypatch.setattr(manager, "start", lambda name: actions.append(name))
    assert manager.main(["start", "beat", "api", "worker"]) == 0
    assert actions == ["worker", "api", "beat"]
    actions.clear()
    monkeypatch.setattr(manager, "stop", lambda name, _timeout: actions.append(name))
    assert manager.main(["stop", "all"]) == 0
    assert actions == ["beat", "frontend", "api", "monitor", "worker"]
    with pytest.raises(SystemExit):
        manager.main(["start"])
    with pytest.raises(SystemExit):
        manager.main(["start", "unknown"])
    with pytest.raises(SystemExit):
        manager.main(["start", "all", "worker"])


def test_stale_record_never_signals_another_process(manager, monkeypatch):
    (manager.RUN / "worker.json").write_text(
        json.dumps({"pid": os.getpid(), "identity": "old-boot:1"})
    )
    kill = Mock()
    monkeypatch.setattr(manager.os, "kill", kill)
    manager.stop("worker", 1)
    kill.assert_not_called()
    assert not (manager.RUN / "worker.json").exists()
    (manager.RUN / "worker.json").write_text("invalid")
    assert manager.main(["status", "worker"]) == 1


def test_timeout_does_not_force_kill_or_stop_other_services(manager, monkeypatch):
    monkeypatch.setattr(manager, "running", lambda _name: 12345)
    kill = Mock()
    monkeypatch.setattr(manager.os, "kill", kill)
    assert manager.main(["stop", "beat", "worker", "--timeout", "0.01"]) == 1
    kill.assert_called_once_with(12345, signal.SIGTERM)


def test_log_selection(manager, monkeypatch):
    path = manager.RUN / "beat.log"
    path.write_text("log")
    call = Mock(return_value=0)
    monkeypatch.setattr(manager.subprocess, "call", call)
    assert manager.main(["logs", "beat", "--lines", "2", "--follow"]) == 0
    call.assert_called_once_with(["tail", "-n", "2", "-F", "--", str(path)])


def test_start_stop_real_owned_process(manager, monkeypatch):
    children = []
    real_popen = subprocess.Popen

    def spawn(*args, **kwargs):
        child = real_popen(*args, **kwargs)
        children.append(child)
        return child

    monkeypatch.setattr(manager.subprocess, "Popen", spawn)
    monkeypatch.setattr(
        manager,
        "command",
        lambda _name: (
            [
                sys.executable,
                "-u",
                "-c",
                "import time; print('ready', flush=True); time.sleep(60)",
            ],
            manager.RUN,
        ),
    )
    try:
        assert manager.main(["start", "worker"]) == 0
        pid = manager.running("worker")
        assert pid is not None
        assert manager.main(["start", "worker"]) == 0
        assert manager.running("worker") == pid
        assert len(children) == 1
        assert manager.main(["status", "worker"]) == 0
        assert "ready" in (manager.RUN / "worker.log").read_text()
        assert manager.main(["stop", "worker"]) == 0
        assert manager.running("worker") is None
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
            child.wait(timeout=5)


def test_commands_use_current_entrypoints(manager):
    args, cwd = manager.command("beat")
    assert args[-2:] == ["-m", "app.workers.beat"]
    assert cwd == manager.ROOT / "backend"
    assert Path(args[0]) == manager.ROOT / ".venv/bin/python"


def test_vscode_beat_configuration():
    config = json.loads((SCRIPT.parents[1] / ".vscode/launch.json").read_text())
    beat = next(
        item
        for item in config["configurations"]
        if item["name"] == "Backend: Celery Beat (.env)"
    )
    assert beat["module"] == "app.workers.beat"
    assert beat["cwd"] == "${workspaceFolder}/backend"
    assert any(beat["name"] in item["configurations"] for item in config["compounds"])


def test_restart_stops_selected_group_before_starting(manager, monkeypatch):
    actions = []
    monkeypatch.setattr(manager, "command", lambda _name: ([], manager.ROOT))
    monkeypatch.setattr(
        manager, "stop", lambda name, _timeout: actions.append(("stop", name))
    )
    monkeypatch.setattr(manager, "start", lambda name: actions.append(("start", name)))
    assert manager.main(["restart", "api", "worker", "beat"]) == 0
    assert actions == [
        ("stop", "beat"),
        ("stop", "api"),
        ("stop", "worker"),
        ("start", "worker"),
        ("start", "api"),
        ("start", "beat"),
    ]


def test_restart_abort_and_preflight(manager, monkeypatch):
    start = Mock()
    stop = Mock(side_effect=RuntimeError("still stopping"))
    monkeypatch.setattr(manager, "start", start)
    monkeypatch.setattr(manager, "stop", stop)
    monkeypatch.setattr(manager, "command", lambda _name: ([], manager.ROOT))
    assert manager.main(["restart", "worker", "beat"]) == 1
    start.assert_not_called()
    stop.assert_called_once_with("beat", 30)
    stop.reset_mock()
    monkeypatch.setattr(
        manager, "command", Mock(side_effect=RuntimeError("missing executable"))
    )
    assert manager.main(["restart", "worker"]) == 1
    stop.assert_not_called()
