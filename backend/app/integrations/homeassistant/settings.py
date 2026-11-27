"""Home Assistant connection on the settings page (env variables win)."""

from pydantic import BaseModel, Field, SecretStr, field_validator
from pydantic.config import JsonDict
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import http_url
from app.core.exceptions import DomainError
from app.integrations.homeassistant.config import get_settings
from app.modules.app_settings import sections

URL: JsonDict = {"kind": "url"}


class HomeAssistantConfig(BaseModel):
    url: str | None = Field(
        default=None,
        title="URL",
        description="e.g. http://homeassistant:8123",
        json_schema_extra=URL,
    )
    token: SecretStr | None = Field(
        default=None,
        title="Access token",
        description="Long-lived access token (Profile → Security).",
    )
    timeout_seconds: float = Field(default=10, gt=0, le=120, title="Timeout (seconds)")

    _url = field_validator("url")(http_url)


def _check(config: HomeAssistantConfig) -> None:
    if config.url and not config.token:
        raise ValueError("The Home Assistant URL requires an access token")


async def _test(config: HomeAssistantConfig, _user: str) -> str:
    from app.integrations.homeassistant.api import client_for  # noqa: PLC0415

    ha = client_for(config)
    if ha is None:
        raise DomainError(status_code=409, detail="Home Assistant is not configured")
    version = (await ha.config()).get("version")
    return "Connected to Home Assistant" + (f" {version}" if version else "")


# Key "homeassistant" as before the move: stored values stay valid.
HOME_ASSISTANT = sections.register(
    sections.Section(
        key="homeassistant",
        label="Home Assistant",
        description="Smart plugs per printer (energy, live power, switching) "
        "and notifications through Home Assistant notify services.",
        model=HomeAssistantConfig,
        env=get_settings,
        env_names={
            "url": "HOMEASSISTANT_URL",
            "token": "HOMEASSISTANT_TOKEN",
            "timeout_seconds": "HOMEASSISTANT_TIMEOUT_SECONDS",
        },
        order=30,
        check=_check,
        test=_test,
    )
)


async def home_assistant_config(
    session: AsyncSession | None = None,
) -> HomeAssistantConfig:
    return await sections.resolve(HOME_ASSISTANT, session)
