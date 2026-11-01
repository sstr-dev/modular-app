from pydantic import BaseModel, ConfigDict, Field, HttpUrl, SecretStr, model_validator

from app.modules.auth.config import OIDCBootstrapSettings


class OIDCConfiguration(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: str | None = Field(
        default=None,
        min_length=1,
        max_length=100,
        pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$",
    )
    enabled: bool = False
    discovery_url: HttpUrl | None = Field(default=None, max_length=500)
    issuer_url: HttpUrl | None = None
    client_id: str | None = Field(default=None, min_length=1, max_length=255)
    scopes: str = Field(default="openid email profile", min_length=1, max_length=500)
    icon_url: HttpUrl | None = Field(default=None, max_length=500)
    button_text: str = Field(default="Login with SSO", min_length=1, max_length=100)
    auto_create_users: bool = False
    groups_claim: str = Field(default="groups", min_length=1, max_length=255)
    group_role_mapping: dict[str, list[str]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_configuration(self):
        if self.enabled and (self.issuer_url is None or not self.client_id):
            raise ValueError("Enabled OIDC requires issuer URL and client ID")
        if self.issuer_url is not None and len(str(self.issuer_url)) > 500:
            raise ValueError("Issuer URL exceeds 500 characters")
        if "openid" not in self.scopes.split():
            raise ValueError("Scopes must include openid")
        OIDCBootstrapSettings.validate_mapping(self.group_role_mapping)
        return self


class OIDCUpdate(OIDCConfiguration):
    client_secret: SecretStr | None = Field(default=None, repr=False)
    clear_client_secret: bool = False

    @model_validator(mode="after")
    def validate_secret(self):
        if self.client_secret is not None:
            if not self.client_secret.get_secret_value():
                raise ValueError("Client secret must not be empty")
            if self.clear_client_secret:
                raise ValueError("Cannot replace and remove the client secret together")
        return self


class OIDCRole(BaseModel):
    key: str
    name: str


class OIDCPublic(OIDCConfiguration):
    slug: str
    id: int
    callback_url: str
    client_secret_set: bool = False
    available_roles: list[OIDCRole] = Field(default_factory=list)


class OIDCLoginProvider(BaseModel):
    id: int
    button_text: str
    icon_url: HttpUrl | None = None
    # Populated once the provider-specific login entry point is implemented.
    login_url: str | None = None


class OIDCLoginSettings(BaseModel):
    """Public presentation of enabled providers; no credentials or internal settings."""

    enabled: bool = False
    providers: list[OIDCLoginProvider] = Field(default_factory=list)


class OIDCProviderList(BaseModel):
    callback_url_template: str
    providers: list[OIDCPublic]
    available_roles: list[OIDCRole]
