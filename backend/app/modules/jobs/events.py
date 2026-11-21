"""Explicit event bindings; callerobject stays in-process."""

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from time import monotonic
from typing import Any

from pydantic import BaseModel
from sqlmodel import col, select

from app.core.database import SessionFactory, commit
from app.core.event_bus import EventBus, EventData
from app.core.exceptions import DomainError
from app.modules.jobs import service
from app.modules.jobs.models import EventRule, Job

logger = logging.getLogger(__name__)

# Rule changes in other API processes become visible after at most this delay.
RULE_CACHE_SECONDS = 5.0


@dataclass(frozen=True)
class CachedRule:
    id: str
    conditions: dict[str, Any]
    handler: str
    config: dict[str, Any]
    max_attempts: int


class RuleReceiver:
    def __init__(
        self,
        bus: EventBus,
        sessions: SessionFactory,
        *,
        ttl: float = RULE_CACHE_SECONDS,
    ) -> None:
        self.bus = bus
        self.sessions = sessions
        self.ttl = ttl
        # event -> (bus unsubscribe, active binding tokens)
        self._bindings: dict[str, tuple[Callable[[], None], set[object]]] = {}
        self._rules: dict[str, tuple[CachedRule, ...]] = {}
        self._expires = 0.0
        self._generation = 0
        self._lock = asyncio.Lock()

    @property
    def events(self) -> tuple[str, ...]:
        return tuple(self._bindings)

    def bind(self, event: str) -> Callable[[], None]:
        """Bind a registered event; the returned callable releases this binding.

        Bindings are counted: the event stays bound until every binder released it.
        """
        token = object()
        if event not in self._bindings:
            self._bindings[event] = (self.bus.subscribe(event, self.receive), set())
        self._bindings[event][1].add(token)

        def unbind() -> None:
            binding = self._bindings.get(event)
            if binding is None or token not in binding[1]:
                return
            binding[1].discard(token)
            if not binding[1]:
                binding[0]()
                del self._bindings[event]

        return unbind

    def invalidate(self) -> None:
        """Reload rules on the next event (call after local rule changes)."""
        self._generation += 1
        self._expires = 0.0

    def close(self) -> None:
        for unsubscribe, _tokens in self._bindings.values():
            unsubscribe()
        self._bindings.clear()
        self.invalidate()

    async def _matching_rules(self, event: str) -> tuple[CachedRule, ...]:
        if monotonic() >= self._expires:
            async with self._lock:
                if monotonic() >= self._expires:
                    generation = self._generation
                    async with self.sessions() as session:
                        records = (
                            await session.exec(
                                select(EventRule)
                                .where(col(EventRule.enabled).is_(True))
                                .order_by(EventRule.id)
                            )
                        ).all()
                    rules: dict[str, list[CachedRule]] = {}
                    for record in records:
                        rules.setdefault(record.event, []).append(
                            CachedRule(
                                id=record.id,
                                conditions=dict(record.conditions or {}),
                                handler=record.handler,
                                config=dict(record.config or {}),
                                max_attempts=record.max_attempts,
                            )
                        )
                    self._rules = {key: tuple(value) for key, value in rules.items()}
                    # An invalidation during loading forces another reload.
                    if generation == self._generation:
                        self._expires = monotonic() + self.ttl
        return self._rules.get(event, ())

    async def receive(
        self, event: str, data: EventData, caller: str | None = None
    ) -> None:
        # Rule failures must never break the emitter or later event handlers.
        try:
            await self._receive(event, data, caller)
        except Exception as exc:
            # Do not log exception text: payloads or configs may contain secrets.
            logger.error("Event rules failed: %s (%s)", event, type(exc).__name__)

    async def _receive(self, event: str, data: EventData, caller: str | None) -> None:
        rules = await self._matching_rules(event)
        if not rules:
            return
        payload = data.model_dump(mode="json") if isinstance(data, BaseModel) else data
        jobs = []
        for rule in rules:
            if not all(
                key in payload and payload[key] == value
                for key, value in rule.conditions.items()
            ):
                continue
            try:
                job_payload = service.validate_payload(
                    rule.handler,
                    {
                        "config": rule.config,
                        "data": {"event": event, "data": payload, "caller": caller},
                    },
                )
            except DomainError:
                # E.g. handler removed or its config schema changed since saving.
                logger.warning("Event rule %s skipped: invalid job payload", rule.id)
                continue
            jobs.append(
                Job(
                    handler=rule.handler,
                    max_attempts=rule.max_attempts,
                    actor=caller,
                    payload=job_payload,
                )
            )
        if not jobs:
            return
        async with self.sessions() as session:
            # Persist all matching jobs in one transaction before dispatching any.
            session.add_all(jobs)
            await commit(session)
            for job in jobs:
                try:
                    await service.dispatch(session, job)
                except Exception as exc:
                    # The job stays queued and can be redispatched.
                    logger.error(
                        "Event rule job %s dispatch failed (%s)",
                        job.id,
                        type(exc).__name__,
                    )
