"""Datastore identifiers and API payloads."""

from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, JsonValue


def validate_name(value: str) -> str:
    """Keep helper and HTTP identifier constraints consistent without rewriting keys."""
    if not value.strip() or len(value) > 255 or "\x00" in value:
        raise ValueError("Names must contain 1-255 characters and no NUL characters")
    return value


Name = Annotated[str, AfterValidator(validate_name)]


class ItemInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    namespace: Name
    key: Name
    value: JsonValue


class ItemResponse(BaseModel):
    namespace: str
    key: str | None
    value: JsonValue


class NamespaceResponse(BaseModel):
    namespaces: list[str]


class DeleteResponse(BaseModel):
    count: int
