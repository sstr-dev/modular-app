import uuid
from datetime import datetime

from pydantic import ConfigDict, Field, JsonValue, field_validator

from app.core.schemas import Schema


class PrinterFields(Schema):
    model_config = ConfigDict(extra="forbid", from_attributes=True, allow_inf_nan=False)

    name: str = Field(min_length=1, max_length=128)
    provider: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_-]*$")
    provider_variant: str | None = Field(default=None, max_length=128)
    model: str | None = Field(default=None, max_length=256)
    notes: str = Field(default="", max_length=10000)
    group: str | None = Field(default=None, max_length=128)

    @field_validator("name")
    @classmethod
    def nonblank_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Name must not be blank")
        return value.strip()


class PrinterCreate(PrinterFields):
    provider_parms: dict[str, JsonValue] = Field(
        default_factory=dict,
        repr=False,
        max_length=100,
        description="Write-only provider connection configuration, including credentials",
    )


class PrinterUpdate(PrinterFields):
    merge_provider_parms: bool = False
    version: int = Field(ge=1, description="Current version; stale versions return 409")
    provider_parms: dict[str, JsonValue] | None = Field(
        default=None,
        repr=False,
        max_length=100,
        description="Omitted/null preserves existing parameters; an object replaces them",
    )


class PrinterPublic(PrinterFields):
    provider_settings: dict[str, JsonValue] = Field(
        default_factory=dict, validation_alias="provider_parms"
    )

    @field_validator("provider_settings", mode="before")
    @classmethod
    def editable_settings(cls, value):
        # Expose only known non-credential settings, never arbitrary provider data.
        from urllib.parse import urlsplit

        result = {}
        for key in ("url", "websocket"):
            if key not in value:
                continue
            item = value[key]
            if key == "url":
                try:
                    parsed = urlsplit(item)
                    if (
                        parsed.username
                        or parsed.password
                        or parsed.query
                        or parsed.fragment
                    ):
                        continue
                except ValueError, TypeError:
                    continue
                result[key] = item
            elif isinstance(item, dict):
                result[key] = {
                    name: item[name]
                    for name in (
                        "enabled",
                        "capture_events",
                        "objects",
                        "request_timeout",
                        "ping_interval",
                        "status_interval",
                    )
                    if name in item
                }
                if "url" in item:
                    result[key].update(cls.editable_settings({"url": item["url"]}))
                if isinstance(item.get("logging"), dict):
                    result[key]["logging"] = {
                        name: item["logging"][name]
                        for name in ("send", "receive", "events", "payload", "level")
                        if name in item["logging"]
                    }
        return result

    id: uuid.UUID
    version: int
    detected_model: str | None
    detected_name: str | None
    detected_version: str | None
    detected_at: datetime | None
    created_at: datetime
    updated_at: datetime


class PrintersPublic(Schema):
    data: list[PrinterPublic]
    count: int
