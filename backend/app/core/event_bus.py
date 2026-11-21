"""Process-local events, without persistence or cross-worker delivery.

Register a namespaced event before subscribing; its Pydantic schema is optional.
Without a schema, data must be a dictionary. Caller is supplied by the emitter.
Emit awaits handlers in registration order, stopping on the first exception.
Handlers receive (event, data, caller), optionally keyword callerobject.
callerobject is passed by identity, never copied or serialized.
Sync handlers must be short/non-blocking. Emit after committing domain changes.
Subscriptions added during dispatch participate in the next emission only;
removed subscriptions are skipped. Cancellation propagates to the caller.
"""

import inspect
import logging
from collections.abc import Awaitable, Callable
from copy import deepcopy
from typing import Any

from pydantic import BaseModel

type EventData = BaseModel | dict[str, Any]
type Handler = Callable[..., Awaitable[None] | None]

logger = logging.getLogger(__name__)


class EventBus:
    def __init__(self) -> None:
        self._events: dict[str, type[BaseModel] | None] = {}
        self._handlers: dict[str, dict[object, tuple[Handler, bool]]] = {}

    def register(self, name: str, schema: type[BaseModel] | None = None) -> None:
        if not name or name.strip() != name or "." not in name:
            raise ValueError("Event names must be namespaced, e.g. notes.created")
        if schema is not None and (
            not isinstance(schema, type) or not issubclass(schema, BaseModel)
        ):
            raise TypeError("Event payload schema must be a Pydantic model")
        if name in self._events and self._events[name] is not schema:
            raise ValueError(f"Event already registered with another schema: {name}")
        self._events[name] = schema
        self._handlers.setdefault(name, {})

    def subscribe(self, name: str, handler: Handler) -> Callable[[], None]:
        if name not in self._events:
            raise ValueError(f"Unknown event: {name}")
        if not callable(handler):
            raise TypeError("Event handler must be callable")
        parameters = inspect.signature(handler).parameters
        accepts_object = "callerobject" in parameters or any(
            parameter.kind == inspect.Parameter.VAR_KEYWORD
            for parameter in parameters.values()
        )
        token = object()
        handlers = self._handlers[name]
        handlers[token] = (handler, accepts_object)

        def unsubscribe() -> None:
            handlers.pop(token, None)

        return unsubscribe

    async def emit(
        self,
        event: str,
        data: Any,
        caller: str | None = None,
        *,
        callerobject: object | None = None,
        continue_on_error: bool = False,
    ) -> None:
        if event not in self._events:
            raise ValueError(f"Unknown event: {event}")
        if caller is not None and not isinstance(caller, str):
            raise TypeError("Event caller must be a string or None")
        schema = self._events[event]
        payload: EventData
        if schema is None:
            if not isinstance(data, dict) or not all(
                isinstance(key, str) for key in data
            ):
                raise TypeError(
                    "Events without a schema require a dictionary with string keys"
                )
            payload = deepcopy(data)
        else:
            # Revalidate instances built without validation as well.
            payload = schema.model_validate(
                data.model_dump() if isinstance(data, BaseModel) else data
            )
        handlers = self._handlers[event]
        for token, (handler, accepts_object) in tuple(handlers.items()):
            if token not in handlers:
                continue
            try:
                kwargs = {"callerobject": callerobject} if accepts_object else {}
                result = handler(event, deepcopy(payload), caller, **kwargs)
                if inspect.isawaitable(result):
                    await result
            except Exception:
                if not continue_on_error:
                    raise
                logger.error("Event handler failed: %s", event)

    def scope(self) -> EventScope:
        return EventScope(self)


class EventScope:
    """Lifecycle-owned subscriptions; closing prevents further registrations."""

    def __init__(self, bus: EventBus) -> None:
        self._bus = bus
        self._subscriptions: list[Callable[[], None]] = []
        self._closed = False

    def register(self, name: str, schema: type[BaseModel] | None = None) -> None:
        self._check_open()
        self._bus.register(name, schema)

    def subscribe(self, name: str, handler: Handler) -> Callable[[], None]:
        self._check_open()
        unsubscribe = self._bus.subscribe(name, handler)
        self._subscriptions.append(unsubscribe)
        return unsubscribe

    async def emit(
        self,
        event: str,
        data: Any,
        caller: str | None = None,
        *,
        callerobject: object | None = None,
        continue_on_error: bool = False,
    ) -> None:
        self._check_open()
        await self._bus.emit(
            event,
            data,
            caller,
            callerobject=callerobject,
            continue_on_error=continue_on_error,
        )

    def _check_open(self) -> None:
        if self._closed:
            raise RuntimeError("Event scope is closed")

    def close(self) -> None:
        self._closed = True
        for unsubscribe in self._subscriptions:
            unsubscribe()
        self._subscriptions.clear()
