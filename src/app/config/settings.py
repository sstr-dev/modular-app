"""Shared configuration for API, workers, agents and migration commands."""

import base64
import binascii
import re
from pathlib import Path
from typing import Literal, Self
from urllib.parse import unquote_to_bytes, urlsplit
from xml.etree import ElementTree

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Read environment variables before optional local .env values."""

    model_config = SettingsConfigDict(
        env_file=".env", extra="ignore", populate_by_name=True, hide_input_in_errors=True
    )

    auth_enabled: bool = False
    auth_cookie_secure: bool = True
    auth_session_seconds: int = Field(default=28800, ge=300, le=2592000)
    auth_origin: str | None = None
    auth_login_max_attempts: int = Field(default=5, ge=1, le=100)
    auth_login_lockout_seconds: int = Field(default=900, ge=1, le=86400)
    admin_username: str | None = None
    admin_display_name: str | None = Field(default=None, max_length=100)
    admin_password: SecretStr | None = Field(default=None, repr=False)
    admin_password_file: Path | None = None

    @field_validator(
        "admin_username", "admin_display_name", "admin_password", "admin_password_file",
        mode="before",
    )
    @classmethod
    def empty_bootstrap_value(cls, value: object) -> object:
        return None if value == "" else value

    @field_validator("admin_username")
    @classmethod
    def validate_admin_username(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip().lower()
        if not re.fullmatch(r"[a-z0-9_.@-]{1,100}", value):
            raise ValueError("ADMIN_USERNAME must be a valid login name")
        return value

    @model_validator(mode="after")
    def validate_bootstrap(self) -> Self:
        has_password = self.admin_password is not None
        has_file = self.admin_password_file is not None
        if has_password and has_file:
            raise ValueError("Set ADMIN_PASSWORD or ADMIN_PASSWORD_FILE, not both")
        if bool(self.admin_username) != (has_password or has_file):
            raise ValueError("ADMIN_USERNAME requires ADMIN_PASSWORD or ADMIN_PASSWORD_FILE")
        if (self.admin_password is not None
                and not 12 <= len(self.admin_password.get_secret_value()) <= 128):
            raise ValueError("ADMIN_PASSWORD must contain 12 to 128 characters")
        return self

    agent_api_key: str | None = Field(default=None, repr=False)

    @field_validator("auth_origin")
    @classmethod
    def validate_auth_origin(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        parsed = urlsplit(value)
        if (parsed.scheme not in ("http", "https") or not parsed.netloc
                or parsed.username or parsed.password or parsed.path not in ("", "/")
                or parsed.query or parsed.fragment):
            raise ValueError("AUTH_ORIGIN must be an HTTP(S) origin without a path")
        return value.rstrip("/")

    environment: str = Field(default="development", validation_alias="APP_ENV")
    container_command: tuple[str, ...] = Field(default=("docker",), min_length=1)
    compose_command: tuple[str, ...] = Field(default=("docker", "compose"), min_length=1)
    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8000, ge=1, le=65535)
    webapps_root: Path = Path("./data/webapps")
    database_url: str = "sqlite+aiosqlite:///./data/app.db"
    task_tracking_backend: Literal["redis", "database"] = "redis"
    task_tracking_url: str = "redis://127.0.0.1:6379/4"
    task_tracking_prefix: str = "app.tasks.v1"
    task_tracking_ttl_seconds: int = Field(default=604800, ge=3600)
    celery_broker_url: str = "redis://127.0.0.1:6379/0"
    celery_result_backend: str = "redis://127.0.0.1:6379/1"
    events_url: str = "redis://127.0.0.1:6379/2"
    events_enabled: bool = True
    agent_url: str = "ws://127.0.0.1:8000/ws"
    agent_name: str = "example-agent"
    worker_registry_enabled: bool = True
    worker_metadata_persist: bool = False
    worker_metadata: dict[str, str] = Field(default_factory=dict)
    worker_registry_url: str = "redis://127.0.0.1:6379/3"
    worker_registry_prefix: str = "app.workers.v1"
    worker_name: str = "modular@%h"
    worker_heartbeat_seconds: int = Field(default=5, ge=1)
    worker_ttl_seconds: int = Field(default=20, ge=3)
    worker_retention_seconds: int = Field(default=86400, ge=60)
    worker_concurrency: int = Field(default=1, ge=1, le=32)
    worker_context: Literal["worker", "flask", "fastapi"] = "worker"
    worker_queues: tuple[str, ...] = ("celery",)
    worker_tasks: tuple[str, ...] | None = None
    task_routes: dict[str, dict[str, str]] = {}
    flask_proxy_prefix: bool = False
    auto_migrate: bool = False
    modules: tuple[str, ...] = Field(
        default=(
            "app.modules.tasks.module", "app.modules.webapps.module", "app.modules.notes.module"
        ),
        validation_alias="APP_MODULES",
    )
    schema_modules: tuple[str, ...] = ("app.modules.tasks.module",)
    serve_frontend: bool = True
    brand_name: str = Field(default="Modular App", min_length=1, max_length=80)
    brand_logo_type: Literal["svg", "icon", "class", "unicode", "file", "image", "data"] = "unicode"
    brand_logo: str = Field(default="◈", min_length=1, max_length=1500000)
    menu_sort: Literal["manual", "name"] = "manual"
    menu_order: dict[str, int] = Field(default_factory=dict)
    mount_flask: bool = True
    flask_host: str = "127.0.0.1"
    flask_port: int = Field(default=8001, ge=1, le=65535)
    websocket_max_bytes: int = Field(default=16384, ge=1024)
    websocket_send_timeout: float = Field(default=5.0, gt=0)
    agent_heartbeat_seconds: float = Field(default=15.0, gt=0)
    agent_backoff_max: float = Field(default=30.0, ge=1)

    @field_validator("brand_name", "brand_logo", mode="before")
    @classmethod
    def strip_brand_text(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_brand(self) -> Self:
        if self.brand_logo_type == "class":
            if len(self.brand_logo) > 256 or not re.fullmatch(
                r"[A-Za-z_][A-Za-z0-9_-]*(?: +[A-Za-z_][A-Za-z0-9_-]*)*", self.brand_logo
            ):
                raise ValueError("BRAND_LOGO must contain CSS class names separated by spaces")
        elif self.brand_logo_type == "icon":
            if not re.fullmatch(r"[a-z0-9:-]{1,100}", self.brand_logo):
                raise ValueError("BRAND_LOGO must be a Heroicons name or variant:name")
        elif self.brand_logo_type == "unicode":
            if len(self.brand_logo) > 32:
                raise ValueError("Unicode BRAND_LOGO must be at most 32 characters")
        elif self.brand_logo_type == "file":
            if Path(self.brand_logo).suffix.lower() not in {
                ".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".svg", ".ico", ".bmp"
            }:
                raise ValueError("BRAND_LOGO must point to a supported image file")
        elif self.brand_logo.startswith("data:"):
            match = re.fullmatch(
                r"data:image/(?:png|jpeg|gif|webp|avif|svg\+xml|x-icon|vnd\.microsoft\.icon|bmp)"
                r"(?:;charset=[A-Za-z0-9_-]+)?(;base64)?,(.+)", self.brand_logo, re.DOTALL
            )
            if match is None:
                raise ValueError("BRAND_LOGO must be an image data URL")
            try:
                payload = (
                    base64.b64decode(match[2], validate=True) if match[1]
                    else unquote_to_bytes(match[2])
                )
            except (ValueError, binascii.Error) as error:
                raise ValueError("BRAND_LOGO contains invalid base64 image data") from error
            if not payload or len(payload) > 1048576:
                raise ValueError("BRAND_LOGO image data must be between 1 byte and 1 MiB")
        elif self.brand_logo_type == "data":
            raise ValueError("BRAND_LOGO must start with data:image/")
        elif self.brand_logo_type == "svg" and self.brand_logo.startswith("<"):
            if "<!DOCTYPE" in self.brand_logo.upper() or "<!ENTITY" in self.brand_logo.upper():
                raise ValueError("SVG declarations and entities are not supported")
            try:
                svg = ElementTree.fromstring(self.brand_logo)
            except ElementTree.ParseError as error:
                raise ValueError("BRAND_LOGO must contain valid SVG") from error
            if svg.tag != "{http://www.w3.org/2000/svg}svg":
                raise ValueError("BRAND_LOGO must be an SVG with the SVG namespace")
        else:
            url = urlsplit(self.brand_logo)
            local = self.brand_logo.startswith("/") and not self.brand_logo.startswith("//")
            remote = url.scheme == "https" and bool(url.hostname) and not url.username
            if not (local or remote) or "\\" in self.brand_logo or any(
                char.isspace() or ord(char) < 32 for char in self.brand_logo
            ):
                raise ValueError("Image BRAND_LOGO must be a local absolute URL or HTTPS URL")
        return self

    @model_validator(mode="after")
    def validate_worker_timeouts(self) -> Self:
        """Leave room for missed heartbeats and retain metadata longer than its lease."""
        if any(
            not argument.strip()
            for command in (self.container_command, self.compose_command)
            for argument in command
        ):
            raise ValueError("Container command arguments must not be empty")
        if self.worker_ttl_seconds < self.worker_heartbeat_seconds * 3:
            raise ValueError("Worker TTL must be at least three heartbeat intervals")
        if self.worker_retention_seconds <= self.worker_ttl_seconds:
            raise ValueError("Worker retention must exceed worker TTL")
        return self
