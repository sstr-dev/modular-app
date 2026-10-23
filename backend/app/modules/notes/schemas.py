import uuid
from datetime import datetime

from pydantic import ConfigDict, Field, field_validator

from app.core.schemas import Schema


class NoteInput(Schema):
    """Editable note fields; plain text only, with creator-controlled visibility."""

    model_config = ConfigDict(extra="forbid")
    title: str = Field(
        min_length=1,
        max_length=200,
        description="Title, trimmed on save; whitespace-only titles are rejected",
        examples=["Project ideas"],
    )
    text: str = Field(
        default="",
        max_length=100000,
        description="Plain-text content; not interpreted as HTML",
        examples=["Discuss the next release."],
    )
    tags: list[str] = Field(
        default_factory=list,
        max_length=20,
        description="Up to 20 tags, each at most 50 characters; trimmed, empty entries removed and duplicates collapsed",
        examples=[["ideas", "project"]],
    )
    is_shared: bool = Field(
        default=False,
        description="False: private to creator. True: readable by users with notes:read and editable with notes:write. Only creator may change visibility.",
    )

    @field_validator("title")
    @classmethod
    def title_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Title must not be blank")
        return value.strip()

    @field_validator("tags")
    @classmethod
    def normalize_tags(cls, values: list[str]) -> list[str]:
        values = list(dict.fromkeys(value.strip() for value in values if value.strip()))
        if any(len(value) > 50 for value in values):
            raise ValueError("Tags must have at most 50 characters")
        return values


class NoteUpdate(NoteInput):
    """Full replacement plus optimistic concurrency check."""

    revision: int = Field(
        ge=1,
        description="Current revision returned by the read endpoint; stale values cause HTTP 409",
        examples=[1],
    )


class NotePublic(NoteInput):
    id: uuid.UUID
    owner_id: uuid.UUID = Field(
        description="Immutable ID of the user who created the note"
    )
    revision: int = Field(
        description="Starts at 1 and increases with every successful update"
    )
    created_at: datetime = Field(description="Creation timestamp in UTC")
    updated_at: datetime = Field(
        description="Last successful modification timestamp in UTC"
    )


class NotesPublic(Schema):
    data: list[NotePublic]
    count: int = Field(description="Total accessible matches before pagination")
