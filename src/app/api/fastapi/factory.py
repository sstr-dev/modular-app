"""Application assembly and resource lifecycle; imports have no startup side effects."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from a2wsgi import WSGIMiddleware
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.api.fastapi.workers import create_router as workers_router
from app.api.websocket.manager import ConnectionManager
from app.api.websocket.router import create_router as websocket_router
from app.api.websocket.rpc import RpcRegistry
from app.config.settings import Settings
from app.core.database.session import Database
from app.core.events.bus import EventBus
from app.core.events.transport import ValkeyEvents
from app.core.lifecycle.container import Container
from app.core.workers.registry import WorkerRegistry
from app.flask_app.factory import create_flask_app
from app.modules.registry import DatabaseRegistry, installed_modules, register_modules
from app.modules.tasks.domain import TaskDispatcher
from app.modules.tasks.service import TaskService
from app.modules.tasks.tracking import create_tracking
from app.tasks.celery_app import CeleryDispatcher, create_celery


class HealthResponse(BaseModel):
    """Process liveness, deliberately independent of dependency availability."""

    status: str = "ok"


class StatusResponse(BaseModel):
    """Expose enabled modules and configuration context without credentials."""

    environment: str
    modules: list[str]


def create_app(
    settings: Settings | None = None, dispatcher: TaskDispatcher | None = None
) -> FastAPI:
    """Compose isolated dependencies; migrations run only via explicit tooling."""
    settings = settings or Settings()
    modules = installed_modules(settings.modules)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        database = Database(settings.database_url)
        tracking = create_tracking(settings, database)
        celery = create_celery(settings) if dispatcher is None else None
        task_dispatcher = dispatcher if dispatcher is not None else CeleryDispatcher(celery)
        workers = WorkerRegistry(settings)
        events = EventBus()
        connections = ConnectionManager(settings.websocket_send_timeout)
        events.subscribe(connections.broadcast)
        transport = ValkeyEvents(settings.events_url) if settings.events_enabled else None
        listener = asyncio.create_task(transport.listen(events)) if transport else None
        application.state.container = Container(
            settings,
            database,
            events,
            connections,
            TaskService(tracking, task_dispatcher, transport or events),
            workers,
        )
        try:
            yield
        finally:
            if listener:
                listener.cancel()
                with suppress(asyncio.CancelledError):
                    await listener
            if transport:
                await transport.close()
            await workers.close()
            if tracking is not database:
                await tracking.close()
            await database.close()
            if celery:
                celery.close()

    application = FastAPI(title="Modular App", version="0.1.0", lifespan=lifespan)
    application.state.modules = {module.name: module for module in modules}
    application.state.database_registry = DatabaseRegistry(modules)
    register_modules(application, modules)
    application.include_router(websocket_router())
    application.include_router(workers_router())
    if settings.mount_flask:
        application.mount("/legacy", WSGIMiddleware(create_flask_app(settings)))  # type: ignore[arg-type]
    frontend = Path(__file__).resolve().parents[2] / "frontend"
    if settings.serve_frontend:
        application.mount("/static", StaticFiles(directory=frontend / "static"), name="static")

    @application.get("/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        return HealthResponse()

    @application.get("/api/v1/status", response_model=StatusResponse)
    async def status() -> StatusResponse:
        return StatusResponse(environment=settings.environment, modules=[m.name for m in modules])

    if settings.serve_frontend:

        @application.get("/", include_in_schema=False)
        async def frontend_index() -> FileResponse:
            return FileResponse(frontend / "index.html")

    application.state.rpc = RpcRegistry(application.routes, [module.name for module in modules])
    return application
