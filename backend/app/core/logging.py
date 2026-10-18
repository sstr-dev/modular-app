import logging
import sys
from contextvars import ContextVar

from pythonjsonlogger import jsonlogger

from app.core.config import settings

request_id_ctx: ContextVar[str | None] = ContextVar("request_id", default=None)


def get_request_id() -> str | None:
    return request_id_ctx.get()


def set_request_id(request_id: str | None) -> None:
    request_id_ctx.set(request_id)


def get_loglevel(setting, default):
    return getattr(logging, setting.upper(), default)


class CustomJsonFormatter(jsonlogger.JsonFormatter):
    def add_fields(self, log_record, record, message_dict):
        super().add_fields(log_record, record, message_dict)

        log_record["timestamp"] = self.formatTime(record, self.datefmt)
        log_record["level"] = record.levelname
        log_record["logger"] = record.name

        request_id = get_request_id()
        if request_id:
            log_record["request_id"] = request_id

        if record.exc_info:
            log_record["exception_type"] = (
                record.exc_info[0].__name__ if record.exc_info[0] else None
            )

        if record.exc_info:
            log_record["exception"] = self.formatException(record.exc_info)


def setup_logging():

    log_level = get_loglevel(settings.LOG_LEVEL, logging.INFO)

    handler = logging.StreamHandler(sys.stdout)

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

    logging.getLogger("uvicorn").setLevel(log_level)

    uvicorn_access_level = get_loglevel(settings.UVICORN_ACCESS_LOG_LEVEL, logging.INFO)
    logging.getLogger("uvicorn.access").setLevel(uvicorn_access_level)

    alembic_level = get_loglevel(settings.ALEMBIC_LOG_LEVEL, logging.WARNING)
    logging.getLogger("alembic").setLevel(alembic_level)

    sqlalchemy_level = get_loglevel(settings.SQLALCHEMY_LOG_LEVEL, logging.WARNING)
    logging.getLogger("sqlalchemy.engine").setLevel(sqlalchemy_level)
    logging.getLogger("sqlalchemy.pool").setLevel(sqlalchemy_level)
