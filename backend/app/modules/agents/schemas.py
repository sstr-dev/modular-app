import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Self

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    SecretStr,
    computed_field,
    model_validator,
)

from app.core.schemas import STRICT_RESPONSE_SCHEMA
from app.modules.agents.config import get_settings


# Wire protocol v1 is validated independently by the standalone agent.
# Keep these schemas compatible with agent.models; the API deploys without the agent.
class StrictModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", allow_inf_nan=False, **STRICT_RESPONSE_SCHEMA
    )


class DeviceConfig(StrictModel):
    id: uuid.UUID
    plugin: str = Field(min_length=1, max_length=128, pattern=r"^[a-z][a-z0-9_-]*$")
    host: str = Field(min_length=1, max_length=253)
    port: int = Field(ge=1, le=65535)
    tls: bool = True
    base_path: str = Field(default="", max_length=512, pattern=r"^(?:/[^?#]*)?$")
    credential_ref: str | None = Field(default=None, max_length=256)
    allowed_actions: list[str] = Field(default_factory=list, max_length=100)


class PluginInstance(StrictModel):
    id: uuid.UUID
    name: str = Field(default="", max_length=128)
    plugin: str = Field(min_length=1, max_length=128, pattern=r"^[a-z][a-z0-9_-]*$")
    enabled: bool = True
    config: dict[str, JsonValue] = Field(default_factory=dict)
    credential_refs: dict[str, str] = Field(default_factory=dict)
    allowed_actions: list[str] = Field(default_factory=list, max_length=100)


class AgentConfiguration(StrictModel):
    instances: list[PluginInstance] = Field(
        default_factory=list,
        max_length=100,
        validation_alias=AliasChoices("instances", "modules"),
    )
    plugins: list[str] = Field(default_factory=list, max_length=100)
    devices: list[DeviceConfig] = Field(default_factory=list, max_length=100)
    allowed_actions: list[str] = Field(
        default_factory=lambda: ["system.ping", "system.info"], max_length=100
    )
    heartbeat_seconds: int = Field(default=20, ge=5, le=30)

    @model_validator(mode="after")
    def validate_assignments(self) -> Self:
        if len(set(self.plugins)) != len(self.plugins):
            raise ValueError("Duplicate plugins")
        if len({device.id for device in self.devices}) != len(self.devices):
            raise ValueError("Duplicate devices")
        if any(device.plugin not in self.plugins for device in self.devices):
            raise ValueError("Every device requires an enabled plugin")
        ids = [instance.id for instance in self.instances] + [
            device.id for device in self.devices
        ]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate instance IDs")
        if len(ids) > 100:
            raise ValueError("At most 100 instances per agent")
        if len(self.model_dump_json().encode()) > 65536:
            raise ValueError("Configuration exceeds 64 KiB")
        return self

    def module_instances(self) -> list[PluginInstance]:
        """Normalize legacy device assignments at the protocol boundary."""
        return [instance for instance in self.instances if instance.enabled] + [
            PluginInstance(
                id=device.id,
                plugin=device.plugin,
                config=device.model_dump(
                    mode="json",
                    exclude={"id", "plugin", "credential_ref", "allowed_actions"},
                ),
                credential_refs={"default": device.credential_ref}
                if device.credential_ref
                else {},
                allowed_actions=device.allowed_actions,
            )
            for device in self.devices
        ]


MessageType = Literal[
    "hello",
    "heartbeat",
    "session.refresh",
    "config.applied",
    "config.rejected",
    "telemetry",
    "event",
    "command.result",
]
CommandStatus = Literal["succeeded", "failed", "unknown"]


