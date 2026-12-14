"""Maintenance tasks of printers and assets and their due state.

A task is due when the print hours recorded since it was last done reach
`interval_hours` (printers only), or when `interval_days` have passed,
whichever comes first. Print hours are the summed `print_duration` of prints
started since `last_done_at` (a running print counts with its current duration).
"""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Self

from pydantic import ConfigDict, Field, field_validator, model_validator
from sqlmodel import and_, col, func, or_, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import commit
from app.core.datetime import get_datetime_utc
from app.core.exceptions import DomainError
from app.core.schemas import Schema
from app.modules.assets.models import Asset, AssetEvent, AssetExternalRef
from app.modules.maintenance.models import MaintenanceTask
from app.modules.printers import printer_log
from app.modules.printers.models import Printer, PrintJob
from app.modules.printers.service import get_printer
from app.modules.users.models import User

# Share of the interval from which a task shows as "soon".
SOON = 0.9
MAX_TASKS_PER_SUBJECT = 100
# Assets in these states need no maintenance.
INACTIVE_ASSET_STATES = ("retired", "disposed")

Status = Literal["ok", "soon", "due"]
SubjectKind = Literal["printer", "asset"]


class MaintenanceTaskSpec(Schema):
    """What a task is, without dates (also the task of a template)."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    name: str = Field(min_length=1, max_length=128)
    description: str = Field(default="", max_length=2000)
    interval_hours: float | None = Field(
        default=None,
        gt=0,
        le=100_000,
        description="Due after this many print hours (printers only)",
    )
    interval_days: int | None = Field(
        default=None, ge=1, le=3650, description="Due after this many days"
    )
    hold_when_due: bool = Field(
        default=False,
        description="Printers only: hold the printer when the task becomes due; "
        "automatic production dispatch skips it while the task is due",
    )

    @field_validator("name")
    @classmethod
    def nonblank_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Name must not be blank")
        return value.strip()

    @model_validator(mode="after")
    def some_interval(self) -> Self:
        if self.interval_hours is None and self.interval_days is None:
            raise ValueError("Set print hours, days or both")
        return self


class MaintenanceTaskFields(MaintenanceTaskSpec):
    last_done_at: datetime | None = Field(
        default=None,
        description="When the task was last done; default now (create) or "
        "unchanged (update)",
    )

    @field_validator("last_done_at")
    @classmethod
    def aware_past(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("Timestamp needs a time zone")
        if value > get_datetime_utc() + timedelta(minutes=5):
            raise ValueError("Last done must not be in the future")
        return value.astimezone(UTC)


class MaintenanceTaskPublic(Schema):
    id: uuid.UUID
    printer_id: uuid.UUID | None
    asset_id: uuid.UUID | None
    name: str
    description: str
    interval_hours: float | None
    interval_days: int | None
    hold_when_due: bool
    last_done_at: datetime
    created_at: datetime
    updated_at: datetime
    hours_used: float = Field(description="Print hours since last done")
    days_elapsed: float = Field(description="Days since last done")
    progress: float = Field(description="Largest share of an interval used (1 = due)")
    status: Status
    due_at: datetime | None = Field(description="When the day interval ends")
    hours_left: float | None = Field(description="Print hours until due")


class MaintenanceOverviewItem(MaintenanceTaskPublic):
    subject_kind: SubjectKind
    subject_name: str = Field(description="Printer or asset name")
    printer_held: bool | None = Field(
        description="Printer tasks: whether the printer is held"
    )


class MaintenanceDoneInput(Schema):
    model_config = ConfigDict(extra="forbid")

    note: str = Field(default="", max_length=2000)
    release: bool = Field(
        default=False,
        description="Printers only: release the printer if it is held "
        "(needs printers:operate)",
    )


def subject_kind(task: MaintenanceTask) -> SubjectKind:
    return "printer" if task.printer_id is not None else "asset"


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def evaluate(task: MaintenanceTask, hours: float, now: datetime) -> dict[str, Any]:
    """Due state of a task from its used print hours and the current time."""
    last_done = _aware(task.last_done_at)
    days = max(0.0, (now - last_done).total_seconds() / 86400)
    ratios = []
    if task.interval_hours:
        ratios.append(hours / task.interval_hours)
    if task.interval_days:
        ratios.append(days / task.interval_days)
    progress = max(ratios, default=0.0)
    status: Status = "due" if progress >= 1 else "soon" if progress >= SOON else "ok"
    return {
        "hours_used": round(hours, 2),
        "days_elapsed": round(days, 2),
        "progress": round(progress, 4),
        "status": status,
        "due_at": last_done + timedelta(days=task.interval_days)
        if task.interval_days
        else None,
        "hours_left": round(max(0.0, task.interval_hours - hours), 2)
        if task.interval_hours
        else None,
    }


async def print_hours(
    session: AsyncSession, tasks: Sequence[MaintenanceTask]
) -> dict[uuid.UUID, float]:
    """Print hours since each printer task was last done, summed in SQL."""
    ids = [task.id for task in tasks if task.printer_id is not None]
    if not ids:
        return {}
    query = (
        select(
            col(MaintenanceTask.id),
            func.coalesce(func.sum(col(PrintJob.print_duration)), 0.0),
        )
        .select_from(MaintenanceTask)
        .join(
            PrintJob,
            and_(
                col(PrintJob.printer_id) == col(MaintenanceTask.printer_id),
                col(PrintJob.started_at) >= col(MaintenanceTask.last_done_at),
            ),
            isouter=True,
        )
        .where(col(MaintenanceTask.id).in_(ids))
        .group_by(col(MaintenanceTask.id))
    )
    rows = (await session.exec(query)).all()
    return {task_id: float(seconds or 0) / 3600 for task_id, seconds in rows}


async def with_state(
    session: AsyncSession, tasks: Sequence[MaintenanceTask], now: datetime | None = None
) -> list[dict[str, Any]]:
    now = now or get_datetime_utc()
    hours = await print_hours(session, tasks)
    return [
        {**task.model_dump(), **evaluate(task, hours.get(task.id, 0.0), now)}
        for task in tasks
    ]


async def get_asset(session: AsyncSession, asset_id: uuid.UUID) -> Asset:
    asset = await session.get(Asset, asset_id)
    if asset is None:
        raise DomainError(status_code=404, detail="Asset not found")
    return asset


async def _check_subject(
    session: AsyncSession, kind: SubjectKind, subject_id: uuid.UUID
) -> None:
    if kind == "printer":
        await get_printer(session, subject_id)
    else:
        await get_asset(session, subject_id)


def subject_column(kind: SubjectKind) -> Any:
    return col(
        MaintenanceTask.printer_id if kind == "printer" else MaintenanceTask.asset_id
    )


async def list_tasks(
    session: AsyncSession, kind: SubjectKind, subject_id: uuid.UUID
) -> list[dict[str, Any]]:
    """Tasks of one printer or asset with their due state, most urgent first."""
    await _check_subject(session, kind, subject_id)
    tasks = (
        await session.exec(
            select(MaintenanceTask)
            .where(subject_column(kind) == subject_id)
            .order_by(col(MaintenanceTask.name), col(MaintenanceTask.id))
        )
    ).all()
    rows = await with_state(session, tasks)
    return sorted(rows, key=lambda row: -row["progress"])


async def get_task(session: AsyncSession, task_id: uuid.UUID) -> MaintenanceTask:
    task = await session.get(MaintenanceTask, task_id)
    if task is None:
        raise DomainError(status_code=404, detail="Maintenance task not found")
    return task


async def _one(session: AsyncSession, task: MaintenanceTask) -> dict[str, Any]:
    return (await with_state(session, [task]))[0]


def check_fields(kind: SubjectKind, body: MaintenanceTaskSpec) -> None:
    if kind == "asset" and body.interval_hours is not None:
        raise DomainError(
            status_code=422, detail="Print hours apply to printers only; use days"
        )
    if kind == "asset" and body.hold_when_due:
        raise DomainError(
            status_code=422, detail="Only printers can be held when a task is due"
        )


async def create_task(
    session: AsyncSession,
    kind: SubjectKind,
    subject_id: uuid.UUID,
    body: MaintenanceTaskFields,
) -> dict[str, Any]:
    await _check_subject(session, kind, subject_id)
    check_fields(kind, body)
    count = (
        await session.exec(
            select(func.count()).where(subject_column(kind) == subject_id)
        )
    ).one()
    if count >= MAX_TASKS_PER_SUBJECT:
        raise DomainError(status_code=409, detail="Too many maintenance tasks")
    task = MaintenanceTask.model_validate(body.model_dump(exclude={"last_done_at"}))
    if kind == "printer":
        task.printer_id = subject_id
    else:
        task.asset_id = subject_id
    if body.last_done_at is not None:
        task.last_done_at = body.last_done_at
    session.add(task)
    await commit(session)
    await session.refresh(task)
    return await _one(session, task)


async def update_task(
    session: AsyncSession, task: MaintenanceTask, body: MaintenanceTaskFields
) -> dict[str, Any]:
    check_fields(subject_kind(task), body)
    for name, value in body.model_dump(exclude={"last_done_at"}).items():
        setattr(task, name, value)
    if body.last_done_at is not None:
        task.last_done_at = body.last_done_at
    # A changed interval or date starts a new due period.
    task.due_notified_at = None
    task.updated_at = get_datetime_utc()
    session.add(task)
    await commit(session)
    await session.refresh(task)
    return await _one(session, task)


async def delete_task(session: AsyncSession, task: MaintenanceTask) -> None:
    await session.delete(task)
    await commit(session)


async def complete_task(
    session: AsyncSession,
    task: MaintenanceTask,
    body: MaintenanceDoneInput,
    actor: User,
    *,
    may_release: bool,
) -> dict[str, Any]:
    """Mark a task done now and record it in the printer log or asset history.

    With `release` (and `may_release`), a held printer is released as well.
    """
    if body.release and not may_release:
        raise DomainError(
            status_code=403, detail="Releasing the printer needs printers:operate"
        )
    task.last_done_at = get_datetime_utc()
    task.due_notified_at = None
    task.updated_at = task.last_done_at
    session.add(task)
    note = task.name + (f": {body.note.strip()}" if body.note.strip() else "")
    if task.printer_id is None:
        assert task.asset_id is not None
        await get_asset(session, task.asset_id)
        session.add(
            AssetEvent(
                asset_id=task.asset_id,
                kind="maintenance",
                note=note,
                actor_id=actor.id,
            )
        )
        await commit(session)
    else:
        printer = await get_printer(session, task.printer_id)
        # Commits the task together with the log entry.
        await printer_log.record_operation(
            session, printer, "maintenance", actor.email, note
        )
        await session.refresh(printer)
        if body.release and printer.is_held and printer.is_active:
            await printer_log.change_operation(
                session,
                printer.id,
                "release",
                actor.email,
                f"After maintenance: {task.name}",
            )
    await session.refresh(task)
    return await _one(session, task)


def active_subject() -> Any:
    """Tasks of active printers or assets in use (needs both outer joins)."""
    return or_(
        and_(
            col(MaintenanceTask.printer_id).is_not(None),
            col(Printer.is_active) == True,  # noqa: E712
        ),
        and_(
            col(MaintenanceTask.asset_id).is_not(None),
            col(Asset.status).not_in(INACTIVE_ASSET_STATES),
        ),
    )


# Upper bound of tasks the overview evaluates (due state needs print hours).
MAX_OVERVIEW_TASKS = 2000


async def _items(session: AsyncSession, *conditions: Any) -> list[dict[str, Any]]:
    """Tasks of active printers and assets in use matching `conditions`, with
    the subject's name, most urgent first."""
    query = (
        select(MaintenanceTask, Printer, Asset)
        .outerjoin(Printer, col(Printer.id) == col(MaintenanceTask.printer_id))
        .outerjoin(Asset, col(Asset.id) == col(MaintenanceTask.asset_id))
        .where(active_subject(), *conditions)
        .order_by(col(MaintenanceTask.id))
        .limit(MAX_OVERVIEW_TASKS)
    )
    rows = (await session.exec(query)).all()
    states = await with_state(session, [task for task, _, _ in rows])
    items = [
        {
            **state,
            "subject_kind": "printer" if printer else "asset",
            "subject_name": printer.name if printer else asset.name,
            "printer_held": printer.is_held if printer else None,
        }
        for (_task, printer, asset), state in zip(rows, states, strict=True)
    ]
    return sorted(
        items, key=lambda item: (-item["progress"], item["subject_name"].lower())
    )


