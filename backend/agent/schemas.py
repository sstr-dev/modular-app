"""Standalone agent configuration and wire schemas; no database dependencies."""

import json
import math
import uuid
from typing import Annotated, Literal

from pydantic import (
    AliasChoices,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    TypeAdapter,
    ValidationInfo,
    field_validator,
    model_validator,
)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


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
    def validate_assignments(self):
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
    def validate_payload(self, info: ValidationInfo):
        if self.type.startswith("config.") and self.revision is None:
            raise ValueError("Configuration acknowledgement requires a revision")
        if self.type in {"telemetry", "event"} and self.topic is None:
            raise ValueError("Data messages require a namespaced topic")
        if self.type == "command.result" and (
            self.command_id is None or self.status is None
        ):
            raise ValueError("Command results require command_id and status")
        limit = (info.context or {}).get("max_message_bytes", 4 * 1024 * 1024)
        if len(self.model_dump_json().encode()) > limit:
            raise ValueError("Message exceeds configured size limit")
        if len(json.dumps(self.capabilities).encode()) > 16384:
            raise ValueError("Capabilities exceed 16 KiB")
        return self


class BackendEnvelope(StrictModel):
    version: Literal[1]
    id: uuid.UUID

    @field_validator("version", mode="before")
    @classmethod
    def integer_version(cls, value):
        if type(value) is not int:
            raise ValueError("Protocol version must be an integer")
        return value


class Acknowledgement(BackendEnvelope):
    type: Literal["ack"]
    reply_to: uuid.UUID
    accepted: bool = Field(strict=True)


class ConfigurationMessage(BackendEnvelope):
    type: Literal["config"]
    revision: int = Field(ge=1, strict=True)
    # Validate configuration in the processor so invalid settings get config.rejected.
    configuration: JsonValue


class CommandMessage(BackendEnvelope):
    type: Literal["command"]
    topic: str = Field(
        min_length=1, max_length=128, pattern=r"^[a-z][a-z0-9_-]*\.[a-z0-9_.-]+$"
    )
    device_id: uuid.UUID | None = Field(
        default=None, validation_alias=AliasChoices("device_id", "instance_id")
    )
    payload: dict[str, JsonValue] = Field(default_factory=dict)
    expires_at: AwareDatetime


BackendMessage = Annotated[
    Acknowledgement | ConfigurationMessage | CommandMessage,
    Field(discriminator="type"),
]
_backend_message = TypeAdapter(BackendMessage)


def decode_backend_message(raw: str | bytes, max_message_bytes: int) -> BackendMessage:
    if not isinstance(raw, str) or len(raw.encode()) > max_message_bytes:
        raise ValueError("Invalid text message size")

    def invalid_constant(_value):
        raise ValueError("Non-finite JSON number")

    def finite_float(value):
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("Non-finite JSON number")
        return number

    return _backend_message.validate_python(
        json.loads(raw, parse_constant=invalid_constant, parse_float=finite_float)
    )
