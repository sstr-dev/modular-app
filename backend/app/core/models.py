"""Isolated ORM metadata: importing domains never changes legacy metadata."""

from typing import Any

from sqlalchemy.orm import QueryableAttribute, registry
from sqlmodel import SQLModel

# SQLModel defines its config type here and re-exports it only implicitly.
from sqlmodel._compat import SQLModelConfig

mapper_registry = registry()


class ORMModel(SQLModel, registry=mapper_registry):
    # Same as STRICT_RESPONSE_SCHEMA, typed for SQLModel.
    model_config = SQLModelConfig(json_schema_serialization_defaults_required=True)


def relation(attribute: object) -> QueryableAttribute[Any]:
    """A SQLModel relationship for loader options such as `selectinload`.

    SQLModel types relationships as their Python value (e.g. `list[Role]`), which
    the SQLAlchemy loader options do not accept.
    """
    if not isinstance(attribute, QueryableAttribute):
        raise TypeError("Expected a mapped relationship attribute")
    return attribute
