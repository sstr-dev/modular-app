"""Home Assistant REST client (states, history, services, notify)."""

from datetime import datetime
from typing import Any
from urllib.parse import quote

from sqlmodel.ext.asyncio.session import AsyncSession

from app.integrations.base import request_json
from app.integrations.contracts import EntityStates, Notifier
from app.integrations.homeassistant.settings import (
    HomeAssistantConfig,
    home_assistant_config,
)

LABEL = "Home Assistant"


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


def _conforms(ha: HomeAssistant) -> tuple[Notifier, EntityStates]:
    """mypy checks here that the client fulfils its contracts."""
    return ha, ha


def client_for(config: HomeAssistantConfig) -> HomeAssistant | None:
    if not config.url or not config.token:
        return None
    return HomeAssistant(
        config.url, config.token.get_secret_value(), config.timeout_seconds
    )


async def client(session: AsyncSession | None = None) -> HomeAssistant | None:
    """The configured client, or None when Home Assistant is not set up."""
    return client_for(await home_assistant_config(session))
