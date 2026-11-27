"""Forgejo: firmware images from the package registry (read-only)."""

from app.integrations.base import Integration, register
from app.integrations.contracts import FirmwareSource
from app.integrations.forgejo.api import LABEL, Forgejo, client, client_for
from app.integrations.forgejo.settings import FORGEJO, forgejo_config

INTEGRATION = register(
    Integration(
        key="forgejo",
        label=LABEL,
        section=FORGEJO,
        capabilities=(FirmwareSource,),
        client=client,
        description="Station firmware built by CI, imported from the package registry.",
    )
)

__all__ = ["Forgejo", "client", "client_for", "forgejo_config"]
