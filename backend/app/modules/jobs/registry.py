"""Register identical handlers during API and worker startup; never import from input."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel


class RetryableJobError(Exception):
    """Transient failure eligible for the job retry policy."""


@dataclass(frozen=True)
class JobContext:
    id: str
    attempt: int
    actor: str | None


@dataclass(frozen=True)
class Handler:
    execute: Callable[[dict[str, Any], JobContext], Awaitable[dict[str, Any] | None]]
    config_schema: type[BaseModel]


handlers: dict[str, Handler] = {}


def register(name: str, handler: Handler) -> Callable[[], None]:
    if not name or len(name) > 100 or name in handlers:
        raise ValueError("Invalid or duplicate job handler")
    handlers[name] = handler

    def unregister() -> None:
        if handlers.get(name) is handler:
            del handlers[name]

    return unregister
