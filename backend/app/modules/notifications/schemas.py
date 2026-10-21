from pydantic import EmailStr

from app.core.schemas import Schema


class EmailData(Schema):
    html_content: str
    subject: str


class EmailPayload(Schema):
    email_to: EmailStr
    subject: str = ""
    html_content: str = ""
