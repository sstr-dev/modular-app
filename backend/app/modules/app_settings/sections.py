"""Module settings sections edited on the settings page.

A module registers a `Section`: a pydantic model whose fields all have
defaults, the environment settings it mirrors and optional checks and a
connection test. Effective values are resolved per field:

1. an environment variable that differs from its default (shown locked),
2. the value stored in `module_settings`,
3. the model default.

Secret fields (`SecretStr`) are stored as Fernet tokens with DB_ENC_KEY, are
write-only through the API and need the key to be saved. Stored rows are cached
per process for a few seconds, so other processes pick up changes shortly
after they are saved; the saving process sees them immediately.
"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from importlib import import_module
from types import NoneType, UnionType
from typing import Any, Literal, Union, get_args, get_origin

from pydantic import BaseModel, ConfigDict, JsonValue, SecretStr, ValidationError
from pydantic.fields import FieldInfo
from pydantic_settings import BaseSettings
from sqlalchemy.ext.asyncio import AsyncSession as SAAsyncSession
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import get_encryption_settings
from app.core.datetime import get_datetime_utc
from app.core.exceptions import DomainError
from app.core.schemas import STRICT_RESPONSE_SCHEMA
from app.modules.app_settings.models import ModuleSetting

logger = logging.getLogger(__name__)

# Modules defining sections; imported on first use, like registry.load_models.
SECTION_MODULES = (
    "app.modules.notifications.settings",
    "app.modules.printers.settings",
    "app.integrations.homeassistant.settings",
    "app.integrations.paperless.settings",
    "app.integrations.netbox.settings",
    "app.integrations.wazuh.settings",
    "app.integrations.forgejo.settings",
    "app.integrations.github.settings",
    "app.modules.layouts.settings",
)
CACHE_SECONDS = 10.0
SUGGESTIONS_TIMEOUT = 5.0

FieldKind = Literal[
    "text",
    "url",
    "email",
    "integer",
    "number",
    "boolean",
    "select",
    "multiselect",
    "secret",
]
Source = Literal["env", "db", "default"]


@dataclass(frozen=True)
class Section[M: BaseModel]:
    key: str
    label: str
    description: str
    model: type[M]
    # Environment settings and the variable mirrored by each model field.
    env: Callable[[], BaseSettings]
    env_names: dict[str, str]
    order: int = 100
    # Category per field, shown as a block on the settings page; fields
    # without one belong to an unnamed first block. Blocks keep field order.
    groups: dict[str, str] = field(default_factory=dict)
    # Cross-field rules on the effective values; raise ValueError.
    check: Callable[[M], None] | None = None
    # Connection test with the saved values; returns a message or raises DomainError.
    test: Callable[[M, str], Awaitable[str]] | None = None
    # Values to pick from for comma-separated text fields, loaded when the
    # section is shown (e.g. from an external service); errors are ignored.
    suggestions: (
        Callable[[M, AsyncSession], Awaitable[dict[str, list[FieldOption]]]] | None
    ) = None


_sections: dict[str, Section[Any]] = {}
_cache: dict[str, tuple[float, dict[str, Any], dict[str, str]]] = {}
_factory: async_sessionmaker[SAAsyncSession] | None = None


def register[M: BaseModel](section: Section[M]) -> Section[M]:
    _sections[section.key] = section
    return section


def sections() -> list[Section[Any]]:
    for name in SECTION_MODULES:
        import_module(name)
    return sorted(_sections.values(), key=lambda item: (item.order, item.label))


def get_section(key: str) -> Section[Any]:
    sections()
    try:
        return _sections[key]
    except KeyError:
        raise DomainError(status_code=404, detail="Unknown settings section") from None


def bind(factory: async_sessionmaker[Any] | None) -> None:
    """Session factory for resolving settings outside requests (lifespan)."""
    global _factory
    _factory = factory
    _cache.clear()


def invalidate(key: str | None = None) -> None:
    if key is None:
        _cache.clear()
    else:
        _cache.pop(key, None)


def encryption_available() -> bool:
    return get_encryption_settings().DB_ENC_KEY is not None


# Resolution ---------------------------------------------------------------


def _base(info: FieldInfo) -> tuple[Any, bool]:
    annotation = info.annotation
    if get_origin(annotation) in (Union, UnionType):
        args = [arg for arg in get_args(annotation) if arg is not NoneType]
        return args[0], len(args) < len(get_args(annotation))
    return annotation, False


def secret_fields(model: type[BaseModel]) -> set[str]:
    return {
        name for name, info in model.model_fields.items() if _base(info)[0] is SecretStr
    }


def env_overrides(section: Section[Any]) -> dict[str, Any]:
    """Environment values that differ from their defaults, by model field."""
    env = section.env()
    fields = type(env).model_fields
    result = {}
    for name, env_name in section.env_names.items():
        value = getattr(env, env_name)
        default = fields[env_name].get_default(call_default_factory=True)
        if value is not None and value != default:
            result[name] = value
    return result


async def _stored(
    key: str, session: AsyncSession | None
) -> tuple[dict[str, Any], dict[str, str]]:
    cached = _cache.get(key)
    if cached and cached[0] > time.monotonic():
        return cached[1], cached[2]
    if session is not None:
        row = await session.get(ModuleSetting, key)
    elif _factory is not None:
        async with _factory() as own:
            row = await own.get(ModuleSetting, key)
    else:
        return {}, {}
    values = dict(row.values) if row else {}
    secrets = dict(row.secrets) if row else {}
    _cache[key] = (time.monotonic() + CACHE_SECONDS, values, secrets)
    return values, secrets


def _decrypt(key: str, tokens: dict[str, str]) -> dict[str, SecretStr]:
    from app.core.encryption import decrypt_db_secret

    result = {}
    for name, token in tokens.items():
        try:
            result[name] = SecretStr(decrypt_db_secret(token))
        except ValueError:
            logger.warning("Cannot decrypt stored setting %s.%s", key, name)
    return result


def _build[M: BaseModel](
    section: Section[M], values: dict[str, Any], secrets: dict[str, SecretStr]
) -> M:
    env = env_overrides(section)
    stored = {
        name: value
        for name, value in {**values, **secrets}.items()
        if name in section.model.model_fields
    }
    try:
        return section.model.model_validate({**stored, **env})
    except ValidationError:
        # Keep stored values that still validate, e.g. after a schema change.
        clean: dict[str, Any] = {}
        for name, value in stored.items():
            try:
                section.model.model_validate({**clean, name: value})
            except ValidationError:
                logger.warning("Ignoring invalid setting %s.%s", section.key, name)
            else:
                clean[name] = value
        return section.model.model_validate({**clean, **env})


async def resolve[M: BaseModel](
    section: Section[M], session: AsyncSession | None = None
) -> M:
    """Effective settings; without a session the lifespan's factory is used."""
    values, tokens = await _stored(section.key, session)
    return _build(section, values, _decrypt(section.key, tokens))


