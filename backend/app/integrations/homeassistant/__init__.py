"""Home Assistant: smart plugs (entity states, switching) and notify services."""

from app.integrations.base import Integration, register
from app.integrations.contracts import EntityStates, Notifier
from app.integrations.homeassistant.api import (
    LABEL,
    HomeAssistant,
    client,
    client_for,
)
from app.integrations.homeassistant.settings import (
    HOME_ASSISTANT,
    HomeAssistantConfig,
    home_assistant_config,
)

INTEGRATION = register(
    Integration(
        key="homeassistant",
        label=LABEL,
        section=HOME_ASSISTANT,
        capabilities=(EntityStates, Notifier),
        client=client,
        description="Smart plugs per printer and notifications.",
    )
)

__all__ = [
    "HomeAssistant",
    "HomeAssistantConfig",
    "client",
    "client_for",
    "home_assistant_config",
]
