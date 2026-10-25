"""Celery lifecycle bridge; each process owns its bus handlers and async runner.

Subscribers must be registered in worker-imported code, before worker startup.
The API PluginManager is not loaded in workers. Pool init handlers must be short
(Celery imposes a four-second startup limit). Shutdown signals are best effort.
"""

import asyncio
import os
from typing import Any, Literal

from celery import Celery, current_app, signals

from app.core.event_bus import EventBus
from app.core.lifecycle import emit_lifecycle, register_lifecycle_events


class WorkerLifecycle:
    def __init__(self, application: Celery) -> None:
        self.application = application
        self.bus = EventBus()
        register_lifecycle_events(self.bus)
        self._pid = os.getpid()
        self._runner: asyncio.Runner | None = None
        self._started: set[str] = set()
        self._stopped: set[str] = set()

    def dispatch(
        self, event: str, process: Literal["worker", "pool"], source: object
    ) -> None:
        if self._pid != os.getpid():
            # Never reuse a parent's asyncio loop after fork.
            self._pid = os.getpid()
            self._runner = None
            self._started = set()
            self._stopped = set()
        if event == "app.started":
            if process in self._started:
                return
            self._started.add(process)
        else:
            if process not in self._started or process in self._stopped:
                return
            self._stopped.add(process)
        if self._runner is None:
            self._runner = asyncio.Runner()
        try:
            self._runner.run(emit_lifecycle(self.bus, event, "celery", source, process))
        finally:
            if event == "app.stopping" and self._started <= self._stopped:
                self._runner.close()
                self._runner = None

    def ready(self, sender: Any, **_: Any) -> None:
        if sender.app is self.application:
            self.dispatch("app.started", "worker", self.application)

    def stopping(self, sender: Any = None, **_: Any) -> None:
        application = getattr(sender, "app", None)
        if application is self.application or (
            application is None
            and current_app._get_current_object() is self.application
        ):
            self.dispatch("app.stopping", "worker", self.application)

    def shutdown(self, sender: Any = None, **_: Any) -> None:
        application = getattr(sender, "app", None)
        if application is self.application or (
            application is None
            and current_app._get_current_object() is self.application
        ):
            # Solo pools initialize in the supervisor and have no child-exit hook.
            self.dispatch("app.stopping", "pool", self.application)
            self.dispatch("app.stopping", "worker", self.application)

    def process_started(self, **_: Any) -> None:
        if current_app._get_current_object() is self.application:
            self.dispatch("app.started", "pool", self.application)

    def process_stopping(self, **_: Any) -> None:
        if current_app._get_current_object() is self.application:
            self.dispatch("app.stopping", "pool", self.application)


def register_lifecycle(application: Celery) -> WorkerLifecycle:
    bridge = WorkerLifecycle(application)
    signals.worker_ready.connect(bridge.ready, weak=False)
    signals.worker_shutting_down.connect(bridge.stopping, weak=False)
    signals.worker_shutdown.connect(bridge.shutdown, weak=False)
    signals.worker_process_init.connect(bridge.process_started, weak=False)
    signals.worker_process_shutdown.connect(bridge.process_stopping, weak=False)
    return bridge
