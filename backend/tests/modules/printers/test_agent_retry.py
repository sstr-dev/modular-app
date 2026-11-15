"""Agent: printers that are off are retried quietly and less often."""

import logging

from agent.modules import retry as retry_module
from agent.modules.retry import Retry


def test_warns_once_slows_down_and_reports_recovery(caplog, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(retry_module.time, "monotonic", lambda: now[0])
    logger = logging.getLogger("agent.test")
    retry = Retry(logger, "Moonraker")
    caplog.set_level(logging.DEBUG, logger="agent.test")

    delays = []
    for _ in range(8):
        delays.append(retry.failed("ConnectError"))
        now[0] += 10
    assert delays == [1, 2, 4, 8, 16, 30, 30, 30]
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert [r.getMessage() for r in warnings] == [
        "Moonraker unreachable; retrying quietly"
    ]
    assert warnings[0].error_type == "ConnectError"

    # After five minutes of failures: up to a minute between tries.
    now[0] += 300
    assert [retry.failed("ConnectError") for _ in range(3)] == [30, 60, 60]

    caplog.clear()
    retry.succeeded()
    assert [r.getMessage() for r in caplog.records] == [
        "Moonraker reachable again after 380 s"
    ]
    # A new outage warns again, starting fast.
    caplog.clear()
    assert retry.failed("ReadTimeout") == 1
    assert [r.levelno for r in caplog.records] == [logging.WARNING]


def test_quiet_when_another_loop_reported_it(caplog):
    logger = logging.getLogger("agent.test.quiet")
    caplog.set_level(logging.DEBUG, logger="agent.test.quiet")
    retry = Retry(logger, "Moonraker identity query", first=5)
    assert retry.failed("ConnectError", quiet=True) == 5
    retry.succeeded(quiet=True)
    assert all(r.levelno == logging.DEBUG for r in caplog.records)
