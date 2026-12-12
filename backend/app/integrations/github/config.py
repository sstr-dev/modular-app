"""GitHub environment settings (win over the settings page)."""

from functools import lru_cache

from pydantic import Field, SecretStr

from app.core.config import ModuleSettings


class GitHubSettings(ModuleSettings):
    # Optional token (fine-grained, read-only "Contents" on the repositories):
    # needed for private repositories, and raises the API limit from 60 to
    # 5000 requests per hour. Not GITHUB_TOKEN: CI runners set that one.
    GITHUB_ACCESS_TOKEN: SecretStr | None = None
    GITHUB_TIMEOUT_SECONDS: float = Field(default=30, gt=0, le=300)


@lru_cache
def get_settings() -> GitHubSettings:
    return GitHubSettings()
