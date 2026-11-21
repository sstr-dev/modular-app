"""Durable print history derived from live `PrinterState` reports.

Agents report state every few seconds; only accepted, version-matching reports
reach this module (via `agents.data_received`). A print is opened when a printer
starts printing and closed when it reports completion, cancellation or an error.
Progress-only updates are throttled to keep database writes low.
"""

import logging
import uuid
from datetime import UTC, datetime, timedelta

from pydantic import ValidationError
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core import domain_events
from app.core.database import SessionFactory, commit
from app.core.event_bus import EventBus, EventData, EventScope
from app.modules.agents import events as agent_events
from app.modules.printers.files.gcode import metadata_from_values
from app.modules.printers.models import Printer, PrintJob
from app.modules.printers.wire import PrinterMessage, PrinterState

logger = logging.getLogger(__name__)

# Minimum interval between progress-only writes of an open print.
PROGRESS_WRITE_INTERVAL = timedelta(seconds=30)
ACTIVE = {"printing", "paused"}
FINISHED = {"completed": "completed", "cancelled": "cancelled", "error": "failed"}
EVENT_FOR_STATE = {
    "completed": "printers.print_completed",
    "cancelled": "printers.print_cancelled",
    "failed": "printers.print_failed",
    "interrupted": "printers.print_failed",
}

type Transition = tuple[str, PrintJob]


def _update(job: PrintJob, state: PrinterState, observed: datetime) -> None:
    job.last_observed_at = observed
    job.message = state.message
    for name in ("progress", "print_duration", "estimated_duration"):
        value = getattr(state, name)
        if value is not None:
            setattr(job, name, value)
    if state.filament_used_mm is not None:
        job.filament_used_mm = state.filament_used_mm
    if state.file_metadata and job.file_metadata is None:
        metadata = metadata_from_values(state.file_metadata, job.filename)
        job.file_metadata = {
            key: getattr(metadata, key)
            for key in (
                "slicer",
                "printer_model",
                "filament_type",
                "estimated_seconds",
                "filament_used_mm",
                "filament_used_g",
                "tool_count",
                "tools",
            )
        }


def _close(job: PrintJob, outcome: str, observed: datetime) -> Transition:
    job.state = outcome
    job.finished_at = observed
    job.last_observed_at = observed
    return EVENT_FOR_STATE[outcome], job


async def record_state(
    session: AsyncSession, state: PrinterState
) -> tuple[Printer | None, list[Transition]]:
    """Apply one state report; the caller commits and publishes transitions."""
    printer = await session.get(Printer, uuid.UUID(state.printer_id))
    if printer is None or printer.version != state.printer_version:
        return None, []
    observed = datetime.fromisoformat(state.observed_at)
    job = (
        await session.exec(
            select(PrintJob)
            .where(
                PrintJob.printer_id == printer.id,
                col(PrintJob.finished_at).is_(None),
            )
            .order_by(col(PrintJob.started_at).desc())
            .limit(1)
        )
    ).first()
    if job is not None and _aware(job.last_observed_at) >= observed:
        return printer, []
    transitions: list[Transition] = []
    if state.state in ACTIVE:
        if job is not None and state.filename and job.filename != state.filename:
            transitions.append(_close(job, "interrupted", observed))
            job = None
        if job is None:
            started = observed - timedelta(seconds=state.print_duration or 0)
            job = PrintJob(
                printer_id=printer.id,
                filename=state.filename or "",
                state=state.state,
                started_at=started,
                last_observed_at=observed,
            )
            _update(job, state, observed)
            session.add(job)
            transitions.append(("printers.print_started", job))
            if state.state == "paused":
                transitions.append(("printers.print_paused", job))
        elif job.state != state.state:
            transitions.append(
                (
                    "printers.print_paused"
                    if state.state == "paused"
                    else "printers.print_resumed",
                    job,
                )
            )
            job.state = state.state
            _update(job, state, observed)
        elif observed - _aware(job.last_observed_at) >= PROGRESS_WRITE_INTERVAL or (
            state.file_metadata and job.file_metadata is None
        ):
            _update(job, state, observed)
    elif job is not None and state.state in FINISHED:
        _update(job, state, observed)
        transitions.append(_close(job, FINISHED[state.state], observed))
    elif job is not None and state.state == "idle":
        # Standby without a terminal state: the print ended unobserved.
        transitions.append(_close(job, "interrupted", observed))
    return printer, transitions


def _aware(value: datetime) -> datetime:
    # SQLite drops tzinfo; stored values are always UTC.
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def print_event(printer: Printer, job: PrintJob) -> domain_events.PrintEvent:
    return domain_events.PrintEvent(
        printer_id=printer.id,
        printer_name=printer.name,
        group=printer.group,
        job_id=job.id,
        filename=job.filename,
        state=job.state,
        message=job.message,
        progress=job.progress,
        print_duration=job.print_duration,
        filament_used_mm=job.filament_used_mm,
    )


class PrintTracker:
    """Subscribes to agent data and records prints; one instance per process."""

    def __init__(self, bus: EventBus, sessions: SessionFactory):
        self.bus = bus
        self.sessions = sessions
        self.scope: EventScope = bus.scope()
        agent_events.subscribe(
            self.scope, "agents.data_received", self.receive, message_type="event"
        )

    async def receive(
        self, _event: str, data: EventData, _caller: str | None = None
    ) -> None:
        if not isinstance(data, domain_events.AgentDataReceived):
            return
        payload = data.payload
        if payload.get("schema_version") != 1 or payload.get("kind") != "state":
            return
        try:
            state = PrinterMessage.validate_python(payload)
        except ValidationError:
            return
        if not isinstance(state, PrinterState):
            return
        try:
            async with self.sessions() as session:
                printer, transitions = await record_state(session, state)
                if printer is None:
                    return
                await commit(session)
                events = [
                    (name, print_event(printer, job)) for name, job in transitions
                ]
        except Exception as exc:
            # Never break agent ingestion because history could not be written.
            logger.error("Print tracking failed (%s)", type(exc).__name__)
            return
        for name, event in events:
            try:
                await self.bus.emit(
                    name, event, caller="printers", continue_on_error=True
                )
            except Exception:
                logger.error("Domain event handler failed: %s", name)

    def close(self) -> None:
        self.scope.close()
