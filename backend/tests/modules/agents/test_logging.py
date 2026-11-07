import json
import logging

import pytest
from pydantic import ValidationError

from agent.config import AgentSettings
from agent.logging import configure_logging


def setup_handlers(monkeypatch, **options):
    captured = {}
    monkeypatch.setattr(
        logging, "basicConfig", lambda **kwargs: captured.update(kwargs)
    )
    configure_logging(**options)
    logger = logging.Logger("agent.test", level=logging.INFO)
    logger.handlers = captured["handlers"]
    return logger


def test_separate_event_logs(monkeypatch, tmp_path, capsys):
    general, events = tmp_path / "agent.jsonl", tmp_path / "events.jsonl"
    logger = setup_handlers(monkeypatch, log_file=general, log_events_file=events)
    try:
        logger.info("connected")
        logger.info("wire", extra={"event": "printer.info", "printer_id": "p1"})
        assert json.loads(general.read_text())["message"] == "connected"
        assert json.loads(events.read_text())["printer_id"] == "p1"
        assert "wire" not in capsys.readouterr().err
    finally:
        for handler in logger.handlers:
            handler.close()


def test_rotation_and_combined_logs(monkeypatch, tmp_path, capsys):
    path = tmp_path / "agent.jsonl"
    logger = setup_handlers(
        monkeypatch,
        log_file=path,
        log_console=False,
        log_max_bytes=1024,
        log_backup_count=2,
    )
    try:
        logger.info("wire", extra={"event": "printer.info"})
        assert json.loads(path.read_text())["event"] == "printer.info"
        for _ in range(100):
            logger.info("x" * 200)
        assert len(list(tmp_path.iterdir())) == 3
        assert all(file.stat().st_mode & 0o077 == 0 for file in tmp_path.iterdir())
        assert not capsys.readouterr().err
    finally:
        for handler in logger.handlers:
            handler.close()


def test_files_per_event(monkeypatch, tmp_path, capsys):
    logger = setup_handlers(
        monkeypatch,
        log_events_file=tmp_path / "moonraker-{event}.jsonl",
        log_max_bytes=1024,
        log_backup_count=2,
    )
    try:
        logger.info("connected")
        for event in ("printer.info", "notify_status_update", "../outside"):
            logger.info("wire", extra={"event": event})
        assert (
            json.loads((tmp_path / "moonraker-printer.info.jsonl").read_text())["event"]
            == "printer.info"
        )
        assert (
            json.loads((tmp_path / "moonraker-notify_status_update.jsonl").read_text())[
                "event"
            ]
            == "notify_status_update"
        )
        assert (tmp_path / "moonraker-..%2Foutside.jsonl").exists()
        assert not (tmp_path / "moonraker-{event}.jsonl").exists()
        for _ in range(30):
            logger.info("x" * 200, extra={"event": "printer.info"})
        assert (tmp_path / "moonraker-printer.info.jsonl.2").exists()
        assert len(list(tmp_path.iterdir())) == 5
        assert all(file.stat().st_mode & 0o077 == 0 for file in tmp_path.iterdir())
        console = capsys.readouterr().err
        assert "connected" in console
        assert "wire" not in console
    finally:
        for handler in logger.handlers:
            handler.close()


def test_log_settings_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("AGENT_LOG_FILE", str(tmp_path / "agent.log"))
    monkeypatch.setenv("AGENT_LOG_EVENTS_FILE", str(tmp_path / "events.log"))
    monkeypatch.setenv("AGENT_LOG_CONSOLE", "false")
    settings = AgentSettings(_env_file=None)
    assert settings.log_file == tmp_path / "agent.log"
    assert settings.log_events_file == tmp_path / "events.log"
    assert not settings.log_console


@pytest.mark.parametrize(
    "options",
    [
        {"log_file": "same", "log_events_file": "same"},
        {"log_file": ".agent/credentials.json"},
        {"log_console": False},
        {"log_max_bytes": 0},
        {"log_backup_count": 0},
    ],
)
def test_invalid_log_settings(options):
    with pytest.raises(ValidationError):
        AgentSettings(_env_file=None, **options)


def test_connection_failure_reports_nested_codes_without_secrets():
    from websockets.exceptions import ConnectionClosedError
    from websockets.frames import Close

    from agent.runtime import connection_failure

    error = ExceptionGroup(
        "secret group",
        [
            ExceptionGroup(
                "secret nested",
                [
                    ConnectionClosedError(
                        Close(1008, "secret received"), Close(1008, "secret sent"), True
                    )
                ],
            ),
            TimeoutError("secret timeout"),
        ],
    )
    summary = connection_failure(error)
    assert "ConnectionClosedError received_close=1008 sent_close=1008" in summary
    assert "TimeoutError" in summary
    assert "secret" not in summary
    assert (
        connection_failure(ConnectionClosedError(None, None))
        == "ConnectionClosedError received_close=None sent_close=None"
    )
