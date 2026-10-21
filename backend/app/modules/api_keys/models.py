import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Literal

from sqlalchemy import String
from sqlmodel import Field, Relationship

from app.core.models import ORMModel

if TYPE_CHECKING:
    from app.modules.users.models import User


class ApiKey(ORMModel, table=True):
    name: str = ""
    is_active: bool = True
    expires_at: datetime | None = None
    __tablename__ = "apikey"
    id: int | None = Field(default=None, primary_key=True)
    prefix: str = Field(index=True)
    hashed_key: str
    user_id: uuid.UUID = Field(foreign_key="user.id", nullable=False, index=True)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    last_used_at: datetime | None = None
    role: Literal["read_only", "read_write"] = Field(
        default="read_write", sa_type=String
    )
    allowed_ips: str = Field(default="0.0.0.0/0", sa_type=String)
    user: User = Relationship(back_populates="api_keys")
