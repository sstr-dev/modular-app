"""GitHub on the settings page (env variables win)."""

from pydantic import BaseModel, Field, SecretStr
from sqlmodel.ext.asyncio.session import AsyncSession

from app.integrations.github.config import get_settings
from app.modules.app_settings import sections

# Owner and repository names on GitHub.
NAME = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$"


class GitHubConfig(BaseModel):
    token: SecretStr | None = Field(
        default=None,
        title="Access token",
        description="Optional: read access (Contents) for private repositories; "
        "also raises the API limit from 60 to 5000 requests per hour. Used for "
        "GitHub plugin catalogs without their own token.",
    )
    timeout_seconds: float = Field(default=30, gt=0, le=300, title="Timeout (seconds)")


async def _test(config: GitHubConfig, _user: str) -> str:
    from app.integrations.github.api import client_for  # noqa: PLC0415

    limit = await client_for(config).rate_limit()
    who = "with token" if config.token else "without token"
    return (
        f"Connected {who}; {limit['remaining']} of {limit['limit']} API "
        "requests left this hour"
    )


GITHUB = sections.register(
    sections.Section(
        key="github",
        label="GitHub",
        description="Plugin catalogs in GitHub repositories (index file and "
        "release assets), added under Administration → Plugins.",
        model=GitHubConfig,
        env=get_settings,
        env_names={
            "token": "GITHUB_ACCESS_TOKEN",
            "timeout_seconds": "GITHUB_TIMEOUT_SECONDS",
        },
        order=60,
        test=_test,
    )
)


async def github_config(session: AsyncSession | None = None) -> GitHubConfig:
    return await sections.resolve(GITHUB, session)
