"""Typed notes API using the reusable DataStore-backed service."""

from collections.abc import Iterator
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from app.api.fastapi.navigation import check_write_origin
from app.core.lifecycle.container import get_container
from app.modules.notes.service import Note, NoteInput, NoteService


def service(request: Request) -> Iterator[NoteService]:
    try:
        yield NoteService(get_container(request.app).datastore)
    except KeyError as error:
        raise HTTPException(404, "Note not found") from error
    except ValueError as error:
        raise HTTPException(409, "Invalid note data in DataStore") from error


Service = Annotated[NoteService, Depends(service)]


def create_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1/notes", tags=["notes"])

    @router.get("", response_model=list[Note])
    async def list_notes(notes: Service) -> list[Note]:
        return await notes.list_notes()

    @router.get("/{note_id}", response_model=Note)
    async def get_note(note_id: UUID, notes: Service) -> Note:
        return await notes.get(note_id)

    @router.post("", response_model=Note, status_code=201)
    async def create_note(data: NoteInput, request: Request, notes: Service) -> Note:
        check_write_origin(request)
        return await notes.create(data)

    @router.put("/{note_id}", response_model=Note)
    async def update_note(
        note_id: UUID, data: NoteInput, request: Request, notes: Service
    ) -> Note:
        check_write_origin(request)
        return await notes.update(note_id, data)

    @router.delete("/{note_id}", status_code=204)
    async def delete_note(note_id: UUID, request: Request, notes: Service) -> Response:
        check_write_origin(request)
        await notes.delete(note_id)
        return Response(status_code=204)

    return router
