"""Optional domain settings; rename the class and environment prefix on copy."""

from pydantic_settings import SettingsConfigDict

from app.core.config import ModuleSettings


class BlueprintSettings(ModuleSettings):
    model_config = SettingsConfigDict(env_prefix="BLUEPRINT_", extra="ignore")
