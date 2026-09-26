"""Worker entry point loading configured module adapters at startup."""

from uuid import uuid4

from celery import Celery

from app.config.settings import Settings
from app.core.logging.setup import configure_logging
from app.modules.registry import installed_modules
from app.tasks.celery_app import create_celery
from app.tasks.context import contextual_task
from app.workers.presence import WorkerPresence


def build_worker(settings: Settings) -> Celery:
    """Validate all module descriptors before configuring role-specific hooks."""
    modules = installed_modules(settings.modules, role="worker")
    application = create_celery(settings)
    application.Task = contextual_task(settings)
    application.conf.worker_instance_id = str(uuid4())
    application.conf.worker_presence_settings = settings.model_dump(
        include={
            "worker_registry_enabled",
            "worker_metadata_persist",
            "database_url",
            "worker_metadata",
            "worker_context",
            "worker_queues",
            "worker_registry_url",
            "worker_registry_prefix",
            "worker_heartbeat_seconds",
            "worker_ttl_seconds",
            "worker_retention_seconds",
        }
    )
    application.conf.loaded_modules = [module.name for module in modules]
    if settings.worker_registry_enabled:
        application.steps["worker"].add(WorkerPresence)
    for module in modules:
        if module.register_worker is not None:
            module.register_worker(application, settings)
    if settings.worker_tasks is not None:
        allowed = set(settings.worker_tasks)
        registered = {name for name in application.tasks if not name.startswith("celery.")}
        missing = allowed - registered
        if missing:
            raise ValueError(f"Configured worker tasks are not registered: {sorted(missing)}")
        for name in registered - allowed:
            application.tasks.pop(name)
    return application


def main() -> None:
    """Start a worker with conservative SQLite development concurrency."""
    settings = Settings()
    configure_logging()
    application = build_worker(settings)
    application.worker_main(
        [
            "worker",
            "--loglevel=INFO",
            "--pool=prefork",
            f"--queues={','.join(settings.worker_queues)}",
            f"--concurrency={settings.worker_concurrency}",
            f"--hostname={settings.worker_name}",
        ]
    )


if __name__ == "__main__":
    main()
