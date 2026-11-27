"""Environment settings for saved graph layouts."""

from functools import lru_cache

from app.core.config import ModuleSettings


class LayoutSettings(ModuleSettings):
    # Store dragged graph positions on the server (shared by all devices and
    # users) instead of only in each browser. Also editable on the settings
    # page (Graphs); this variable wins.
    GRAPH_SERVER_LAYOUTS: bool = False


@lru_cache
def get_settings() -> LayoutSettings:
    return LayoutSettings()
