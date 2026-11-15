"""Structured agent logs; WebSocket payloads require explicit redacted opt-in."""

import json
import logging
import os
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from urllib.parse import quote


class AgentFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "at": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for name in (
            "agent_id",
            "instance_id",
            "plugin",
            "revision",
            "error_type",
            "printer_id",
            "direction",
            "event",
            "message_type",
            "topic",
        ):
            if hasattr(record, name):
                entry[name] = str(getattr(record, name))
        if hasattr(record, "ws_payload"):
            entry["ws_payload"] = record.ws_payload
        if record.exc_info and record.exc_info[0]:
            entry["error_type"] = record.exc_info[0].__name__
        return json.dumps(entry, ensure_ascii=False)


class PrivateRotatingFileHandler(RotatingFileHandler):
    def _open(self):
        return open(
            self.baseFilename,
            self.mode,
            encoding=self.encoding,
            errors=self.errors,
            opener=lambda path, flags: os.open(path, flags, 0o600),
        )


class EventFilter(logging.Filter):
    def __init__(self, events: bool):
        super().__init__()
        self.events = events

    def filter(self, record: logging.LogRecord) -> bool:
        return bool(getattr(record, "event", None)) == self.events


class EventFileHandler(logging.Handler):
    def __init__(self, path: Path, max_bytes: int, backup_count: int):
        super().__init__()
        self.path = path
        self.max_bytes = max_bytes
        self.backup_count = backup_count

    def emit(self, record: logging.LogRecord) -> None:
        event = quote(str(record.event), safe=".-_")
        path = self.path.with_name(self.path.name.replace("{event}", event))
        try:
            handler = PrivateRotatingFileHandler(
                path,
                maxBytes=self.max_bytes,
                backupCount=self.backup_count,
                encoding="utf-8",
            )
            try:
                handler.setFormatter(self.formatter)
                handler.emit(record)
            finally:
                handler.close()
        except OSError:
            self.handleError(record)


def configure_logging(
    level: str = "INFO",
    *,
    log_file: Path | None = None,
    log_events_file: Path | None = None,
    log_console: bool = True,
    log_max_bytes: int = 10 * 1024 * 1024,
    log_backup_count: int = 5,
) -> None:
    handlers: list[logging.Handler] = []
    try:
        if log_console:
            handlers.append(logging.StreamHandler())
        for path in (log_file, log_events_file):
            if path is None:
                continue
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            if path == log_events_file and "{event}" in path.name:
                handler = EventFileHandler(path, log_max_bytes, log_backup_count)
                handler.addFilter(EventFilter(True))
                handlers.append(handler)
                continue
            # Log payloads may contain operational data; create private files.
            path.touch(mode=0o600, exist_ok=True)
            handler = PrivateRotatingFileHandler(
                path,
                maxBytes=log_max_bytes,
                backupCount=log_backup_count,
                encoding="utf-8",
            )
            handlers.append(handler)
            if path == log_events_file:
                handler.addFilter(EventFilter(True))
        for handler in handlers:
            handler.setFormatter(AgentFormatter())
            if log_events_file and not handler.filters:
                handler.addFilter(EventFilter(False))
    except OSError:
        for handler in handlers:
            handler.close()
        raise
    logging.basicConfig(level=level, handlers=handlers, force=True)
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
