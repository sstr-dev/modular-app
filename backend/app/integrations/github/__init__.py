"""GitHub: repository files and release assets (read-only), for plugin catalogs."""

from app.integrations.base import Integration, register
from app.integrations.github.api import LABEL, GitHub, client, client_for
from app.integrations.github.settings import GITHUB, github_config

INTEGRATION = register(
    Integration(
        key="github",
        label=LABEL,
        section=GITHUB,
        capabilities=(),
        client=client,
        description="Plugin catalogs in GitHub repositories (index and release assets).",
    )
)

__all__ = ["GitHub", "client", "client_for", "github_config"]
