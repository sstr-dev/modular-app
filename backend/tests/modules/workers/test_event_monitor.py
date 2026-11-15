import os
import signal
import subprocess
import sys
import time
from functools import partial
from pathlib import Path
from unittest.mock import Mock

import pytest
from celery import Celery
from redis.exceptions import RedisError

from app.modules.workers import store
from app.workers.event_monitor import STATES, EventAdapter, EventMonitor


@pytest.fixture
def adapter(monkeypatch):
    for name in (
        "CELERY_BROKER_URL",
        "CELERY_BROKER_READ_URL",
        "CELERY_BROKER_WRITE_URL",
    ):
        monkeypatch.delenv(name, raising=False)
    application = Celery("event-test", broker="memory://", set_as_current=False)

    @application.task(name="example.task")
    def example():
        return None

    @application.task(name="example.managed", monitoring_managed=True)
    def managed():
        return None

    monkeypatch.setattr(store, "read_task", Mock(return_value=None))
    monkeypatch.setattr(store, "read_workers", Mock(return_value=[]))
    monkeypatch.setattr(store, "task_change", Mock())
    monkeypatch.setattr(store, "publish_worker", Mock())
    try:
        yield EventAdapter(application)
    finally:
        application.close()


def event(kind="task-started", **overrides):
    return {
        "type": kind,
        "uuid": "task",
        "name": "example.task",
        "timestamp": 20,
        **overrides,
    }


@pytest.mark.parametrize("kind,state", STATES.items())
def test_maps_status_without_persisting_sensitive_fields(adapter, kind, state):
    adapter.receive(
        event(
            kind,
            args="secret",
            kwargs={"password": "secret"},
            result="secret",
            traceback="secret",
            exception="secret",
        )
    )
    assert store.task_change.call_args.args == ("task", "example.task", state)
    assert "secret" not in repr(store.task_change.call_args)


@pytest.mark.parametrize(
    "record",
    [
        {"state": "succeeded", "updated_at": 1},
        {"state": "active", "updated_at": 21},
    ],
)
def test_ignores_terminal_or_stale_events(adapter, record):
    store.read_task.return_value = record
    adapter.receive(event())
    store.task_change.assert_not_called()


@pytest.mark.parametrize("name", ["example.managed", "unregistered", "celery.internal"])
def test_ignores_managed_or_unknown_tasks(adapter, name):
    adapter.receive(event(name=name))
    store.task_change.assert_not_called()


def test_resolves_task_name_and_worker_identity(adapter):
    store.read_task.return_value = {
        "name": "example.task",
        "state": "reserved",
        "updated_at": 10,
    }
    store.read_workers.return_value = [{"id": "worker-id", "name": "worker-a"}]
    adapter.receive(event(name=None, hostname="worker-a"))
    assert store.task_change.call_args.kwargs["worker_id"] == "worker-id"
    assert store.task_change.call_args.kwargs["started_at"] == 20


def test_producer_is_not_assigned_as_worker(adapter):
    adapter.receive(event("task-sent", hostname="api-host"))
    assert "worker_name" not in store.task_change.call_args.kwargs


def test_active_task_does_not_regress(adapter):
    store.read_task.return_value = {"state": "active", "updated_at": 10}
    adapter.receive(event("task-received"))
    store.task_change.assert_not_called()


@pytest.mark.parametrize(
    "kind,state", [("worker-heartbeat", "busy"), ("worker-offline", "offline")]
)
def test_worker_events_reuse_presence_record(adapter, kind, state):
    store.read_workers.return_value = [
        {"id": "existing", "name": "worker-a", "last_seen": 10}
    ]
    adapter.receive(
        {
            "type": kind,
            "hostname": "worker-a",
            "timestamp": 20,
            "active": 2,
            "secret": "hidden",
        }
    )
    record = store.publish_worker.call_args.args[0]
    assert record["id"] == "existing"
    assert record["state"] == state
    assert "secret" not in record


def test_invalid_events_and_tracking_outage_are_contained(adapter):
    adapter.receive(event(timestamp=float("nan")))
    adapter.receive(event(uuid=[]))
    store.task_change.assert_not_called()
    store.read_task.side_effect = RedisError("credentials")
    adapter.receive(event())
    store.task_change.assert_not_called()


def test_receiver_uses_celery_event_queue(adapter):
    application = adapter.application
    application.connection_for_read = Mock(return_value=Mock())
    receiver = Mock()
    application.events.Receiver = Mock(return_value=receiver)
    monitor = EventMonitor(application)
    consumer = Mock()
    channel = Mock()
    assert (
        monitor.get_consumers(consumer, channel) is receiver.get_consumers.return_value
    )
    receiver.get_consumers.assert_called_once_with(consumer, channel)


def test_native_event_delivery_through_receiver(adapter):
    application = adapter.application
    monitor = EventMonitor(application)
    with monitor.connection as connection:
        channel = connection.channel()
        consumers = monitor.get_consumers(
            partial(application.amqp.Consumer, channel), channel
        )
        with consumers[0]:
            with application.events.Dispatcher(connection=connection) as dispatcher:
                dispatcher.send("task-started", uuid="task", name="example.task")
                connection.drain_events(timeout=1)
    assert store.task_change.call_args.args == ("task", "example.task", "active")


