"""Run from backend/: python -m agent.main --help."""

import argparse
import asyncio
import contextlib
import logging
import signal
from pathlib import Path

import httpx2 as httpx
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from agent.config import AgentSettings, ConfigurationError, load_settings
from agent.database import Cache
from agent.logging import configure_logging
from agent.runtime import AgentRuntime

logger = logging.getLogger("agent.main")


async def main(settings: AgentSettings) -> None:
    """Own cache connections, module tasks and shutdown in one event loop."""
    task = asyncio.current_task()
    loop = asyncio.get_running_loop()
    with contextlib.suppress(NotImplementedError):
        if task:
            loop.add_signal_handler(signal.SIGTERM, task.cancel)
    logger.info("Agent starting")
    try:
        async with Cache(settings.cache_file) as cache:
            await AgentRuntime(settings, cache).run()
    finally:
        logger.info("Agent stopped")


def cli() -> None:
    parser = argparse.ArgumentParser(description="Run the outbound modular agent")
    parser.add_argument("--enrollment-file", type=Path)
    parser.add_argument("--credential-file", type=Path)
    parser.add_argument("--backend-url")
    parser.add_argument("--cache-file", type=Path)
    parser.add_argument("--log-level", choices=["DEBUG", "INFO", "WARNING", "ERROR"])
    parser.add_argument("--log-file", type=Path)
    parser.add_argument("--log-events-file", type=Path)
    parser.add_argument(
        "--log-console", action=argparse.BooleanOptionalAction, default=None
    )
    parser.add_argument("--log-max-bytes", type=int)
    parser.add_argument("--log-backup-count", type=int)
    args = parser.parse_args()
    configure_logging()
    try:
        options = {
            name: value
            for name in (
                "enrollment_file",
                "credential_file",
                "backend_url",
                "cache_file",
                "log_level",
                "log_file",
                "log_events_file",
                "log_console",
                "log_max_bytes",
                "log_backup_count",
            )
            if (value := getattr(args, name)) is not None
        }
        settings = load_settings(
            force_enrollment=args.enrollment_file is not None, **options
        )
        configure_logging(
            settings.log_level,
            **settings.model_dump(
                include={
                    "log_file",
                    "log_events_file",
                    "log_console",
                    "log_max_bytes",
                    "log_backup_count",
                }
            ),
        )
        asyncio.run(main(settings))
    except KeyboardInterrupt, asyncio.CancelledError:
        pass
    except ValidationError as exc:
        fields = ", ".join(
            f"{'.'.join(map(str, error['loc'])) or 'settings'} ({error['type']})"
            for error in exc.errors(
                include_input=False, include_context=False, include_url=False
            )
        )
        logger.error("Invalid agent configuration: %s", fields)
        raise SystemExit(1) from None
    except ConfigurationError as exc:
        logger.error("Agent configuration error: %s", exc)
        raise SystemExit(1) from None
    except (ValueError, OSError, httpx.HTTPError, KeyError, SQLAlchemyError) as exc:
        logger.error("Agent startup failed", extra={"error_type": type(exc).__name__})
        raise SystemExit(1) from None


if __name__ == "__main__":
    cli()
