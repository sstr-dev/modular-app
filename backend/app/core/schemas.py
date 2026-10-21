from pydantic import BaseModel, ConfigDict


class Schema(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Message(Schema):
    message: str


class ErrorResponse(Schema):
    detail: str
