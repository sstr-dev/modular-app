"""Copying maintenance tasks and named task templates.

Both add tasks to several printers or assets at once. Added tasks count from
now; a subject that already has a task of the same name (case ignored) keeps
it, the new one is skipped.
"""

import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from pydantic import ConfigDict, Field, field_validator, model_validator
from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import commit
from app.core.datetime import get_datetime_utc
from app.core.exceptions import DomainError
from app.core.schemas import Schema
from app.modules.assets.models import Asset
from app.modules.maintenance.models import MaintenanceTask, MaintenanceTemplate
from app.modules.maintenance.service import (
    MAX_TASKS_PER_SUBJECT,
    MaintenanceTaskSpec,
    SubjectKind,
    check_fields,
    subject_column,
    subject_kind,
)
from app.modules.printers.models import Printer

MAX_TARGETS = 200
MAX_TEMPLATE_TASKS = 100
MAX_TEMPLATES = 200


class MaintenanceTemplateFields(Schema):
    model_config = ConfigDict(extra="forbid")

    kind: SubjectKind
    name: str = Field(min_length=1, max_length=128)
    tasks: list[MaintenanceTaskSpec] = Field(
        min_length=1, max_length=MAX_TEMPLATE_TASKS
    )

    @field_validator("name")
    @classmethod
    def nonblank_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Name must not be blank")
        return value.strip()

    @model_validator(mode="after")
    def unique_task_names(self) -> MaintenanceTemplateFields:
        names = [task.name.lower() for task in self.tasks]
        if len(set(names)) != len(names):
            raise ValueError("Task names in a template must be unique")
        return self


class MaintenanceTemplatePublic(Schema):
    id: uuid.UUID
    kind: SubjectKind
    name: str
    tasks: list[MaintenanceTaskSpec]
    created_at: datetime
    updated_at: datetime


class MaintenanceTargets(Schema):
    model_config = ConfigDict(extra="forbid")

    kind: SubjectKind
    ids: list[uuid.UUID] = Field(min_length=1, max_length=MAX_TARGETS)


class MaintenanceCopyInput(Schema):
    model_config = ConfigDict(extra="forbid")

    task_ids: list[uuid.UUID] = Field(min_length=1, max_length=MAX_TASKS_PER_SUBJECT)
    targets: MaintenanceTargets


class MaintenanceApplyInput(Schema):
    model_config = ConfigDict(extra="forbid")

    ids: list[uuid.UUID] = Field(
        min_length=1,
        max_length=MAX_TARGETS,
        description="Printers or assets, by the template's kind",
    )


class MaintenanceApplyResult(Schema):
    created: int = Field(description="Tasks added")
    skipped: int = Field(description="Tasks left out: the subject has one of that name")
    targets: int = Field(description="Printers or assets the tasks were added to")


def _fields(task: MaintenanceTask) -> MaintenanceTaskSpec:
    return MaintenanceTaskSpec.model_validate(
        task.model_dump(include=set(MaintenanceTaskSpec.model_fields))
    )


async def _check_targets(
    session: AsyncSession, kind: SubjectKind, ids: Sequence[uuid.UUID]
) -> list[uuid.UUID]:
    unique = list(dict.fromkeys(ids))
    model: Any = Printer if kind == "printer" else Asset
    found = set(
        (await session.exec(select(model.id).where(col(model.id).in_(unique)))).all()
    )
    if missing := [str(i) for i in unique if i not in found]:
        label = "Printer" if kind == "printer" else "Asset"
        raise DomainError(
            status_code=404, detail=f"{label} not found: {', '.join(missing[:5])}"
        )
    return unique


async def add_tasks(
    session: AsyncSession,
    kind: SubjectKind,
    ids: Sequence[uuid.UUID],
    tasks: Sequence[MaintenanceTaskSpec],
) -> dict[str, int]:
    """Add `tasks` to every printer or asset in `ids`, counting from now."""
    for task in tasks:
        check_fields(kind, task)
    targets = await _check_targets(session, kind, ids)
    column = subject_column(kind)
    existing: dict[uuid.UUID, set[str]] = {target: set() for target in targets}
    rows = (
        await session.exec(
            select(column, col(MaintenanceTask.name)).where(column.in_(targets))
        )
    ).all()
    for subject_id, name in rows:
        existing[subject_id].add(name.lower())
    created = skipped = 0
    touched = set()
    now = get_datetime_utc()
    for target in targets:
        names = existing[target]
        for fields in tasks:
            if fields.name.lower() in names:
                skipped += 1
                continue
            if len(names) >= MAX_TASKS_PER_SUBJECT:
                raise DomainError(status_code=409, detail="Too many maintenance tasks")
            row = MaintenanceTask.model_validate(fields.model_dump())
            if kind == "printer":
                row.printer_id = target
            else:
                row.asset_id = target
            row.last_done_at = now
            session.add(row)
            names.add(fields.name.lower())
            touched.add(target)
            created += 1
    await commit(session)
    return {"created": created, "skipped": skipped, "targets": len(touched)}


