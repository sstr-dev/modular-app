"""Printer integrations editable on the settings page; env variables win.

Spool inventory (Spoolman/FilaMan) and Home Assistant are resolved per call
via `inventory_config()` and `home_assistant_config()`.
"""

from typing import Literal

from pydantic import BaseModel, Field, SecretStr, field_validator
from pydantic.config import JsonDict
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.exceptions import DomainError
from app.modules.app_settings import sections
from app.modules.printers.config import get_settings, http_url

URL: JsonDict = {"kind": "url"}
# Custom fields left by FilaMan's Spoolman import and common FilaMan extra fields.
DEFAULT_CUSTOM_FIELDS = (
    "nozzle_temp=spoolman_extra.default_temp_c; "
    "bed_temp=spoolman_extra.default_bed_temp_c; "
    "drying_temp=drying_temp; max_volumetric_speed=max_volumetric_speed; "
    "sku=article_number; notes=comment"
)


class InventoryConfig(BaseModel):
    provider: Literal["spoolman", "filaman"] | None = Field(
        default=None,
        title="Inventory",
        description="Receives filament usage; empty picks the only configured one.",
        json_schema_extra={"labels": {"spoolman": "Spoolman", "filaman": "FilaMan"}},
    )
    low_stock_g: float = Field(
        default=100,
        ge=0,
        le=100_000,
        title="Low-stock threshold (g)",
        description="Warn when a spool's remaining weight drops to this value; 0 "
        "disables. Materials can override it in the filament library.",
    )
    activate_loaded_spools: bool = Field(
        default=True,
        title="Activate loaded spools",
        description="Set a new, opened or drying spool to Active when it is "
        "loaded on a printer (FilaMan and the local inventory).",
    )
    spoolman_url: str | None = Field(
        default=None,
        title="Spoolman URL",
        description="e.g. http://spoolman:7912",
        json_schema_extra=URL,
    )
    spoolman_timeout_seconds: float = Field(
        default=10, gt=0, le=120, title="Spoolman timeout (seconds)"
    )
    filaman_url: str | None = Field(
        default=None,
        title="FilaMan URL",
        description="e.g. http://filaman:8000",
        json_schema_extra=URL,
    )
    filaman_api_key: SecretStr | None = Field(
        default=None,
        title="FilaMan API key",
        description="Profile → API keys; needs spool read and consumption permissions.",
    )
    filaman_timeout_seconds: float = Field(
        default=10, gt=0, le=120, title="FilaMan timeout (seconds)"
    )
    filaman_custom_fields: str = Field(
        default=DEFAULT_CUSTOM_FIELDS,
        max_length=2000,
        title="FilaMan custom fields",
        description="Fill empty profile fields from FilaMan custom fields: "
        "`field=path` separated by `;`, e.g. nozzle_temp=spoolman_extra.default_temp_c "
        "(nozzle_temp/bed_temp take [min,max] or min-max; notes stays local).",
    )
    filaman_printer_locations: bool = Field(
        default=True,
        title="Printers as locations",
        description="Move a spool loaded on a printer to the tool's FilaMan "
        "location (one per tool, named after the printer, created on first use) "
        "and back when it is removed. Needs the key's location and move "
        "permissions.",
    )

    _urls = field_validator("spoolman_url", "filaman_url")(http_url)

    @property
    def active(self) -> str | None:
        """Active provider, or None when no inventory is configured."""
        spoolman = bool(self.spoolman_url)
        filaman = bool(self.filaman_url and self.filaman_api_key)
        if self.provider == "spoolman":
            return "spoolman" if spoolman else None
        if self.provider == "filaman":
            return "filaman" if filaman else None
        if spoolman and filaman:
            return None
        if spoolman:
            return "spoolman"
        return "filaman" if filaman else None


def _check_inventory(config: InventoryConfig) -> None:
    from app.modules.printers.inventory.custom_fields import parse

    parse(config.filaman_custom_fields)  # ValueError names the bad entry
    if config.provider is None and config.spoolman_url and config.filaman_url:
        raise ValueError("Choose the inventory when Spoolman and FilaMan are both set")
    if config.filaman_url and not config.filaman_api_key:
        raise ValueError("The FilaMan URL requires an API key")


async def _test_inventory(config: InventoryConfig, _user: str) -> str:
    from app.modules.printers.inventory import PROVIDERS
    from app.modules.printers.inventory.base import LABELS

    name = config.active
    if name is None:
        raise DomainError(status_code=409, detail="No spool inventory is configured")
    version = await PROVIDERS[name].version()
    return f"Connected to {LABELS[name]}" + (f" {version}" if version else "")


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


def _check_home_assistant(config: HomeAssistantConfig) -> None:
    if config.url and not config.token:
        raise ValueError("The Home Assistant URL requires an access token")


async def _test_home_assistant(config: HomeAssistantConfig, _user: str) -> str:
    from app.modules.printers.power.home_assistant import client_for

    ha = client_for(config)
    if ha is None:
        raise DomainError(status_code=409, detail="Home Assistant is not configured")
    version = (await ha.config()).get("version")
    return "Connected to Home Assistant" + (f" {version}" if version else "")


INVENTORY = sections.register(
    sections.Section(
        key="inventory",
        label="Spool inventory",
        description="Spoolman or FilaMan as the source of truth for spools.",
        model=InventoryConfig,
        env=get_settings,
        env_names={
            "provider": "SPOOL_INVENTORY",
            "spoolman_url": "SPOOLMAN_URL",
            "spoolman_timeout_seconds": "SPOOLMAN_TIMEOUT_SECONDS",
            "filaman_url": "FILAMAN_URL",
            "filaman_api_key": "FILAMAN_API_KEY",
            "filaman_timeout_seconds": "FILAMAN_TIMEOUT_SECONDS",
        },
        order=20,
        groups={
            "provider": "General",
            "low_stock_g": "General",
            "activate_loaded_spools": "General",
            "spoolman_url": "Spoolman",
            "spoolman_timeout_seconds": "Spoolman",
            "filaman_url": "FilaMan",
            "filaman_api_key": "FilaMan",
            "filaman_timeout_seconds": "FilaMan",
            "filaman_custom_fields": "FilaMan",
            "filaman_printer_locations": "FilaMan",
        },
        check=_check_inventory,
        test=_test_inventory,
    )
)

HOME_ASSISTANT = sections.register(
    sections.Section(
        key="homeassistant",
        label="Home Assistant",
        description="Smart plugs per printer: measured energy, live power, switching.",
        model=HomeAssistantConfig,
        env=get_settings,
        env_names={
            "url": "HOMEASSISTANT_URL",
            "token": "HOMEASSISTANT_TOKEN",
            "timeout_seconds": "HOMEASSISTANT_TIMEOUT_SECONDS",
        },
        order=30,
        check=_check_home_assistant,
        test=_test_home_assistant,
    )
)


async def inventory_config(session: AsyncSession | None = None) -> InventoryConfig:
    return await sections.resolve(INVENTORY, session)


async def home_assistant_config(
    session: AsyncSession | None = None,
) -> HomeAssistantConfig:
    return await sections.resolve(HOME_ASSISTANT, session)
