"""Reusable notes operations; each UUID identifies one JSON DataStore item."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.database.datastore import DataStore


class NoteInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=200)
    text: str = Field(default="", max_length=100000)
    tags: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Title must not be blank")
        return value.strip()

    @field_validator("tags")
    @classmethod
    def validate_tags(cls, values: list[str]) -> list[str]:
        tags = list(dict.fromkeys(value.strip() for value in values if value.strip()))
        if any(len(tag) > 50 for tag in tags):
            raise ValueError("Tags must have at most 50 characters")
        return tags


class StoredNote(NoteInput):
    updated_at: datetime


class Note(StoredNote):
    id: UUID


class NoteService:
    """Store notes in the reserved 'notes' namespace without module tables.

    Instantiate with DataStore(database) in core, modules or workers. Updates
    replace the whole note; concurrent edits use last-write-wins semantics.
    """

    namespace = "notes"

    def __init__(self, store: DataStore) -> None:
        self.store = store

    async def list_notes(self) -> list[Note]:
        values = await self.store.get_namespace(self.namespace)
        notes = [Note(id=UUID(key), **StoredNote.model_validate(value).model_dump())
                 for key, value in values.items()]
        return sorted(notes, key=lambda note: note.updated_at, reverse=True)

    async def get(self, note_id: UUID) -> Note:
        value = await self.store.get_item(self.namespace, str(note_id))
        return Note(id=note_id, **StoredNote.model_validate(value).model_dump())

    async def create(self, data: NoteInput) -> Note:
        return await self._save(uuid4(), data)

    async def update(self, note_id: UUID, data: NoteInput) -> Note:
        await self.get(note_id)
        return await self._save(note_id, data)

    async def _save(self, note_id: UUID, data: NoteInput) -> Note:
        stored = StoredNote(**data.model_dump(), updated_at=datetime.now(UTC))
        await self.store.set_item(self.namespace, str(note_id), stored.model_dump(mode="json"))
        return Note(id=note_id, **stored.model_dump())

    async def delete(self, note_id: UUID) -> None:
        if not await self.store.delete_item(self.namespace, str(note_id)):
            raise KeyError(note_id)
