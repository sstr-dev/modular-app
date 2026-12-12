import uuid
from datetime import datetime

from pydantic import JsonValue
from sqlalchemy import JSON, Column, DateTime, Text
from sqlmodel import Field

from app.core.datetime import get_datetime_utc
from app.core.models import ORMModel


class PluginSettings(ORMModel, table=True):
    """Persistent desired state; runtime instances and manifests remain in code."""

    __tablename__ = "plugin"

    id: str = Field(primary_key=True, max_length=64)
    enabled: bool = False
    show_in_nav: bool = False
    config: dict[str, JsonValue] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    created_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    updated_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class PluginCatalogSource(ORMModel, table=True):
    """An additional plugin catalog: a Forgejo repository (`kind="forgejo"`) or
    an index URL with a file URL pattern (`kind="url"`). The default catalog
    comes from the Forgejo settings section and is not stored here."""

    __tablename__ = "plugin_catalog"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    name: str = Field(max_length=100)
    kind: str = Field(max_length=16)
    enabled: bool = True
    #: forgejo: base URL of the instance; url: URL of the index file.
    url: str = Field(max_length=500)
    owner: str | None = Field(default=None, max_length=100)
    repository: str | None = Field(default=None, max_length=100)
    ref: str | None = Field(default=None, max_length=200)
    #: url: pattern with {id}, {package}, {version} and {file}.
    file_url: str | None = Field(default=None, max_length=500)
    #: Encrypted with DB_ENC_KEY; never returned.
    token: str | None = Field(default=None, sa_column=Column(Text))
    created_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    updated_at: datetime = Field(
        default_factory=get_datetime_utc,
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
