"""Start the configured worker: run `python -m app.workers.main` from backend/."""

import logging

from celery import signals

from app.core.config import get_app_settings
from app.core.logging import setup_logging
from app.workers.celery_app import celery_app
from app.workers.config import get_settings


def main() -> int:
    settings = get_settings()
    app_settings = get_app_settings()

    def configure_logging(**_: object) -> None:
        # A setup_logging receiver keeps Celery from replacing application handlers.
        setup_logging(app_settings)
        logging.getLogger(__name__).info(
            "Starting worker %s (context=%s, concurrency=%s)",
            settings.WORKER_NAME,
            settings.WORKER_CONTEXT,
            settings.WORKER_CONCURRENCY,
        )

    signals.setup_logging.connect(configure_logging, weak=False)
    return celery_app.worker_main(
        [
            "worker",
            "--pool=prefork",
            f"--hostname={settings.WORKER_NAME}",
            f"--concurrency={settings.WORKER_CONCURRENCY}",
            f"--loglevel={app_settings.LOG_LEVEL.upper()}",
        ]
    )


if __name__ == "__main__":
    raise SystemExit(main())
