from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator

from app.core.schemas import STRICT_RESPONSE_SCHEMA


class JobInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    handler: str = Field(min_length=1, max_length=100)
    payload: dict[str, Any] = Field(default_factory=dict)
    max_attempts: int = Field(default=3, ge=1, le=10)


class JobPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    handler: str
    schedule_id: str | None
    result: dict[str, Any] | None
    actor: str | None
    status: Literal["queued", "running", "retrying", "succeeded", "failed"]
    attempts: int
    max_attempts: int
    created_at: float
    started_at: float | None
    finished_at: float | None
    retry_at: float | None
    error: str | None


class RuleInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=200)
    event: str = Field(min_length=3, max_length=100)
    enabled: bool = True
    conditions: dict[str, Any] = Field(default_factory=dict)
    handler: str = Field(min_length=1, max_length=100)
    config: dict[str, Any] = Field(default_factory=dict)
    max_attempts: int = Field(default=3, ge=1, le=10)


class RulePublic(RuleInput):
    model_config = ConfigDict(from_attributes=True, **STRICT_RESPONSE_SCHEMA)
    id: str


class WebhookConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: HttpUrl

    @field_validator("url")
    @classmethod
    def secure_url(cls, value: HttpUrl) -> HttpUrl:
        if (
            value.scheme != "https"
            or value.username
            or value.password
            or value.fragment
        ):
            raise ValueError("Use an HTTPS URL without credentials or fragment")
        return value


class ScheduleInput(JobInput):
    name: str = Field(min_length=1, max_length=200)
    enabled: bool = True
    interval_seconds: int = Field(default=86400, ge=60, le=31536000)
    next_run_at: float = Field(gt=0, allow_inf_nan=False)


class ScheduleUpdate(ScheduleInput):
    revision: int = Field(ge=1)


class SchedulePublic(ScheduleInput):
    model_config = ConfigDict(from_attributes=True, **STRICT_RESPONSE_SCHEMA)
    id: str
    revision: int
    last_job_id: str | None
