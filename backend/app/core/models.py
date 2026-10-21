"""Isolated ORM metadata: importing domains never changes legacy metadata."""

from sqlalchemy.orm import registry
from sqlmodel import SQLModel

mapper_registry = registry()


class ORMModel(SQLModel, registry=mapper_registry):
    pass
