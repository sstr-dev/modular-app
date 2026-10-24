from functools import lru_cache
from pathlib import Path

from app.core.config import ModuleSettings


class PluginsSettings(ModuleSettings):
    PLUGINS_DIR: Path = Path("./data/plugins")


@lru_cache
def get_settings() -> PluginsSettings:
    return PluginsSettings()
