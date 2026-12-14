"""Notification settings, editable on the settings page (env variables win).

Email delivery (SMTP_* in env), Pushover and Home Assistant notify services,
plus which events are sent through which channels.
"""

from typing import Literal, cast

from pydantic import BaseModel, EmailStr, Field, SecretStr, field_validator
from pydantic.config import JsonDict
from sqlmodel.ext.asyncio.session import AsyncSession

from app.modules.app_settings import sections
from app.modules.notifications.config import get_settings

Channel = Literal["email", "pushover", "homeassistant"]
NotifyEvent = Literal[
    "printers.print_completed",
    "printers.print_failed",
    "printers.print_cancelled",
    "printers.print_paused",
    "printers.spool_low",
    "printers.powered_off",
    "printers.offline",
    "printers.maintenance_due",
    "production.awaiting_confirmation",
    "production.dispatch_failed",
    "production.project_completed",
    "assets.consumable_low",
    "assets.license_expiring",
    "assets.contract_notice_due",
    "assets.contract_ending",
    "assets.warranty_ending",
    "assets.maintenance_due",
]
EVENT_LABELS: dict[str, str] = {
    "printers.print_completed": "Print completed",
    "printers.print_failed": "Print failed",
    "printers.print_cancelled": "Print cancelled",
    "printers.print_paused": "Print paused",
    "printers.spool_low": "Spool low",
    "printers.powered_off": "Printer switched off automatically",
    "printers.offline": "Printer offline during a print",
    "printers.maintenance_due": "Printer maintenance due",
    "production.awaiting_confirmation": "Plate awaiting confirmation",
    "production.dispatch_failed": "Dispatch failed",
    "production.project_completed": "Project completed",
    "assets.consumable_low": "Consumable below minimum stock",
    "assets.license_expiring": "License expiring",
    "assets.contract_notice_due": "Contract notice deadline",
    "assets.contract_ending": "Contract ending",
    "assets.warranty_ending": "Warranty ending",
    "assets.maintenance_due": "Asset maintenance due",
}
CHANNEL_LABELS: dict[str, str] = {
    "email": "Email",
    "pushover": "Pushover",
    "homeassistant": "Home Assistant",
}


def _split(value: str | None) -> list[str]:
    return [item.strip() for item in (value or "").split(",") if item.strip()]


class NotificationConfig(BaseModel):
    channels: list[Channel] = Field(
        default_factory=list,
        title="Send event notifications via",
        json_schema_extra={"labels": cast(JsonDict, CHANNEL_LABELS)},
    )
    events: list[NotifyEvent] = Field(
        default_factory=lambda: cast(
            list[NotifyEvent],
            [
                "printers.print_completed",
                "printers.print_failed",
                "printers.spool_low",
                "production.awaiting_confirmation",
            ],
        ),
        title="Notify about",
        json_schema_extra={"labels": cast(JsonDict, EVENT_LABELS)},
    )

    smtp_host: str | None = Field(default=None, title="SMTP host")
    smtp_port: int = Field(default=587, ge=1, le=65535, title="SMTP port")
    smtp_tls: bool = Field(default=True, title="STARTTLS")
    smtp_ssl: bool = Field(default=False, title="SSL/TLS")
    smtp_user: str | None = Field(default=None, title="SMTP user")
    smtp_password: SecretStr | None = Field(default=None, title="SMTP password")
    from_email: EmailStr | None = Field(
        default=None, title="Sender address", json_schema_extra={"kind": "email"}
    )
    from_name: str | None = Field(
        default=None,
        title="Sender name",
        description="Defaults to the project name.",
    )
    email_recipients: str | None = Field(
        default=None,
        title="Email recipients",
        description="Comma-separated addresses for event notifications.",
    )
    pushover_token: SecretStr | None = Field(
        default=None,
        title="Pushover app token",
        description="Create an application at pushover.net.",
    )
    pushover_user: SecretStr | None = Field(
        default=None, title="Pushover user or group key"
    )
    pushover_priority: int = Field(
        default=0,
        ge=-2,
        le=1,
        title="Pushover priority",
        description="-2 lowest … 1 high; failures are sent one level higher.",
    )
    homeassistant_targets: str | None = Field(
        default=None,
        title="Home Assistant notify services",
        description="Pick from the services Home Assistant reports, or enter "
        "names comma-separated (e.g. mobile_app_pixel_8); uses the Home "
        "Assistant connection.",
    )

    @field_validator("channels", "events")
    @classmethod
    def unique(cls, value: list[str]) -> list[str]:
        return list(dict.fromkeys(value))

    @property
    def enabled(self) -> bool:
        """Email delivery is configured."""
        return bool(self.smtp_host and self.from_email)

    @property
    def recipients(self) -> list[str]:
        return _split(self.email_recipients)

    @property
    def targets(self) -> list[str]:
        return _split(self.homeassistant_targets)

    def missing(self, channel: str) -> str | None:
        """Why a channel cannot send, or None when it is configured."""
        if channel == "email":
            if not self.enabled:
                return "Set the SMTP host and sender"
            if not self.recipients:
                return "Set email recipients"
        elif channel == "pushover":
            if not self.pushover_token or not self.pushover_user:
                return "Set the Pushover app token and user key"
        elif channel == "homeassistant" and not self.targets:
            return "Set Home Assistant notify services"
        return None


