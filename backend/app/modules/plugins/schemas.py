from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, JsonValue

from app.core.schemas import STRICT_RESPONSE_SCHEMA


class PluginManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    name: str = Field(min_length=1, max_length=100)
    version: str = Field(min_length=1, max_length=50)
    description: str = Field(default="", max_length=2000)
    author: str | None = Field(default=None, max_length=200)
    homepage: HttpUrl | None = None
    license: str | None = Field(default=None, max_length=100)
    # Optional catalog app; its existing launch permissions still apply.
    app_id: str | None = Field(default=None, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    permission: str | None = Field(default=None, min_length=1, max_length=100)


class PluginConfiguration(BaseModel):
    model_config = ConfigDict(extra="forbid")
    config: dict[str, JsonValue]


class PluginNavigation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    show_in_nav: bool


class PluginMenuItem(BaseModel):
    id: str
    name: str
    app_id: str


class PluginMenu(BaseModel):
    data: list[PluginMenuItem]


class PluginPublic(PluginManifest):
    model_config = STRICT_RESPONSE_SCHEMA
    show_in_nav: bool = False
    enabled: bool
    status: Literal["disabled", "running", "error"]
    config: dict[str, JsonValue]
    config_schema: dict[str, JsonValue]
    error: str | None = None


class PluginsPublic(BaseModel):
    data: list[PluginPublic]
    count: int


class PluginDirectorySettings(BaseModel):
    plugins_dir: str | None
    errors: dict[str, str]
