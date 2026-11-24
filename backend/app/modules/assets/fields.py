"""Custom field definitions (`extra_fields`) and validation of their values.

Asset types carry their definitions; other entities use a `CustomFieldSet`.
Values are stored as JSON next to the row. Unknown keys are rejected, so a
client sends only the fields that are currently defined.

Empty values are filled on every save: first from the caller's `fallback`
(the asset model's defaults), then from the field's own `default`. So a field
with a default cannot stay empty, and existing rows get the default the next
time they are saved.
"""

import math
from datetime import date
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import ConfigDict, Field, model_validator

from app.core.exceptions import DomainError
from app.core.schemas import Schema

FieldType = Literal["text", "number", "bool", "date", "select", "multiselect", "url"]
MAX_FIELDS = 100
MAX_TEXT = 2000


class FieldDefinition(Schema):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    label: str = Field(min_length=1, max_length=128)
    type: FieldType = "text"
    required: bool = False
    options: list[str] = Field(default_factory=list, max_length=200)
    unit: str | None = Field(default=None, max_length=16)
    help: str | None = Field(default=None, max_length=500)
    # Category for display (free text; forms and detail pages group by it).
    group: str | None = Field(default=None, max_length=64)
    # Must be a valid value of this field (checked below); None = no default.
    default: Any = None

    @model_validator(mode="after")
    def check_options(self) -> FieldDefinition:
        if self.type in ("select", "multiselect"):
            if not self.options:
                raise ValueError(f"Field '{self.key}' needs options")
            if len(set(self.options)) != len(self.options):
                raise ValueError(f"Field '{self.key}' has duplicate options")
        elif self.options:
            raise ValueError(f"Field '{self.key}' of type {self.type} has no options")
        if _empty(self.default):
            self.default = None
        else:
            try:
                self.default = _value(self, self.default)
            except DomainError as error:
                raise ValueError(f"Default of {error.detail}") from None
        return self


def grouped(definitions: list[FieldDefinition]) -> list[FieldDefinition]:
    """Display order: fields without category first, then each category in
    the order it first appears (mirrors `groupFields` in the frontend)."""
    order: dict[str | None, int] = {None: -1}
    for item in definitions:
        order.setdefault(item.group, len(order))
    return sorted(definitions, key=lambda item: order[item.group])


def check_definitions(definitions: list[FieldDefinition]) -> list[dict[str, Any]]:
    """Validate a definition list and return it in storable form."""
    if len(definitions) > MAX_FIELDS:
        raise DomainError(status_code=422, detail=f"At most {MAX_FIELDS} fields")
    keys = [item.key for item in definitions]
    if len(set(keys)) != len(keys):
        raise DomainError(status_code=422, detail="Field keys must be unique")
    for item in definitions:
        item.group = (item.group or "").strip() or None
    return [item.model_dump(mode="json") for item in definitions]


def _invalid(label: str, reason: str) -> DomainError:
    return DomainError(status_code=422, detail=f"{label}: {reason}")


def _value(definition: FieldDefinition, value: Any) -> Any:
    label = definition.label
    match definition.type:
        case "text":
            if not isinstance(value, str):
                raise _invalid(label, "expected text")
            if len(value) > MAX_TEXT:
                raise _invalid(label, f"at most {MAX_TEXT} characters")
            return value
        case "number":
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise _invalid(label, "expected a number")
            if not math.isfinite(value):
                raise _invalid(label, "expected a finite number")
            return value
        case "bool":
            if not isinstance(value, bool):
                raise _invalid(label, "expected true or false")
            return value
        case "date":
            if not isinstance(value, str):
                raise _invalid(label, "expected a date (YYYY-MM-DD)")
            try:
                return date.fromisoformat(value).isoformat()
            except ValueError:
                raise _invalid(label, "expected a date (YYYY-MM-DD)") from None
        case "select":
            if value not in definition.options:
                raise _invalid(label, "not one of the options")
            return value
        case "multiselect":
            if not isinstance(value, list) or any(
                item not in definition.options for item in value
            ):
                raise _invalid(label, "expected a list of options")
            return list(dict.fromkeys(value))
        case "url":
            if not isinstance(value, str) or len(value) > MAX_TEXT:
                raise _invalid(label, "expected a URL")
            parts = urlsplit(value)
            if parts.scheme not in ("http", "https") or not parts.netloc:
                raise _invalid(label, "expected an http(s) URL")
            return value


def _empty(value: Any) -> bool:
    return value is None or value == "" or value == []


def validate_values(
    raw_definitions: list[dict[str, Any]],
    values: dict[str, Any],
    fallback: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Check values against stored definitions.

    Empty values take `fallback[key]`, else the field default; fields that stay
    empty are dropped (or rejected when required).
    """
    definitions = {
        item["key"]: FieldDefinition.model_validate(item) for item in raw_definitions
    }
    unknown = sorted(set(values) - set(definitions))
    if unknown:
        raise DomainError(
            status_code=422, detail=f"Unknown custom fields: {', '.join(unknown)}"
        )
    result: dict[str, Any] = {}
    for key, definition in definitions.items():
        value = values.get(key)
        if _empty(value) and fallback and not _empty(fallback.get(key)):
            try:
                value = _value(definition, fallback[key])
            except DomainError:
                # Outdated model default (field changed since); skip it.
                value = None
        if _empty(value):
            value = definition.default
        if _empty(value):
            if definition.required:
                raise _invalid(definition.label, "required")
            continue
        result[key] = _value(definition, value)
    return result
