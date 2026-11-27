"""Paperless-ngx: documents that stay in Paperless, attached by reference."""

from app.integrations.base import Integration, register
from app.integrations.contracts import DocumentStore
from app.integrations.paperless.api import LABEL, Paperless, client, client_for
from app.integrations.paperless.settings import PAPERLESS, paperless_config

INTEGRATION = register(
    Integration(
        key="paperless",
        label=LABEL,
        section=PAPERLESS,
        capabilities=(DocumentStore,),
        client=client,
        description="Documents attached to assets, contracts and services.",
    )
)

__all__ = ["Paperless", "client", "client_for", "paperless_config"]
