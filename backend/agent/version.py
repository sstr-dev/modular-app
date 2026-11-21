"""Version this agent reports to the backend in its hello message."""

import os
from importlib.metadata import PackageNotFoundError, version

PACKAGE = "modular-app-agent"


def agent_version() -> str:
    """APP_VERSION (container images), else the installed package, else "dev"."""
    if value := os.environ.get("APP_VERSION", "").strip():
        return value
    try:
        return version(PACKAGE)
    except PackageNotFoundError:
        return "dev"
