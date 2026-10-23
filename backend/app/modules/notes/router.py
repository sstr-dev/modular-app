import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query

from app.core.dependencies import SessionDep
from app.core.exceptions import DomainError
from app.core.schemas import ErrorResponse, Message
from app.modules.notes import service
from app.modules.notes.schemas import NoteInput, NotePublic, NotesPublic, NoteUpdate
from app.modules.rbac.dependencies import require_permission
from app.modules.users.models import User

ReadNotes = Annotated[User, Depends(require_permission("notes:read"))]
WriteNotes = Annotated[User, Depends(require_permission("notes:write"))]
DeleteNotes = Annotated[User, Depends(require_permission("notes:delete"))]
router = APIRouter(
    prefix="/notes",
    tags=["notes"],
    responses={
        401: {
            "model": ErrorResponse,
            "description": "Authentication required or invalid credentials",
        },
        403: {
            "model": ErrorResponse,
            "description": "Missing Notes permission or operation restricted to the creator",
        },
    },
    dependencies=[Depends(require_permission("notes:read"))],
)


@router.get("/", response_model=NotesPublic)
async def read_notes(
    session: SessionDep,
    user: ReadNotes,
    skip: Annotated[
        int, Query(ge=0, description="Number of matching notes to skip")
    ] = 0,
    limit: Annotated[
        int, Query(ge=1, le=100, description="Maximum number of notes returned")
    ] = 20,
    q: Annotated[
        str,
        Query(
            max_length=200,
            description="Case-insensitive substring search in title, text and tags; whitespace is trimmed",
        ),
    ] = "",
    scope: Annotated[
        Literal["all", "private", "shared"],
        Query(
            description="all: own private and all shared notes; private: own private notes; shared: all shared notes"
        ),
    ] = "all",
) -> Any:
    """List accessible notes, newest update first.

    Requires `notes:read`. Private notes belonging to other users are always
    excluded, including for superusers. `count` is the filtered total before
    pagination. Shared means visible to authenticated users with Notes access,
    not publicly accessible without authentication.
    """
    return await service.list_notes(session, user, skip, limit, q, scope)


@router.get(
    "/{note_id}",
    response_model=NotePublic,
    responses={
        404: {
            "model": ErrorResponse,
            "description": "Note missing or private to another user",
        }
    },
)
async def read_note(note_id: uuid.UUID, session: SessionDep, user: ReadNotes) -> Any:
    """Read one owned private or shared note.

    Requires `notes:read`. Other users' private notes return 404, even for
    superusers. Use the returned `revision` when updating this note.
    """
    try:
        return await service.get_note(session, user, note_id)
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.post("/", response_model=NotePublic, status_code=201)
async def create_note(body: NoteInput, session: SessionDep, user: WriteNotes) -> Any:
    """Create a private or shared note owned by the authenticated user.

    Requires `notes:read` and `notes:write`. Notes are private by default.
    Set `is_shared=true` to allow users with Notes access to read the note and
    users with write permission to edit its content. Ownership cannot be supplied
    or transferred. Returns the stored note with its initial revision and dates.
    """
    try:
        return await service.create_note(session, user, body)
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.put(
    "/{note_id}",
    response_model=NotePublic,
    responses={
        404: {
            "model": ErrorResponse,
            "description": "Note missing or private to another user",
        },
        409: {
            "model": ErrorResponse,
            "description": "Revision conflict; fetch the current note before retrying",
        },
    },
)
async def update_note(
    note_id: uuid.UUID, body: NoteUpdate, session: SessionDep, user: WriteNotes
) -> Any:
    """Replace an accessible note's content using its current revision.

    Requires `notes:read` and `notes:write`. Users may edit their own notes and
    shared notes; only the creator can change `is_shared`. Send all editable
    fields: omitted text, tags and visibility use their schema defaults.
    A successful update increments `revision` and refreshes `updated_at`.
    A stale revision returns 409 without applying the submitted changes.
    """
    try:
        return await service.update_note(session, user, note_id, body)
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.delete(
    "/{note_id}",
    response_model=Message,
    responses={
        404: {
            "model": ErrorResponse,
            "description": "Note missing or private to another user",
        }
    },
)
async def delete_note(
    note_id: uuid.UUID, session: SessionDep, user: DeleteNotes
) -> Message:
    """Permanently delete a note owned by the authenticated user.

    Requires `notes:read` and `notes:delete`. Only the creator can delete a note,
    including shared notes; superusers do not bypass ownership. Returns a
    confirmation message. Deleted notes cannot be restored through this API.
    """
    try:
        await service.delete_note(session, user, note_id)
        return Message(message="Note deleted")
    except DomainError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
