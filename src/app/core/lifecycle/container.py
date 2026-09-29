"""Typed application dependencies owned by one FastAPI lifespan."""

from dataclasses import dataclass
from typing import cast

from fastapi import FastAPI

from app.api.websocket.manager import ConnectionManager
from app.config.settings import Settings
from app.core.database.datastore import DataStore
from app.core.database.session import Database
from app.core.events.bus import EventBus
from app.core.workers.registry import WorkerRegistry
from app.modules.tasks.service import TaskService


@dataclass(frozen=True)
class Container:
    """Expose explicitly assembled dependencies without process-wide singletons."""

    settings: Settings
    database: Database
    events: EventBus
    connections: ConnectionManager
    tasks: TaskService
    workers: WorkerRegistry

    @property
    def datastore(self) -> DataStore:
        """Shared persistent JSON helpers for core and modules."""
        return DataStore(self.database)


def get_container(application: FastAPI) -> Container:
    """Retrieve lifespan-owned dependencies at framework adapter boundaries."""
    return cast(Container, application.state.container)
