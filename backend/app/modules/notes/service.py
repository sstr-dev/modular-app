import uuid
from typing import Any, Literal

from sqlalchemy import Text, cast, update
from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import commit
from app.core.datetime import get_datetime_utc
from app.core.exceptions import DomainError
from app.modules.notes.models import Note
from app.modules.notes.schemas import NoteInput, NoteUpdate
from app.modules.users.models import User


async def list_notes(
    session: AsyncSession,
    user: User,
    skip: int,
    limit: int,
    q: str,
    scope: Literal["all", "private", "shared"],
) -> dict[str, Any]:
    query = select(Note).where(
        (col(Note.owner_id) == user.id) | col(Note.is_shared).is_(True)
    )
    if scope != "all":
        query = query.where(col(Note.is_shared).is_(scope == "shared"))
    if q.strip():
        term = q.strip().lower()
        query = query.where(
            func.lower(col(Note.title)).contains(term, autoescape=True)
            | func.lower(col(Note.text)).contains(term, autoescape=True)
            | func.lower(cast(col(Note.tags), Text)).contains(term, autoescape=True)
        )
    count = (
        await session.exec(select(func.count()).select_from(query.subquery()))
    ).one()
    notes = (
        await session.exec(
            query.order_by(col(Note.updated_at).desc(), col(Note.id))
            .offset(skip)
            .limit(limit)
        )
    ).all()
    return {"data": notes, "count": count}


async def get_note(
    session: AsyncSession, user: User, note_id: uuid.UUID, *, lock: bool = False
) -> Note:
    query = select(Note).where(
        Note.id == note_id,
        (col(Note.owner_id) == user.id) | col(Note.is_shared).is_(True),
    )
    if lock:
        query = query.with_for_update()
    note = (await session.exec(query)).first()
    if note is None:
        raise DomainError(status_code=404, detail="Note not found")
    return note


async def create_note(session: AsyncSession, user: User, body: NoteInput) -> Note:
    note = Note.model_validate(body, update={"owner_id": user.id})
    session.add(note)
    await commit(session)
    await session.refresh(note)
    return note


async def update_note(
    session: AsyncSession, user: User, note_id: uuid.UUID, body: NoteUpdate
) -> Note:
    note = await get_note(session, user, note_id, lock=True)
    if note.revision != body.revision:
        raise DomainError(
            status_code=409,
            detail="Note changed. Reopen it before saving; your edits have not been applied.",
        )
    if note.owner_id != user.id and note.is_shared != body.is_shared:
        raise DomainError(
            status_code=403, detail="Only the owner can change note visibility"
        )
    result = await session.exec(
        update(Note)
        .where(col(Note.id) == note_id, col(Note.revision) == body.revision)
        .values(
            **body.model_dump(exclude={"revision"}),
            revision=body.revision + 1,
            updated_at=get_datetime_utc(),
        )
        .returning(Note)
    )
    updated = result.scalar_one_or_none()
    if updated is None:
        raise DomainError(
            status_code=409, detail="Note changed. Reopen it before saving."
        )
    await commit(session)
    await session.refresh(updated)
    return updated


async def delete_note(session: AsyncSession, user: User, note_id: uuid.UUID) -> None:
    note = await get_note(session, user, note_id, lock=True)
    if note.owner_id != user.id:
        raise DomainError(status_code=403, detail="Only the owner can delete a note")
    await session.delete(note)
    await commit(session)
