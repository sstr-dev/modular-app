"""Isolated application process used by the dependency-free Chromium integration test."""

import asyncio
import io
import json
import socket
import sys
import zipfile
from pathlib import Path
from uuid import UUID

import uvicorn
from sqlalchemy import create_engine

from app.api.fastapi.factory import create_app
from app.config.settings import Settings
from app.core.auth.models import AuthControl
from app.core.auth.service import AuthService
from app.core.database.session import Database
from app.core.events.bus import EventBus
from app.modules.registry import registered_metadata
from app.modules.tasks.domain import TaskPayload
from app.modules.tasks.execution import TaskExecutor
from app.modules.webapps.service import AppManager

root = Path(sys.argv[1])
settings = Settings(
    _env_file=None,
    auth_enabled="--auth" in sys.argv, auth_cookie_secure=False,
    database_url=f"sqlite+aiosqlite:///{root / 'test.db'}",
    webapps_root=root / "apps",
    events_enabled=False,
    worker_registry_enabled=False,
    task_tracking_backend="database",
)
engine = create_engine(f"sqlite:///{root / 'test.db'}")
registered_metadata(settings).create_all(engine)
engine.dispose()


async def seed() -> None:
    database = Database(settings.database_url)
    manager = AppManager(database, settings.webapps_root)
    try:
        if settings.auth_enabled:
            async with database.transaction() as session:
                session.add(AuthControl(id=1, version=0))
            await AuthService(database).bootstrap("admin", "browser-test-password")
        for slug in ("alpha", "beta"):
            payload = io.BytesIO()
            with zipfile.ZipFile(payload, "w") as archive:
                archive.writestr(
                    "index.html", "<input id='note'><script>window.marker=Math.random()</script>"
                )
            path = root / f"{slug}.zip"
            await asyncio.to_thread(path.write_bytes, payload.getvalue())
            await manager.import_zip(slug, slug.title(), path)
    finally:
        await database.close()


asyncio.run(seed())


class Dispatcher:
    async def dispatch(self, task_id: UUID, payload: TaskPayload) -> None:
        database = Database(settings.database_url)
        try:
            await TaskExecutor(database, EventBus()).execute(task_id, payload)
        finally:
            await database.close()


application = create_app(settings, Dispatcher())
sock = socket.socket()
sock.bind(("127.0.0.1", 0))
print(json.dumps({"port": sock.getsockname()[1]}), flush=True)
server = uvicorn.Server(uvicorn.Config(application, log_level="error"))
server.run(sockets=[sock])
