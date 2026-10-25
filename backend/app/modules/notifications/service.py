import logging
from asyncio import to_thread as run_in_threadpool
from pathlib import Path
from typing import Any

import emails
from jinja2 import Template
from pydantic.networks import EmailStr

from app.modules.notifications.config import get_settings
from app.modules.notifications.schemas import EmailData

# email, webhook?


def render_email_template(*, template_name: str, context: dict[str, Any]) -> str:
    template_str = (
        Path(__file__).resolve().parents[2] / "email-templates" / template_name
    ).read_text()
    template: Template = Template(template_str)
    html_content = template.render(context)
    return html_content


def send_email(*, email_to: str, subject: str = "", html_content: str = "") -> None:
    assert get_settings().emails_enabled, (
        "no provided configuration for email variables"
    )
    assert get_settings().EMAILS_FROM_EMAIL
    message = emails.message.Message(
        subject=subject,
        html=html_content,
        mail_from=(get_settings().EMAILS_FROM_NAME, get_settings().EMAILS_FROM_EMAIL),
    )
    smtp_options = {"host": get_settings().SMTP_HOST, "port": get_settings().SMTP_PORT}
    if get_settings().SMTP_TLS:
        smtp_options["tls"] = True
    elif get_settings().SMTP_SSL:
        smtp_options["ssl"] = True
    if get_settings().SMTP_USER:
        smtp_options["user"] = get_settings().SMTP_USER
    if get_settings().SMTP_PASSWORD:
        smtp_options["password"] = get_settings().SMTP_PASSWORD.get_secret_value()
    response = message.send(to=email_to, smtp=smtp_options)
    logger.info(f"send email result: {response}")


def generate_test_email(email_to: str) -> EmailData:
    project_name = get_settings().PROJECT_NAME
    subject = f"{project_name} - Test email"
    html_content = render_email_template(
        template_name="test_email.html",
        context={"project_name": get_settings().PROJECT_NAME, "email": email_to},
    )
    return EmailData(html_content=html_content, subject=subject)


def generate_reset_password_email(
    email_to: str, email: str, token: str, valid_hours: int
) -> EmailData:
    project_name = get_settings().PROJECT_NAME
    subject = f"{project_name} - Password recovery for user {email}"
    link = f"{get_settings().FRONTEND_HOST}/reset-password?token={token}"
    html_content = render_email_template(
        template_name="reset_password.html",
        context={
            "project_name": get_settings().PROJECT_NAME,
            "username": email,
            "email": email_to,
            "valid_hours": valid_hours,
            "link": link,
        },
    )
    return EmailData(html_content=html_content, subject=subject)


def generate_new_account_email(
    email_to: str, username: str, password: str
) -> EmailData:
    project_name = get_settings().PROJECT_NAME
    subject = f"{project_name} - New account for user {username}"
    html_content = render_email_template(
        template_name="new_account.html",
        context={
            "project_name": get_settings().PROJECT_NAME,
            "username": username,
            "password": password,
            "email": email_to,
            "link": get_settings().FRONTEND_HOST,
        },
    )
    return EmailData(html_content=html_content, subject=subject)


logger = logging.getLogger(__name__)


async def handle_test_email(*, email_to: EmailStr) -> dict[str, Any]:
    """
    Send a test email to the specified address. Requires an active superuser.
    """
    email_data = await run_in_threadpool(generate_test_email, email_to=email_to)
    await run_in_threadpool(
        send_email,
        email_to=email_to,
        subject=email_data.subject,
        html_content=email_data.html_content,
    )
    return {"message": "Test email sent"}