class AgentMessage(StrictModel):
    version: Literal[1]
    id: uuid.UUID
    type: MessageType
    revision: int | None = Field(default=None, ge=1)
    capabilities: dict[str, list[str]] = Field(default_factory=dict)
    topic: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        pattern=r"^[a-z][a-z0-9_-]*\.[a-z0-9_.-]+$",
    )
    device_id: uuid.UUID | None = Field(
        default=None, validation_alias=AliasChoices("device_id", "instance_id")
    )
    command_id: uuid.UUID | None = None
    status: CommandStatus | None = None
    payload: dict[str, JsonValue] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_payload(self) -> Self:
        if self.type.startswith("config.") and self.revision is None:
            raise ValueError("Configuration acknowledgement requires a revision")
        if self.type in {"telemetry", "event"} and self.topic is None:
            raise ValueError("Data messages require a namespaced topic")
        if self.type == "command.result" and (
            self.command_id is None or self.status is None
        ):
            raise ValueError("Command results require command_id and status")
        if (
            len(self.model_dump_json().encode())
            > get_settings().AGENT_MAX_MESSAGE_BYTES
        ):
            raise ValueError("Message exceeds configured size limit")
        if len(json.dumps(self.capabilities).encode()) > 16384:
            raise ValueError("Capabilities exceed 16 KiB")
        return self


class AgentCreate(StrictModel):
    name: str = Field(min_length=1, max_length=128)
    agent_type: str = Field(
        default="generic", min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_-]*$"
    )


class ConfigUpdate(StrictModel):
    revision: int = Field(ge=1)
    configuration: AgentConfiguration


class AgentUpdate(StrictModel):
    enabled: bool | None = None
    agent_type: str | None = Field(
        default=None, min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_-]*$"
    )
    name: str | None = Field(default=None, min_length=1, max_length=128)

    @model_validator(mode="after")
    def validate_changes(self) -> Self:
        if not self.model_fields_set or any(
            getattr(self, key) is None for key in self.model_fields_set
        ):
            raise ValueError(
                "Provide a name, agent type or enabled status; null is not allowed"
            )
        if self.name is not None:
            self.name = self.name.strip()
            if not self.name:
                raise ValueError("Name must not be blank")
        return self


class AgentPublic(BaseModel):
    id: uuid.UUID
    name: str
    agent_type: str
    session_id: uuid.UUID | None = Field(default=None, exclude=True)
    enabled: bool
    config_revision: int
    applied_revision: int
    configuration: AgentConfiguration
    capabilities: dict[str, Any]
    agent_version: str | None = None
    config_error: str | None
    last_seen_at: datetime | None
    created_at: datetime

    @computed_field  # type: ignore[prop-decorator]
    @property
    def online(self) -> bool:
        return bool(
            self.enabled
            and self.session_id
            and self.last_seen_at
            and self.last_seen_at.replace(tzinfo=UTC)
            > datetime.now(UTC) - timedelta(seconds=60)
        )


class EnrollmentPublic(StrictModel):
    agent_id: uuid.UUID
    enrollment_token: str
    expires_at: datetime


class EnrollmentInput(StrictModel):
    agent_id: uuid.UUID
    enrollment_token: SecretStr = Field(min_length=32, max_length=256)


class CredentialInput(StrictModel):
    agent_id: uuid.UUID
    credential: SecretStr = Field(min_length=32, max_length=256)


class CredentialPublic(StrictModel):
    agent_id: uuid.UUID
    credential: str


class TokenPublic(StrictModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int = 900


class CommandInput(StrictModel):
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    topic: str = Field(
        min_length=1, max_length=128, pattern=r"^[a-z][a-z0-9_-]*\.[a-z0-9_.-]+$"
    )
    device_id: uuid.UUID | None = Field(
        default=None, validation_alias=AliasChoices("device_id", "instance_id")
    )
    payload: dict[str, JsonValue] = Field(default_factory=dict)
    expires_in: int = Field(default=60, ge=5)

    @model_validator(mode="after")
    def limit_payload(self) -> Self:
        settings = get_settings()
        if self.expires_in > settings.AGENT_MAX_COMMAND_SECONDS:
            raise ValueError("Command exceeds configured execution deadline")
        if (
            len(self.model_dump_json().encode())
            > settings.AGENT_MAX_MESSAGE_BYTES - 1024
        ):
            raise ValueError("Command exceeds configured size limit")
        return self


class TransmissionPublic(BaseModel):
    agent_id: uuid.UUID
    id: uuid.UUID
    type: str
    topic: str
    device_id: uuid.UUID | None
    payload: dict[str, JsonValue]
    result: dict[str, JsonValue] | None
    state: str
    created_at: datetime
    expires_at: datetime
    completed_at: datetime | None
