"""Structured agent logs; application payloads and exception text are excluded."""

import json
import logging
from datetime import UTC, datetime


class AgentFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "at": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for name in ("agent_id", "instance_id", "plugin", "revision", "error_type"):
            if hasattr(record, name):
                entry[name] = str(getattr(record, name))
        if record.exc_info and record.exc_info[0]:
            entry["error_type"] = record.exc_info[0].__name__
        return json.dumps(entry, ensure_ascii=False)


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(AgentFormatter())
    logging.basicConfig(level=level, handlers=[handler], force=True)
    # Transport debug output may include credentials; never enable it via AGENT_LOG_LEVEL.
    for name in (
        "httpx",
        "httpx2",
        "httpcore",
        "websockets",
        "aiosqlite",
        "sqlalchemy.engine",
    ):
        logging.getLogger(name).setLevel(logging.WARNING)
