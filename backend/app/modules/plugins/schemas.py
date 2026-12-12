import string
import uuid
from typing import Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    JsonValue,
    SecretStr,
    field_validator,
    model_validator,
)

from app.core.config import http_url
from app.core.schemas import STRICT_RESPONSE_SCHEMA
from app.integrations.forgejo.settings import NAME, REF

PLUGIN_ID = r"^[a-z][a-z0-9_-]{0,63}$"
# Release versions in the plugin catalog and of the application.
SEMVER = r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$"


class PluginManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str = Field(pattern=PLUGIN_ID)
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
    #: development: loaded from PLUGINS_DEV_DIR (development environment only).
    source: Literal["builtin", "installed", "development"] = "installed"
    error: str | None = None


class PluginsPublic(BaseModel):
    data: list[PluginPublic]
    count: int


class PluginDirectorySettings(BaseModel):
    plugins_dir: str | None
    #: PLUGINS_DEV_DIR when active (development environment only).
    dev_dir: str | None = None
    errors: dict[str, str]


class PluginCatalogEntry(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    id: str
    name: str
    description: str
    license: str | None
    homepage: str | None
    #: Newest release that is not known to be incompatible (else the newest).
    version: str
    min_app_version: str
    size: int
    #: "unknown" when the application version is not X.Y.Z (development, main builds).
    compatibility: Literal["compatible", "incompatible", "unknown"]
    installed_version: str | None
    update_available: bool


class PluginCatalogListing(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    #: "default" (Forgejo settings) or the id of an added catalog.
    key: str
    name: str
    kind: Literal["forgejo", "github", "url"]
    #: owner/repository@ref, or the index URL.
    location: str
    #: Why the catalog could not be read; its plugins are then empty.
    error: str | None
    plugins: list[PluginCatalogEntry]


class PluginCatalog(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    app_version: str
    catalogs: list[PluginCatalogListing]


class PluginCatalogInstall(BaseModel):
    model_config = ConfigDict(extra="forbid")
    catalog: str = Field(min_length=1, max_length=64)
    id: str = Field(pattern=PLUGIN_ID)
    version: str = Field(pattern=SEMVER)


# Placeholders of a file URL pattern; values are URL-encoded when filled in.
FILE_URL_FIELDS = {"id", "package", "version", "file"}


class PluginCatalogSourceFields(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=100)
    kind: Literal["forgejo", "github", "url"]
    enabled: bool = True
    #: forgejo: base URL of the instance; url: URL of index-v1.json;
    #: github: not needed (set to the repository page).
    url: str | None = Field(default=None, max_length=500)
    owner: str | None = Field(default=None, pattern=NAME)
    repository: str | None = Field(default=None, pattern=NAME)
    ref: str | None = Field(default=None, pattern=REF)
    #: url: e.g. https://plugins.example.com/{package}/{version}/{file}
    file_url: str | None = Field(default=None, max_length=500)

    _urls = field_validator("url", "file_url")(http_url)

    @model_validator(mode="after")
    def complete(self) -> Self:
        if self.kind in ("forgejo", "github"):
            if not self.owner or not self.repository:
                raise ValueError("A repository catalog needs owner and repository")
            if self.kind == "github":
                self.url = f"https://github.com/{self.owner}/{self.repository}"
            elif not self.url:
                raise ValueError("A Forgejo catalog needs the Forgejo URL")
            self.ref = self.ref or "main"
            self.file_url = None
            return self
        if not self.url:
            raise ValueError("A URL catalog needs the index URL")
        if not self.file_url:
            raise ValueError("A URL catalog needs a file URL pattern")
        try:
            names = {
                name
                for _text, name, _spec, _conversion in string.Formatter().parse(
                    self.file_url
                )
                if name is not None
            }
        except ValueError as exc:
            raise ValueError("Invalid file URL pattern") from exc
        if "file" not in names or not names <= FILE_URL_FIELDS:
            raise ValueError(
                "The file URL pattern must contain {file} and may use "
                "{id}, {package} and {version}"
            )
        self.owner = self.repository = self.ref = None
        return self


class PluginCatalogSourceCreate(PluginCatalogSourceFields):
    token: SecretStr | None = Field(default=None, max_length=500)


class PluginCatalogSourceUpdate(PluginCatalogSourceFields):
    #: Empty keeps the stored token; remove_token deletes it.
    token: SecretStr | None = Field(default=None, max_length=500)
    remove_token: bool = False


class PluginCatalogSourcePublic(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    id: uuid.UUID
    name: str
    kind: Literal["forgejo", "github", "url"]
    enabled: bool
    url: str
    owner: str | None
    repository: str | None
    ref: str | None
    file_url: str | None
    has_token: bool


class PluginCatalogSourcesPublic(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    data: list[PluginCatalogSourcePublic]