# API views ----------------------------------------------------------------


class FieldOption(BaseModel):
    model_config = ConfigDict(**STRICT_RESPONSE_SCHEMA)
    value: str
    label: str


class SettingField(BaseModel):
    model_config = ConfigDict(**STRICT_RESPONSE_SCHEMA)
    name: str
    label: str
    kind: FieldKind
    description: str | None = None
    nullable: bool
    options: list[FieldOption] | None = None
    minimum: float | None = None
    maximum: float | None = None
    # Secret values are never returned; `is_set` tells whether one exists.
    value: JsonValue = None
    is_set: bool
    source: Source
    env_name: str | None = None
    group: str | None = None
    # Text fields holding a comma-separated list: values to pick from, or null.
    suggestions: list[FieldOption] | None = None


class SettingsSection(BaseModel):
    model_config = ConfigDict(**STRICT_RESPONSE_SCHEMA)
    key: str
    label: str
    description: str
    fields: list[SettingField]
    encryption_available: bool
    testable: bool
    updated_at: datetime | None = None
    updated_by: str | None = None


class SectionUpdate(BaseModel):
    """Editable values replace the stored ones; omitted fields use defaults.

    Secrets: omitted keeps the stored value, null or "" clears it.
    """

    model_config = ConfigDict(extra="forbid")
    values: dict[str, JsonValue] = {}
    secrets: dict[str, str | None] = {}


class SectionTestResult(BaseModel):
    model_config = ConfigDict(**STRICT_RESPONSE_SCHEMA)
    ok: bool
    message: str


def _limits(info: FieldInfo) -> tuple[float | None, float | None]:
    low = high = None
    for item in info.metadata:
        for name in ("ge", "gt"):
            if getattr(item, name, None) is not None:
                low = float(getattr(item, name))
        for name in ("le", "lt"):
            if getattr(item, name, None) is not None:
                high = float(getattr(item, name))
    return low, high


def _describe(info: FieldInfo) -> tuple[FieldKind, bool, list[FieldOption] | None]:
    extra = info.json_schema_extra if isinstance(info.json_schema_extra, dict) else {}
    base, nullable = _base(info)
    if base is SecretStr:
        return "secret", nullable, None
    labels = extra.get("labels")
    labels = labels if isinstance(labels, dict) else {}
    if get_origin(base) is list and get_origin(get_args(base)[0]) is Literal:
        options = [
            FieldOption(value=str(value), label=str(labels.get(value, value)))
            for value in get_args(get_args(base)[0])
        ]
        return "multiselect", nullable, options
    if get_origin(base) is Literal:
        options = [
            FieldOption(value=str(value), label=str(labels.get(value, value)))
            for value in get_args(base)
        ]
        return "select", nullable, options
    if base is bool:
        return "boolean", nullable, None
    if base is int:
        return "integer", nullable, None
    if base is float:
        return "number", nullable, None
    kind = extra.get("kind")
    if kind in ("url", "email"):
        return kind, nullable, None  # type: ignore[return-value]
    return "text", nullable, None


