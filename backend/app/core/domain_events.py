"""Example domain events emitted after successful operations.

Attach the bus to session.info['event_bus'] for service calls outside HTTP.
These notifications are best-effort: handler failures cannot undo a committed
operation. Use durable jobs/outbox delivery for mandatory external effects.
"""

import logging
from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.datetime import get_datetime_utc
from app.core.event_bus import EventBus

logger = logging.getLogger(__name__)


class DomainEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    occurred_at: datetime = Field(default_factory=get_datetime_utc)


class UserLoggedIn(DomainEvent):
    user_id: UUID
    method: str = "password"


class ApplicationCreated(DomainEvent):
    app_id: str


class ApiKeyCreated(DomainEvent):
    api_key_id: int
    user_id: UUID


class UserUpdated(DomainEvent):
    user_id: UUID
    changed_fields: tuple[str, ...]


class AgentEvent(DomainEvent):
    agent_id: UUID
    agent_type: str


class AgentConfigUpdated(AgentEvent):
    revision: int


class AgentCommandSent(AgentEvent):
    command_id: UUID
    topic: str
    instance_id: UUID | None = None


class AgentDataReceived(AgentEvent):
    message_id: UUID
    message_type: str
    topic: str | None = None
    instance_id: UUID | None = None
    command_id: UUID | None = None
    status: str | None = None
    payload: dict[str, JsonValue]


class PrinterEvent(DomainEvent):
    printer_id: UUID
    printer_name: str
    group: str | None = None


class PrintEvent(PrinterEvent):
    """Print lifecycle derived from live state reports; best-effort."""

    job_id: UUID
    filename: str
    state: str
    message: str | None = None
    progress: float | None = None
    print_duration: float | None = None
    filament_used_mm: float | None = None


class PrinterOperation(PrinterEvent):
    """Operator action on a printer; actor is the user's email if known."""

    action: str
    actor: str | None = None
    note: str | None = None


class SpoolLow(PrinterEvent):
    """A spool assigned to a printer tool dropped to its low-stock threshold."""

    provider: str
    spool_id: int
    spool_name: str
    material: str | None = None
    tool: int = 0
    remaining_g: float
    threshold_g: float


class MaintenanceDue(PrinterEvent):
    """A recurring maintenance task of a printer reached its interval."""

    task_id: UUID
    task_name: str
    hours_used: float
    interval_hours: float | None = None
    days_elapsed: float
    interval_days: int | None = None
    held: bool = False


class AssetReminder(DomainEvent):
    """Something in asset management needs attention (stock, expiry, notice)."""

    subject_id: UUID
    title: str
    detail: str | None = None
    due_date: date | None = None


ASSET_REMINDERS = (
    "assets.consumable_low",
    "assets.license_expiring",
    "assets.contract_notice_due",
    "assets.contract_ending",
    "assets.warranty_ending",
    "assets.maintenance_due",
)


class ProductionEvent(DomainEvent):
    """Production progress; printer and dispatch fields are set where relevant."""

    project_id: UUID
    project_name: str
    part_id: UUID | None = None
    part_name: str | None = None
    printer_id: UUID | None = None
    printer_name: str | None = None
    dispatch_id: UUID | None = None
    filename: str | None = None
    good_qty: int | None = None
    completed_qty: int | None = None
    target_qty: int | None = None
    error: str | None = None
    actor: str | None = None


PRODUCTION_EVENTS = (
    "production.dispatched",
    "production.dispatch_failed",
    "production.awaiting_confirmation",
    "production.print_confirmed",
    "production.part_completed",
    "production.project_completed",
)

PRINT_EVENTS = (
    "printers.print_started",
    "printers.print_paused",
    "printers.print_resumed",
    "printers.print_completed",
    "printers.print_failed",
    "printers.print_cancelled",
)
PRINTER_OPERATION_EVENTS = (
    "printers.decommissioned",
    "printers.recommissioned",
    "printers.held",
    "printers.released",
    "printers.note_added",
    "printers.command_sent",
    "printers.material_changed",
    "printers.powered_off",
    "printers.offline",
    "printers.maintenance_done",
)

EVENTS: dict[str, type[DomainEvent]] = {
    "agents.config_updated": AgentConfigUpdated,
    "agents.command_sent": AgentCommandSent,
    "agents.data_received": AgentDataReceived,
    "auth.login_succeeded": UserLoggedIn,
    "apps.created": ApplicationCreated,
    "api_keys.created": ApiKeyCreated,
    "users.updated": UserUpdated,
    **dict.fromkeys(PRINT_EVENTS, PrintEvent),
    **dict.fromkeys(PRINTER_OPERATION_EVENTS, PrinterOperation),
    **dict.fromkeys(PRODUCTION_EVENTS, ProductionEvent),
    "printers.spool_low": SpoolLow,
    "printers.maintenance_due": MaintenanceDue,
    **dict.fromkeys(ASSET_REMINDERS, AssetReminder),
}


def register_events(bus: EventBus) -> None:
    """Declare the event names and their validated data contracts."""
    for name, schema in EVENTS.items():
        bus.register(name, schema)


async def publish(
    session: AsyncSession,
    event: str,
    data: DomainEvent,
    caller: str | None = None,
    *,
    callerobject: object | None = None,
) -> None:
    bus = session.info.get("event_bus")
    if bus is None:
        return
    try:
        await bus.emit(event, data, caller=caller, callerobject=callerobject)
    except Exception:
        # Do not log exception text: third-party handlers might include secrets.
        logger.error("Domain event handler failed: %s", event)
