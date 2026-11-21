import logging
import sys
from contextvars import ContextVar
from typing import Any

from pythonjsonlogger.json import JsonFormatter

from app.core.config import AppSettings, get_app_settings

request_id_ctx: ContextVar[str | None] = ContextVar("request_id", default=None)


def get_request_id() -> str | None:
    return request_id_ctx.get()


def set_request_id(request_id: str | None) -> None:
    request_id_ctx.set(request_id)


def get_loglevel(value: str, default: int) -> int:
    level = logging.getLevelNamesMapping().get(value.upper())
    return level if level is not None else default


class CustomJsonFormatter(JsonFormatter):
    def add_fields(
        self,
        log_record: dict[str, Any],
        record: logging.LogRecord,
        message_dict: dict[str, Any],
    ) -> None:
        super().add_fields(log_record, record, message_dict)

        log_record["timestamp"] = self.formatTime(record, self.datefmt)
        log_record["level"] = record.levelname
        log_record["logger"] = record.name

        request_id = get_request_id()
        if request_id is not None:
            log_record["request_id"] = request_id

        if record.exc_info:
            exception_type = record.exc_info[0]
            log_record["exception_type"] = (
                exception_type.__name__ if exception_type else None
            )
            log_record["exception"] = self.formatException(record.exc_info)


def setup_logging(settings: AppSettings | None = None) -> None:
    if settings is None:
        settings = get_app_settings()

    log_level = get_loglevel(settings.LOG_LEVEL, logging.INFO)
    handler = logging.StreamHandler(sys.stdout)

    formatter: logging.Formatter
    if settings.LOG_FORMAT == "json":
        formatter = CustomJsonFormatter(
            "%(timestamp)s %(level)s %(name)s %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S%z",
        )
    else:
        formatter = logging.Formatter(
            "%(asctime)s %(levelname)s %(name)s %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S%z",
        )
    handler.setFormatter(formatter)

    root_logger = logging.getLogger()
    root_logger.setLevel(log_level)
    root_logger.handlers = [handler]

    logger_levels = {
        "uvicorn": log_level,
        "uvicorn.access": get_loglevel(
            settings.UVICORN_ACCESS_LOG_LEVEL, logging.WARNING
        ),
        "alembic": get_loglevel(settings.ALEMBIC_LOG_LEVEL, logging.WARNING),
        "sqlalchemy.engine": get_loglevel(
            settings.SQLALCHEMY_LOG_LEVEL, logging.WARNING
        ),
        "sqlalchemy.pool": get_loglevel(settings.SQLALCHEMY_LOG_LEVEL, logging.WARNING),
    }
    for name, level in logger_levels.items():
        logging.getLogger(name).setLevel(level)
