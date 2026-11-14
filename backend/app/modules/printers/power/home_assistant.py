"""Home Assistant client and the per-printer smart-plug configuration.

`EnergyMeter` lives on the printer (`Printer.energy_meter`), apart from the
agent configuration: agents do not need it and changing it must not bump the
printer version. Home Assistant's URL and token come from the settings page
(`printers/settings.py`) or the environment.
"""

import logging
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import quote

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.schemas import STRICT_RESPONSE_SCHEMA
from app.modules.printers.inventory.base import request_json
from app.modules.printers.models import (
    Printer,
)

logger = logging.getLogger(__name__)
if TYPE_CHECKING:
    from app.modules.printers.settings import HomeAssistantConfig


LABEL = "Home Assistant"
ENTITY = r"^[a-z_]+\.[a-z0-9_]+$"
# Entities that can switch the plug, called with <domain>.turn_on/turn_off.
SWITCH_ENTITY = r"^(switch|input_boolean)\.[a-z0-9_]+$"
# Factors to kWh and W.
ENERGY_UNITS = {"wh": 0.001, "kwh": 1.0, "mwh": 1000.0}
POWER_UNITS = {"w": 1.0, "kw": 1000.0}


class EnergyMeter(BaseModel):
    """Entities of the printer's smart plug; the energy meter is preferred.

    `switch_entity` turns the plug on and off (manually, never while printing);
    a plug may be configured for switching only.
    """

    model_config = ConfigDict(extra="forbid", **STRICT_RESPONSE_SCHEMA)
    source: Literal["homeassistant"] = "homeassistant"
    energy_entity: str | None = Field(default=None, max_length=255, pattern=ENTITY)
    power_entity: str | None = Field(default=None, max_length=255, pattern=ENTITY)
    switch_entity: str | None = Field(
        default=None, max_length=255, pattern=SWITCH_ENTITY
    )
    # Switch off after a completed print once every hotend is below
    # `auto_off_below_c`, at the earliest `auto_off_delay_minutes` after it.
    auto_off: bool = False
    # Also after failed or cancelled prints (default: left on for inspection).
    auto_off_after_failed: bool = False
    auto_off_below_c: float = Field(default=50, ge=20, le=150)
    auto_off_delay_minutes: int = Field(default=5, ge=0, le=240)

    @model_validator(mode="after")
    def some_entity(self) -> EnergyMeter:
        if not (self.energy_entity or self.power_entity or self.switch_entity):
            raise ValueError("Set an energy, power or switch entity")
        if self.auto_off and not self.switch_entity:
            raise ValueError("Automatic switch-off needs a switch entity")
        return self


def meter_of(printer: Printer) -> EnergyMeter | None:
    if not printer.energy_meter:
        return None
    try:
        return EnergyMeter.model_validate(printer.energy_meter)
    except ValidationError:
        return None


# Home Assistant -----------------------------------------------------------


class HomeAssistant:
    def __init__(self, url: str, token: str, timeout: float):
        self.base = url
        self.headers = {"Authorization": f"Bearer {token}"}
        self.timeout = timeout

    async def call_service(self, domain: str, service: str, entity: str) -> None:
        await request_json(
            LABEL,
            "POST",
            f"{self.base}/api/services/{domain}/{service}",
            timeout=self.timeout,
            headers=self.headers,
            json={"entity_id": entity},
        )

    async def notify(
        self, target: str, title: str, message: str, url: str | None = None
    ) -> None:
        """Send through a notify service, e.g. notify.mobile_app_<device>."""
        body: dict[str, Any] = {"title": title, "message": message}
        if url:
            body["data"] = {"url": url, "clickAction": url}
        await request_json(
            LABEL,
            "POST",
            f"{self.base}/api/services/notify/{target}",
            timeout=self.timeout,
            headers=self.headers,
            json=body,
        )

    async def get(self, path: str, **params: str) -> Any:
        return await request_json(
            LABEL,
            "GET",
            self.base + path,
            timeout=self.timeout,
            headers=self.headers,
            params=params or None,
        )

    async def config(self) -> dict[str, Any]:
        data = await self.get("/api/config")
        return data if isinstance(data, dict) else {}

    async def notify_services(self) -> list[str]:
        """Names of the notify services (`notify.<name>`), sorted."""
        data = await self.get("/api/services")
        for item in data or []:
            if isinstance(item, dict) and item.get("domain") == "notify":
                services = item.get("services")
                if isinstance(services, dict):
                    return sorted(str(name) for name in services)
        return []

    async def states(self) -> list[dict[str, Any]]:
        data = await self.get("/api/states")
        return [item for item in data or [] if isinstance(item, dict)]

    async def state(self, entity: str) -> dict[str, Any]:
        data = await self.get(f"/api/states/{entity}")
        return data if isinstance(data, dict) else {}

    async def history(
        self, entity: str, start: datetime, end: datetime
    ) -> list[dict[str, Any]]:
        """States of one entity, starting with its state at `start`."""
        data = await self.get(
            f"/api/history/period/{quote(start.isoformat(), safe='')}",
            filter_entity_id=entity,
            end_time=end.isoformat(),
            minimal_response="",
            significant_changes_only="0",
        )
        if not isinstance(data, list) or not data or not isinstance(data[0], list):
            return []
        return [item for item in data[0] if isinstance(item, dict)]


def client_for(config: HomeAssistantConfig) -> HomeAssistant | None:
    if not config.url or not config.token:
        return None
    return HomeAssistant(
        config.url, config.token.get_secret_value(), config.timeout_seconds
    )


async def client(session: AsyncSession | None = None) -> HomeAssistant | None:
    from app.modules.printers.settings import home_assistant_config

    return client_for(await home_assistant_config(session))
