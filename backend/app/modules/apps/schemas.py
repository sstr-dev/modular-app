import re
from typing import Any, Literal
from urllib.parse import quote

from pydantic import (
    ConfigDict,
    Field,
    HttpUrl,
    TypeAdapter,
    computed_field,
    field_validator,
    model_validator,
)

from app.core.config import get_app_settings
from app.core.schemas import Schema

_HTTP_URL = TypeAdapter(HttpUrl)


def _http_url(value: str) -> str:
    if value:
        _HTTP_URL.validate_python(value)
    return value


def _relative_path(value: str) -> str:
    if value and (
        value.startswith("/")
        or "\\" in value
        or ":" in value
        or any(part in {"", ".", ".."} for part in value.split("/"))
        or any(ord(character) < 32 for character in value)
    ):
        raise ValueError("Use a relative POSIX path without traversal segments")
    return value


class ApplicationBase(Schema):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=2000)
    category: str = Field(default="Apps", min_length=1, max_length=100)
    icon: str = Field(
        default="", max_length=100, description="Frontend icon identifier"
    )
    is_enabled: bool = True
    sort_order: int = 0
    url: str = Field(default="", max_length=2048, description="External launch URL")
    homepage: str = Field(default="", max_length=2048)
    embedded: bool = True
    trusted_content: bool = False
    frame_maximized: bool = False
    public_access: bool = False
    entrypoint: str = Field(default="index.html", min_length=1, max_length=200)
    install_method: Literal["external", "upload", "github_release", "github_repo_files"]
    repository: str = Field(
        default="", max_length=200, description="GitHub owner/repository"
    )
    asset_pattern: str = Field(default="", max_length=200)
    strip_directory: str = Field(default="", max_length=200)
    entry_pattern: str = Field(default="", max_length=200)
    check_interval: float = Field(default=86400, gt=0, allow_inf_nan=False)

    @field_validator("url", "homepage")
    @classmethod
    def validate_url(cls, value: str) -> str:
        return _http_url(value)

    @field_validator("entrypoint", "strip_directory", "entry_pattern")
    @classmethod
    def validate_path(cls, value: str) -> str:
        return _relative_path(value)


class ApplicationCreate(ApplicationBase):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(
        min_length=1,
        max_length=64,
        pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$",
        description="Immutable slug used in URLs and app permission keys",
    )

    @model_validator(mode="after")
    def validate_source(self) -> ApplicationCreate:
        if self.install_method == "external" and not self.url:
            raise ValueError("External applications require a URL")
        if (
            self.install_method in {"github_release", "github_repo_files"}
            and not self.repository
        ):
            raise ValueError("GitHub installations require a repository")
        if self.install_method == "github_repo_files":
            if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", self.repository):
                raise ValueError("Repository must use owner/repository notation")
            _relative_path(self.repository)
            paths = self.asset_pattern.splitlines()
            if not paths or len(paths) != len(set(paths)):
                raise ValueError("Select unique repository files, one path per line")
            for path in paths:
                if not path:
                    raise ValueError("Repository file paths cannot be empty")
                _relative_path(path)
        return self


class ApplicationUpdate(Schema):
    """Partial configuration update; slug and release state are server-managed.

    The service must validate the merged configuration before saving it.
    """

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=2000)
    category: str | None = Field(default=None, min_length=1, max_length=100)
    icon: str | None = Field(default=None, max_length=100)
    is_enabled: bool | None = None
    sort_order: int | None = None
    url: str | None = Field(default=None, max_length=2048)
    homepage: str | None = Field(default=None, max_length=2048)
    embedded: bool | None = None
    trusted_content: bool | None = None
    frame_maximized: bool | None = None
    public_access: bool | None = None
    entrypoint: str | None = Field(default=None, min_length=1, max_length=200)
    install_method: (
        Literal["external", "upload", "github_release", "github_repo_files"] | None
    ) = None
    repository: str | None = Field(default=None, max_length=200)
    asset_pattern: str | None = Field(default=None, max_length=200)
    strip_directory: str | None = Field(default=None, max_length=200)
    entry_pattern: str | None = Field(default=None, max_length=200)
    check_interval: float | None = Field(default=None, gt=0, allow_inf_nan=False)

    @model_validator(mode="before")
    @classmethod
    def reject_null(cls, data: Any) -> Any:
        if isinstance(data, dict) and any(
            value is None for key, value in data.items() if key in cls.model_fields
        ):
            raise ValueError(
                "Omit unchanged fields; configuration fields cannot be null"
            )
        return data

    @field_validator("url", "homepage")
    @classmethod
    def validate_url(cls, value: str | None) -> str | None:
        return _http_url(value) if value is not None else value

    @field_validator("entrypoint", "strip_directory", "entry_pattern")
    @classmethod
    def validate_path(cls, value: str | None) -> str | None:
        return _relative_path(value) if value is not None else value


class ApplicationPublic(ApplicationBase):
    id: str
    revision: int
    current_generation: str | None = None
    previous_generation: str | None = None
    version: str | None = None
    backup_version: str | None = None
    latest_version: str | None = None
    last_check: float | None = None
    last_update: float | None = None
    error: str | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def public_url(self) -> str | None:
        if not self.public_access or not self.is_enabled:
            return None
        if self.install_method == "external":
            return self.url
        if not self.current_generation:
            return None
        return f"{get_app_settings().API_V1_STR}/apps/{self.id}/public/{quote(self.entrypoint, safe='/')}"

    @computed_field  # type: ignore[prop-decorator]
    @property
    def permission_key(self) -> str:
        """Permission identifier; enforcement and assignment happen in services."""
        return f"apps:launch:{self.id}"


class ApplicationsPublic(Schema):
    data: list[ApplicationPublic]
    count: int


class ApplicationJobCreate(Schema):
    model_config = ConfigDict(extra="forbid")
    operation: Literal["install", "update", "check", "rollback"]


class ApplicationJobPublic(Schema):
    id: str
    application_id: str
    operation: str
    status: str
    task_id: str
    created_at: float
    started_at: float | None = None
    finished_at: float | None = None
    error: str | None = None


class ApplicationJobsPublic(Schema):
    data: list[ApplicationJobPublic]
    count: int


class ApplicationMenuItem(Schema):
    id: str
    name: str
    description: str
    category: str
    icon: str
    embedded: bool
    trusted_content: bool
    frame_maximized: bool
    public_access: bool
    install_method: Literal["external", "upload", "github_release", "github_repo_files"]
    ready: bool


class ApplicationMenu(Schema):
    data: list[ApplicationMenuItem]
    count: int


class ApplicationLaunch(ApplicationMenuItem):
    url: str
    expires_at: float | None = None
    session_token: str | None = Field(default=None, repr=False)


class ApplicationSessionRenew(Schema):
    session_token: str = Field(
        min_length=43, max_length=43, pattern=r"^[A-Za-z0-9_-]+$", repr=False
    )


class ApplicationSessionPublic(Schema):
    expires_at: float
