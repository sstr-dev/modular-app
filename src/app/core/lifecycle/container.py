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
    """Expose dependencies assembled and owned by one application lifespan.

    Usage:
        Retrieve with get_container(request.app) in framework adapters, then
        pass individual services to domain code. The container does not close
        resources itself; the assembling lifespan owns their cleanup.
    """

    settings: Settings
    database: Database
    events: EventBus
    connections: ConnectionManager
    tasks: TaskService
    workers: WorkerRegistry

    @property
    def datastore(self) -> DataStore:
        """Return a lightweight DataStore wrapper sharing this container's database."""
        return DataStore(self.database)


def get_container(application: FastAPI) -> Container:
    """Retrieve dependencies after the application lifespan has initialized them.

    Args:
        application: FastAPI instance whose state.container was set by startup.

    Returns:
        The existing lifespan-owned container, without creating resources.

    Raises:
        AttributeError: The application has no initialized container.
    """
    return cast(Container, application.state.container)
