"""Explicit event bindings; callerobject stays in-process."""

from pydantic import BaseModel
from sqlmodel import select

from app.core.event_bus import EventBus
from app.modules.jobs import service
from app.modules.jobs.models import EventRule


class RuleReceiver:
    def __init__(self, bus: EventBus, sessions):
        self.bus = bus
        self.sessions = sessions
        self._subscriptions = {}

    @property
    def events(self) -> tuple[str, ...]:
        return tuple(self._subscriptions)

    def bind(self, event: str) -> None:
        """Modules may bind further registered events during startup."""
        if event not in self._subscriptions:
            self._subscriptions[event] = self.bus.subscribe(event, self.receive)

    def close(self) -> None:
        for unsubscribe in self._subscriptions.values():
            unsubscribe()
        self._subscriptions.clear()

    async def receive(self, event, data, caller=None) -> None:
        payload = data.model_dump(mode="json") if isinstance(data, BaseModel) else data
        async with self.sessions() as session:
            rules = (
                await session.exec(
                    select(EventRule).where(
                        EventRule.event == event, EventRule.enabled.is_(True)
                    )
                )
            ).all()
            # Persist all matching jobs in one transaction before dispatching any.
            jobs = []
            for rule in rules:
                if not all(
                    key in payload and payload[key] == value
                    for key, value in rule.conditions.items()
                ):
                    continue
                from app.modules.jobs.models import Job

                job = Job(
                    handler=rule.handler,
                    max_attempts=rule.max_attempts,
                    actor=caller,
                    payload=service.validate_payload(
                        rule.handler,
                        {
                            "config": rule.config,
                            "data": {"event": event, "data": payload, "caller": caller},
                        },
                    ),
                )
                session.add(job)
                jobs.append(job)
            if jobs:
                await service.commit(session)
            for job in jobs:
                await service.dispatch(session, job)