async def copy_tasks(
    session: AsyncSession, body: MaintenanceCopyInput
) -> tuple[list[MaintenanceTask], dict[str, int]]:
    """Copy tasks to other printers or assets (print hours and holding only
    to printers). Returns the source tasks too, for permission checks."""
    ids = list(dict.fromkeys(body.task_ids))
    sources = (
        await session.exec(
            select(MaintenanceTask)
            .where(col(MaintenanceTask.id).in_(ids))
            .order_by(col(MaintenanceTask.name))
        )
    ).all()
    if len(sources) != len(ids):
        raise DomainError(status_code=404, detail="Maintenance task not found")
    names = [task.name.lower() for task in sources]
    if len(set(names)) != len(names):
        raise DomainError(
            status_code=422, detail="Copy tasks with different names only"
        )
    result = await add_tasks(
        session,
        body.targets.kind,
        body.targets.ids,
        [_fields(task) for task in sources],
    )
    return list(sources), result


def source_kinds(tasks: Sequence[MaintenanceTask]) -> set[SubjectKind]:
    return {subject_kind(task) for task in tasks}


# Templates


async def list_templates(
    session: AsyncSession, kind: SubjectKind | None
) -> Sequence[MaintenanceTemplate]:
    query = select(MaintenanceTemplate).order_by(
        col(MaintenanceTemplate.kind), func.lower(col(MaintenanceTemplate.name))
    )
    if kind is not None:
        query = query.where(col(MaintenanceTemplate.kind) == kind)
    return (await session.exec(query)).all()


async def get_template(
    session: AsyncSession, template_id: uuid.UUID
) -> MaintenanceTemplate:
    template = await session.get(MaintenanceTemplate, template_id)
    if template is None:
        raise DomainError(status_code=404, detail="Maintenance template not found")
    return template


async def _check_name(
    session: AsyncSession, body: MaintenanceTemplateFields, own: uuid.UUID | None
) -> None:
    for task in body.tasks:
        check_fields(body.kind, task)
    other = (
        await session.exec(
            select(MaintenanceTemplate.id).where(
                col(MaintenanceTemplate.kind) == body.kind,
                func.lower(col(MaintenanceTemplate.name)) == body.name.lower(),
            )
        )
    ).first()
    if other is not None and other != own:
        raise DomainError(
            status_code=409, detail="A template with this name already exists"
        )


def _stored(body: MaintenanceTemplateFields) -> list[dict[str, Any]]:
    return [task.model_dump(mode="json") for task in body.tasks]


async def create_template(
    session: AsyncSession, body: MaintenanceTemplateFields
) -> MaintenanceTemplate:
    await _check_name(session, body, None)
    count = (await session.exec(select(func.count(col(MaintenanceTemplate.id))))).one()
    if count >= MAX_TEMPLATES:
        raise DomainError(status_code=409, detail="Too many maintenance templates")
    template = MaintenanceTemplate(kind=body.kind, name=body.name, tasks=_stored(body))
    session.add(template)
    await commit(session)
    await session.refresh(template)
    return template


async def update_template(
    session: AsyncSession,
    template: MaintenanceTemplate,
    body: MaintenanceTemplateFields,
) -> MaintenanceTemplate:
    if body.kind != template.kind:
        raise DomainError(
            status_code=422, detail="The kind of a template cannot change"
        )
    await _check_name(session, body, template.id)
    template.name = body.name
    template.tasks = _stored(body)
    template.updated_at = get_datetime_utc()
    session.add(template)
    await commit(session)
    await session.refresh(template)
    return template


async def delete_template(session: AsyncSession, template: MaintenanceTemplate) -> None:
    await session.delete(template)
    await commit(session)


async def apply_template(
    session: AsyncSession, template: MaintenanceTemplate, body: MaintenanceApplyInput
) -> dict[str, int]:
    kind: SubjectKind = "printer" if template.kind == "printer" else "asset"
    tasks = [MaintenanceTaskSpec.model_validate(task) for task in template.tasks]
    return await add_tasks(session, kind, body.ids, tasks)
