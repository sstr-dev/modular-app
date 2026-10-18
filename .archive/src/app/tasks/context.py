"""Optional application contexts for tasks executed in dedicated Celery processes."""

import asyncio
from concurrent.futures import Future, ThreadPoolExecutor
from contextvars import ContextVar
from typing import Any

from celery import Task
from fastapi import FastAPI

from app.config.settings import Settings

_fastapi_app: ContextVar[FastAPI] = ContextVar("task_fastapi_app")


def current_fastapi_app() -> FastAPI:
    """Return the task application; its async resources belong to task_loop."""
    return _fastapi_app.get()


def contextual_task(settings: Settings) -> type[Task]:
    """Keep Celery request state on its execution thread in every context."""

    class ContextTask(Task):  # type: ignore[misc]
        abstract = True

        def __call__(self, *args: Any, **kwargs: Any) -> Any:
            if settings.worker_context == "flask":
                from app.flask_app.factory import create_flask_app

                with create_flask_app(settings).app_context():
                    return self.run(*args, **kwargs)
            if settings.worker_context == "fastapi":
                return self._run_fastapi(args, kwargs)
            return self.run(*args, **kwargs)

        def _run_fastapi(self, args: tuple[Any, ...], kwargs: dict[str, Any]) -> Any:
            from app.api.fastapi.factory import create_app

            ready: Future[tuple[FastAPI, asyncio.AbstractEventLoop, asyncio.Event]] = Future()

            async def lifecycle() -> None:
                try:
                    application = create_app(settings.model_copy(update={"mount_flask": False}))
                    async with application.router.lifespan_context(application):
                        stop = asyncio.Event()
                        loop = asyncio.get_running_loop()
                        application.state.task_loop = loop
                        ready.set_result((application, loop, stop))
                        await stop.wait()
                except BaseException as error:
                    if not ready.done():
                        ready.set_exception(error)
                    raise

            # Preserve Celery's thread-local request and current_task in self.run.
            with ThreadPoolExecutor(max_workers=1) as executor:
                lifetime = executor.submit(lambda: asyncio.run(lifecycle()))
                application, loop, stop = ready.result()
                token = _fastapi_app.set(application)
                try:
                    return self.run(*args, **kwargs)
                finally:
                    _fastapi_app.reset(token)
                    loop.call_soon_threadsafe(stop.set)
                    lifetime.result()

    return ContextTask
