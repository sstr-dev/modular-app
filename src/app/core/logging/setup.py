"""Standard-library JSON logging with no configuration side effects on import."""

import json
import logging
from datetime import UTC, datetime


class JsonFormatter(logging.Formatter):
    """Emit searchable fields without dumping payloads or configuration secrets."""

    def format(self, record: logging.LogRecord) -> str:
        """Serialize a log event and optional application task identifier."""
        data: dict[str, object] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if hasattr(record, "task_id"):
            data["task_id"] = record.task_id
        if record.exc_info:
            data["exception_type"] = record.exc_info[0].__name__ if record.exc_info[0] else None
        return json.dumps(data)


def configure_logging() -> None:
    """Configure the process root logger at its explicit entry point."""
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
