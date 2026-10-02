"""Typed, backwards-compatible catalog descriptions without executable hooks."""

import re
from pathlib import PurePosixPath
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SLUG_PATTERN = r"^[a-z0-9][a-z0-9-]{0,63}$"


def validate_slug(value: str) -> str:
    """Accept a single portable directory and URL segment."""
    if re.fullmatch(SLUG_PATTERN, value) is None:
        raise ValueError("App ID must contain 1-64 lowercase letters, digits or hyphens")
    return value


class Installation(BaseModel):
    """Install static GitHub files or ZIPs, or configure service links."""

    type: Literal["github-release-zip", "github-repo-files", "zip", "link"]
    asset: str = Field(default="", max_length=200)
    strip_dir: str = Field(default="", max_length=200)
    entry: str = Field(default="", max_length=200)

    @field_validator("strip_dir", "entry")
    @classmethod
    def relative_path(cls, value: str) -> str:
        """Keep archive selection within the validated extraction directory."""
        path = PurePosixPath(value)
        if path.is_absolute() or ".." in path.parts or "\\" in value or ":" in value:
            raise ValueError("Archive paths must be relative without parent traversal")
        return value


class Source(BaseModel):
    """A GitHub repository, never a user-supplied download endpoint."""

    type: str = "github"
    repo: str = Field(default="", max_length=200)

    @field_validator("repo")
    @classmethod
    def repository(cls, value: str) -> str:
        if value and re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", value) is None:
            raise ValueError("Repository must be owner/name")
        return value


class UpdatePolicy(BaseModel):
    """Cache duration for release checks; installs always resolve the latest release."""

    interval: float = Field(default=86400, ge=60, le=31536000)


class CatalogEntry(BaseModel):
    """Accept the previous manager's catalog format and validate destinations."""

    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=2000)
    category: str = Field(default="Apps", max_length=100)
    url: str = Field(default="", max_length=2048)
    homepage: str = Field(default="", max_length=2048)
    iframe: bool = True
    install: Installation
    source: Source = Field(default_factory=Source)
    update: UpdatePolicy = Field(default_factory=UpdatePolicy)

    @field_validator("url", "homepage")
    @classmethod
    def destination(cls, value: str) -> str:
        if not value:
            return value
        parsed = urlsplit(value)
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or "\\" in value
            or any(ord(char) <= 32 for char in value)
        ):
            raise ValueError("Use an HTTP(S) URL without credentials")
        _ = parsed.port
        return value

    @model_validator(mode="after")
    def release_source(self) -> CatalogEntry:
        if self.install.type == "github-release-zip" and (
            not self.source.repo or not self.install.asset
        ):
            raise ValueError("Release installations need a repository and asset pattern")
        if self.install.type == "github-repo-files":
            if not self.source.repo or not self.install.asset.strip():
                raise ValueError("Repository installations need a repository and selected files")
            paths = self.install.asset.splitlines()
            for path in paths:
                if (
                    not path or path != str(PurePosixPath(path))
                    or any(ord(char) < 32 for char in path)
                ):
                    raise ValueError("Select one repository file path per line")
                Installation.relative_path(path)
            if len(paths) != len(set(paths)):
                raise ValueError("Repository file selection contains duplicates")
        return self
