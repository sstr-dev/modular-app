"""Start one scheduler per deployment: python -m app.workers.beat from backend/."""

from pathlib import Path

from celery import signals

from app.core.config import get_app_settings
from app.core.logging import setup_logging
from app.workers.celery_app import celery_app


def main() -> int:
    settings = get_app_settings()
    state = Path(__file__).resolve().parents[2] / "data" / "celery"
    state.mkdir(parents=True, exist_ok=True)

    def configure_logging(**_: object) -> None:
        setup_logging(settings)

    signals.setup_logging.connect(configure_logging, weak=False)
    return celery_app.start(
        [
            "beat",
            f"--loglevel={settings.LOG_LEVEL.upper()}",
            f"--schedule={state / 'beat-schedule'}",
            f"--pidfile={state / 'beat.pid'}",
        ]
    )


if __name__ == "__main__":
    raise SystemExit(main())