# Email delivery uses the same settings.
MailConfig = NotificationConfig


def _check(config: NotificationConfig) -> None:
    if config.smtp_tls and config.smtp_ssl:
        raise ValueError("Choose either STARTTLS or SSL/TLS")
    for target in config.targets:
        if not target.replace("_", "").isalnum() or not target.islower():
            raise ValueError(
                f"Invalid Home Assistant notify service: {target} "
                "(use the name after notify., e.g. mobile_app_pixel_8)"
            )
    for channel in config.channels:
        if reason := config.missing(channel):
            raise ValueError(f"{CHANNEL_LABELS[channel]}: {reason}")


async def _test(config: NotificationConfig, user_email: str) -> str:
    """Send a test through every selected channel (email: to the admin)."""
    from app.core.exceptions import DomainError
    from app.modules.notifications import channels

    selected: list[str] = list(config.channels) or (["email"] if config.enabled else [])
    if not selected:
        raise DomainError(
            status_code=409, detail="Select a channel or configure email delivery"
        )
    results = await channels.deliver(
        config,
        channels.Notice(
            title="Test notification",
            message="Notifications from the print farm reach you here.",
        ),
        selected,
        email_to=[user_email],
    )
    failed = {name: error for name, error in results.items() if error}
    summary = ", ".join(
        f"{CHANNEL_LABELS[name]}: {error or 'sent'}" for name, error in results.items()
    )
    if failed:
        raise DomainError(status_code=502, detail=summary)
    return summary


async def _suggestions(
    _config: NotificationConfig, session: AsyncSession
) -> dict[str, list[sections.FieldOption]]:
    """Notify services of the configured Home Assistant."""
    from app.integrations.homeassistant import client

    ha = await client(session)
    if ha is None:
        return {}
    return {
        "homeassistant_targets": [
            sections.FieldOption(value=name, label=name)
            for name in await ha.notify_services()
            # Built-in services that are not a device.
            if name not in ("notify", "send_message", "persistent_notification")
        ]
    }


MAIL = sections.register(
    sections.Section(
        key="notifications",
        label="Notifications",
        description="Email, Pushover and Home Assistant notifications for print "
        "farm events.",
        model=NotificationConfig,
        env=get_settings,
        env_names={
            "smtp_host": "SMTP_HOST",
            "smtp_port": "SMTP_PORT",
            "smtp_tls": "SMTP_TLS",
            "smtp_ssl": "SMTP_SSL",
            "smtp_user": "SMTP_USER",
            "smtp_password": "SMTP_PASSWORD",
            "from_email": "EMAILS_FROM_EMAIL",
            "from_name": "EMAILS_FROM_NAME",
        },
        order=10,
        groups={
            "channels": "Delivery",
            "events": "Delivery",
            **dict.fromkeys(
                (
                    "smtp_host",
                    "smtp_port",
                    "smtp_tls",
                    "smtp_ssl",
                    "smtp_user",
                    "smtp_password",
                    "from_email",
                    "from_name",
                    "email_recipients",
                ),
                "Email",
            ),
            **dict.fromkeys(
                ("pushover_token", "pushover_user", "pushover_priority"), "Pushover"
            ),
            "homeassistant_targets": "Home Assistant",
        },
        check=_check,
        test=_test,
        suggestions=_suggestions,
    )
)


async def mail_config(session: AsyncSession | None = None) -> NotificationConfig:
    return await sections.resolve(MAIL, session)


notification_config = mail_config
