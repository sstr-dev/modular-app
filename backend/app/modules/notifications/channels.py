"""Notification channels: email, Pushover and Home Assistant notify services.

`deliver` sends one notice through the given channels and returns an error
message per failed channel; it never raises, so callers such as the event
dispatcher are not affected by an unreachable service.
"""

import asyncio
import html
import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING

import httpx2 as httpx

if TYPE_CHECKING:
    from app.modules.notifications.settings import NotificationConfig

logger = logging.getLogger(__name__)

PUSHOVER_URL = "https://api.pushover.net/1/messages.json"
TIMEOUT = 10.0


@dataclass
class Notice:
    title: str
    message: str
    # Raised by one level for failures (Pushover priority).
    urgent: bool = False
    url: str | None = None


class ChannelError(Exception):
    pass


async def send_pushover(config: NotificationConfig, notice: Notice) -> None:
    if not config.pushover_token or not config.pushover_user:
        raise ChannelError("Set the Pushover app token and user key")
    priority = min(1, config.pushover_priority + (1 if notice.urgent else 0))
    data = {
        "token": config.pushover_token.get_secret_value(),
        "user": config.pushover_user.get_secret_value(),
        "title": notice.title[:250],
        "message": notice.message[:1024],
        "priority": str(priority),
    }
    if notice.url:
        data["url"] = notice.url
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT, trust_env=False) as client:
            response = await client.post(PUSHOVER_URL, data=data)
    except httpx.HTTPError as exc:
        raise ChannelError(f"Pushover is unreachable ({type(exc).__name__})") from exc
    if response.status_code >= 400:
        try:
            errors = response.json().get("errors") or []
        except ValueError:
            errors = []
        detail = (
            "; ".join(str(error) for error in errors) or f"HTTP {response.status_code}"
        )
        raise ChannelError(f"Pushover rejected the message: {detail}")


async def send_homeassistant(config: NotificationConfig, notice: Notice) -> None:
    # The Home Assistant connection is configured with the printer integration.
    from app.core.exceptions import DomainError
    from app.modules.printers.power.home_assistant import client

    if not config.targets:
        raise ChannelError("Set Home Assistant notify services")
    ha = await client()
    if ha is None:
        raise ChannelError("Home Assistant is not configured")
    errors = []
    for target in config.targets:
        try:
            await ha.notify(target, notice.title, notice.message, notice.url)
        except DomainError as exc:
            errors.append(f"{target}: {exc.detail}")
    if errors:
        raise ChannelError("; ".join(errors))


async def send_email(
    config: NotificationConfig, notice: Notice, recipients: list[str]
) -> None:
    from app.modules.notifications import service

    if not config.enabled:
        raise ChannelError("Set the SMTP host and sender")
    if not recipients:
        raise ChannelError("Set email recipients")
    body = f"<p>{html.escape(notice.message).replace(chr(10), '<br>')}</p>"
    if notice.url:
        body += f'<p><a href="{html.escape(notice.url)}">Open</a></p>'
    for recipient in recipients:
        try:
            await asyncio.to_thread(
                service.send_email,
                email_to=recipient,
                subject=notice.title,
                html_content=body,
                config=config,
            )
        except Exception as exc:  # SMTP and connection errors
            raise ChannelError(f"Sending failed: {exc}") from exc


async def deliver(
    config: NotificationConfig,
    notice: Notice,
    channels: list[str],
    *,
    email_to: list[str] | None = None,
) -> dict[str, str | None]:
    """Send through each channel; returns None or the error per channel."""

    async def one(channel: str) -> str | None:
        try:
            if channel == "pushover":
                await send_pushover(config, notice)
            elif channel == "homeassistant":
                await send_homeassistant(config, notice)
            elif channel == "email":
                await send_email(config, notice, email_to or config.recipients)
            else:
                return "Unknown channel"
        except ChannelError as exc:
            logger.warning("Notification via %s failed: %s", channel, exc)
            return str(exc)
        except Exception as exc:
            logger.warning(
                "Notification via %s failed (%s)", channel, type(exc).__name__
            )
            return f"Failed ({type(exc).__name__})"
        return None

    results = await asyncio.gather(*(one(channel) for channel in channels))
    return dict(zip(channels, results, strict=True))
