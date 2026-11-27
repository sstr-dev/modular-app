"""Settings fields shared by integrations with a URL and an API token."""

from collections.abc import Callable

from pydantic import BaseModel, Field, SecretStr, field_validator
from pydantic.config import JsonDict

from app.core.config import http_url

URL: JsonDict = {"kind": "url"}


class TokenConnection(BaseModel):
    """URL the backend calls, optional URL for browser links, API token."""

    url: str | None = Field(default=None, title="URL", json_schema_extra=URL)
    public_url: str | None = Field(
        default=None,
        title="Public URL",
        description="Address for links in the browser, if it differs from the "
        "URL the backend uses (e.g. an internal container name).",
        json_schema_extra=URL,
    )
    token: SecretStr | None = Field(default=None, title="API token")
    timeout_seconds: float = Field(default=10, gt=0, le=120, title="Timeout (seconds)")

    _urls = field_validator("url", "public_url")(http_url)

    @property
    def web_base(self) -> str:
        return self.public_url or self.url or ""


def require_token(label: str) -> Callable[[TokenConnection], None]:
    """`Section.check`: a URL needs a token."""

    def check(config: TokenConnection) -> None:
        if config.url and not config.token:
            raise ValueError(f"The {label} URL requires an API token")

    return check