async def _suggestions(
    section: Section[Any], effective: Any, session: AsyncSession
) -> dict[str, list[FieldOption]]:
    if section.suggestions is None:
        return {}
    try:
        return await asyncio.wait_for(
            section.suggestions(effective, session), SUGGESTIONS_TIMEOUT
        )
    except Exception as exc:  # unreachable service: the field stays free text
        logger.info(
            "Suggestions for %s unavailable (%s)", section.key, type(exc).__name__
        )
        return {}


async def view(section: Section[Any], session: AsyncSession) -> SettingsSection:
    row = await session.get(ModuleSetting, section.key)
    values = dict(row.values) if row else {}
    tokens = dict(row.secrets) if row else {}
    effective = _build(section, values, _decrypt(section.key, tokens))
    dumped = effective.model_dump(mode="json")
    env = env_overrides(section)
    secrets = secret_fields(section.model)
    suggestions = await _suggestions(section, effective, session)
    fields = []
    for name, info in section.model.model_fields.items():
        kind, nullable, options = _describe(info)
        source: Source = (
            "env"
            if name in env
            else "db"
            if name in values or name in tokens
            else "default"
        )
        minimum, maximum = _limits(info)
        fields.append(
            SettingField(
                name=name,
                label=info.title or name.replace("_", " ").capitalize(),
                kind=kind,
                description=info.description,
                nullable=nullable,
                options=options,
                minimum=minimum,
                maximum=maximum,
                value=None if name in secrets else dumped[name],
                is_set=getattr(effective, name) is not None,
                source=source,
                env_name=section.env_names.get(name),
                group=section.groups.get(name),
                suggestions=suggestions.get(name),
            )
        )
    return SettingsSection(
        key=section.key,
        label=section.label,
        description=section.description,
        fields=fields,
        encryption_available=encryption_available(),
        testable=section.test is not None,
        updated_at=row.updated_at if row else None,
        updated_by=row.updated_by if row else None,
    )


def _errors(exc: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
        for error in exc.errors()
    )


async def update(
    session: AsyncSession, section: Section[Any], body: SectionUpdate, username: str
) -> list[str]:
    """Validate and store a section; returns the changed field names (no commit)."""
    from app.core.encryption import encrypt_db_secret

    fields = section.model.model_fields
    secrets = secret_fields(section.model)
    env = env_overrides(section)
    for name in [*body.values, *body.secrets]:
        if name not in fields:
            raise DomainError(status_code=422, detail=f"Unknown setting: {name}")
        if name in env:
            raise DomainError(
                status_code=422,
                detail=f"{name} is set by environment variable "
                f"{section.env_names[name]}",
            )
    for name in body.values:
        if name in secrets:
            raise DomainError(status_code=422, detail=f"{name} is a secret")
    for name in body.secrets:
        if name not in secrets:
            raise DomainError(status_code=422, detail=f"{name} is not a secret")

    row = await session.get(ModuleSetting, section.key) or ModuleSetting(
        module=section.key
    )
    tokens = dict(row.secrets)
    plain = _decrypt(section.key, tokens)
    for name, value in body.secrets.items():
        if not value:
            tokens.pop(name, None)
            plain.pop(name, None)
            continue
        if not encryption_available():
            raise DomainError(
                status_code=409,
                detail="Configure DB_ENC_KEY to store secrets in the database",
            )
        tokens[name] = encrypt_db_secret(value)
        plain[name] = SecretStr(value)

    try:
        effective = section.model.model_validate({**body.values, **plain, **env})
    except ValidationError as exc:
        raise DomainError(status_code=422, detail=_errors(exc)) from None
    if section.check is not None:
        try:
            section.check(effective)
        except ValueError as exc:
            raise DomainError(status_code=422, detail=str(exc)) from None

    dumped = effective.model_dump(mode="json", include=set(body.values))
    values = {name: value for name, value in dumped.items() if value is not None}
    changed = sorted(
        {
            name
            for name in {*values, *row.values}
            if values.get(name) != row.values.get(name)
        }
        | {
            name
            for name in {*tokens, *row.secrets}
            if tokens.get(name) != row.secrets.get(name)
        }
    )
    row.values = values
    row.secrets = tokens
    row.updated_at = get_datetime_utc()
    row.updated_by = username
    session.add(row)
    invalidate(section.key)
    return changed


async def run_test(
    section: Section[Any], session: AsyncSession, username: str
) -> SectionTestResult:
    if section.test is None:
        raise DomainError(status_code=404, detail="This section has no test")
    invalidate(section.key)
    config = await resolve(section, session)
    try:
        message = await section.test(config, username)
    except DomainError as exc:
        return SectionTestResult(ok=False, message=str(exc.detail))
    return SectionTestResult(ok=True, message=message)
