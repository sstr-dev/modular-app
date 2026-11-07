"""Isolated ORM metadata: importing domains never changes legacy metadata."""

from sqlalchemy.orm import registry
from sqlmodel import SQLModel

from app.core.schemas import STRICT_RESPONSE_SCHEMA

mapper_registry = registry()


class ORMModel(SQLModel, registry=mapper_registry):
    model_config = STRICT_RESPONSE_SCHEMA