async def overview(
    session: AsyncSession,
    kinds: Sequence[SubjectKind],
    statuses: Sequence[Status],
) -> list[dict[str, Any]]:
    """Tasks of active printers and assets in `kinds` with a status in
    `statuses`, most urgent first, with the subject's name."""
    if not kinds or not statuses:
        return []
    conditions = []
    if len(set(kinds)) == 1:
        conditions.append(subject_column(kinds[0]).is_not(None))
    items = await _items(session, *conditions)
    return [item for item in items if item["status"] in statuses]


async def linked_ids(
    session: AsyncSession, kind: SubjectKind, subject_id: uuid.UUID
) -> list[uuid.UUID]:
    """The asset linked to a printer, or the printers linked to an asset
    (asset links of the assets module, `system="internal"`)."""
    ref = col(AssetExternalRef.object_type) == "printer"
    query = select(AssetExternalRef).where(
        col(AssetExternalRef.system) == "internal", ref
    )
    if kind == "printer":
        query = query.where(
            col(AssetExternalRef.external_id) == str(subject_id),
            col(AssetExternalRef.asset_id).is_not(None),
        )
        return [r.asset_id for r in (await session.exec(query)).all() if r.asset_id]
    query = query.where(col(AssetExternalRef.asset_id) == subject_id)
    ids = []
    for row in (await session.exec(query)).all():
        try:
            ids.append(uuid.UUID(row.external_id))
        except ValueError:
            continue
    return ids


async def linked_tasks(
    session: AsyncSession, kind: SubjectKind, subject_id: uuid.UUID
) -> list[dict[str, Any]]:
    """Tasks of the other side of a printer–asset link (all states)."""
    await _check_subject(session, kind, subject_id)
    ids = await linked_ids(session, kind, subject_id)
    if not ids:
        return []
    other: SubjectKind = "asset" if kind == "printer" else "printer"
    return await _items(session, subject_column(other).in_(ids))


async def due_printers(
    session: AsyncSession, *, holding_only: bool = False
) -> set[uuid.UUID]:
    """Active printers with a due task (only tasks that hold, if asked)."""
    query = (
        select(MaintenanceTask)
        .join(Printer, col(Printer.id) == col(MaintenanceTask.printer_id))
        .where(Printer.is_active == True)  # noqa: E712
    )
    if holding_only:
        query = query.where(MaintenanceTask.hold_when_due == True)  # noqa: E712
    tasks = (await session.exec(query)).all()
    return {
        row["printer_id"]
        for row in await with_state(session, tasks)
        if row["status"] == "due"
    }