def test_scheduler_tick_is_excluded_from_signals_and_events(monkeypatch):
    from types import SimpleNamespace

    from app.modules.jobs import scheduler, tasks
    from app.workers import tracking

    application = Celery(
        "scheduler-tracking-test", broker="memory://", set_as_current=False
    )
    tasks.register_tasks(application)
    handlers = {}
    for name in (
        "worker_init",
        "after_task_publish",
        "task_received",
        "task_prerun",
        "task_postrun",
        "task_failure",
        "task_revoked",
    ):
        monkeypatch.setattr(
            getattr(tracking.signals, name),
            "connect",
            lambda handler, weak, name=name: handlers.update({name: handler}),
        )
    tracking.register_tracking(application)
    change = Mock()
    monkeypatch.setattr(store, "task_change", change)
    monkeypatch.setattr(store, "read_task", Mock(return_value=None))
    task = application.tasks[scheduler.TICK_TASK]
    request = SimpleNamespace(id="tick", name=task.name)
    handlers["after_task_publish"](sender=task.name, headers={"id": "tick"})
    for name in ("task_received", "task_revoked"):
        handlers[name](sender=SimpleNamespace(app=application), request=request)
    for name in ("task_prerun", "task_failure"):
        handlers[name](sender=task, task_id="tick")
    handlers["task_postrun"](sender=task, task_id="tick", state="SUCCESS")
    for kind in STATES:
        EventAdapter(application).receive(event(kind, name=task.name))
    change.assert_not_called()
    application.close()


def test_heartbeat_does_not_recreate_scheduler_tracking(monkeypatch):
    from types import SimpleNamespace

    from app.modules.jobs import scheduler, tasks
    from app.workers.presence import WorkerPresence

    application = Celery("heartbeat-test", broker="memory://", set_as_current=False)
    tasks.register_tasks(application)
    application.conf.monitoring_worker_id = "worker"
    worker = SimpleNamespace(
        app=application,
        hostname="worker",
        concurrency=1,
        state=SimpleNamespace(
            active_requests=[
                SimpleNamespace(id="tick", name=scheduler.TICK_TASK, request_dict={}),
                SimpleNamespace(id="normal", name="example.task", request_dict={}),
            ],
            total_count={},
        ),
    )
    presence = object.__new__(WorkerPresence)
    presence._stop = Mock()
    presence._stop.is_set.side_effect = [False, True]
    change = Mock()
    monkeypatch.setattr(store, "task_change", change)
    monkeypatch.setattr(store, "publish_worker", Mock())
    presence._run(worker)
    change.assert_called_once_with(
        "normal",
        "example.task",
        "active",
        worker_id="worker",
        worker_name="worker",
        attempt=0,
    )
    application.close()


@pytest.mark.parametrize("signum", [signal.SIGTERM, signal.SIGINT])
@pytest.mark.parametrize(
    "blocked_method", ["_ensure_connection", "ensure_connection", "drain_events"]
)
def test_signal_interrupts_blocked_monitor_and_closes_connections(
    tmp_path, signum, blocked_method
):
    ready = tmp_path / "ready"
    closed = tmp_path / "closed"
    script = """
import sys
import time
from pathlib import Path
from celery import Celery
from kombu import Connection
from app.workers import celery_app, event_monitor

method, ready, closed = sys.argv[1:]
celery_app.celery_app = Celery("shutdown-test", broker="memory://", set_as_current=False)
release = Connection.release

def record_release(self):
    release(self)
    with Path(closed).open("a") as output:
        output.write("closed\\n")

def block(self, *args, **kwargs):
    Path(ready).touch()
    time.sleep(60)

Connection.release = record_release
setattr(Connection, method, block)
event_monitor.main()
"""
    environment = dict(os.environ, DEBUG="false")
    for name in (
        "CELERY_BROKER_URL",
        "CELERY_BROKER_READ_URL",
        "CELERY_BROKER_WRITE_URL",
    ):
        environment.pop(name, None)
    process = subprocess.Popen(
        [sys.executable, "-c", script, blocked_method, str(ready), str(closed)],
        cwd=Path(__file__).resolve().parents[3],
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 15
        while (
            not ready.exists()
            and process.poll() is None
            and time.monotonic() < deadline
        ):
            time.sleep(0.02)
        assert ready.exists(), "Monitor did not reach the blocking operation"
        started = time.monotonic()
        process.send_signal(signum)
        stdout, stderr = process.communicate(timeout=3)
        assert time.monotonic() - started < 3
        assert process.returncode == 0, (stdout, stderr)
        # Initial connection, plus the ConsumerMixin clone once run() starts.
        assert closed.read_text().splitlines() == ["closed"] * (
            1 if blocked_method == "_ensure_connection" else 2
        )
    finally:
        if process.poll() is None:
            process.kill()
        process.communicate()
