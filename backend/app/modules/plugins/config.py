from functools import lru_cache
from pathlib import Path

from app.core.config import ModuleSettings


class PluginsSettings(ModuleSettings):
    PLUGINS_DIR: Path = Path("./data/plugins")
    # Development only (FASTAPI_ENV=development): a second, read-only folder
    # whose plugins are loaded from their source files, e.g. the plugins/
    # folder of a plugin repository. Changes are picked up within seconds and
    # debugger breakpoints in those files apply. Ignored in other environments.
    PLUGINS_DEV_DIR: Path | None = None


@lru_cache
def get_settings() -> PluginsSettings:
    return PluginsSettings()
