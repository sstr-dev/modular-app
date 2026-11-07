from pydantic import BaseModel, ConfigDict

# Fields with defaults are always serialized, so mark them required in response
# schemas. This keeps generated client types (frontend, agent plugins) strict;
# it only changes the OpenAPI output, never validation or serialization.
STRICT_RESPONSE_SCHEMA = ConfigDict(json_schema_serialization_defaults_required=True)


class Schema(BaseModel):
    model_config = ConfigDict(from_attributes=True, **STRICT_RESPONSE_SCHEMA)


class Message(Schema):
    message: str


class ErrorResponse(Schema):
    detail: str
