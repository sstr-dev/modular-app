"""Reminders for licenses, contracts and warranties (background loop).

Runs hourly in the API process. A reminder is sent once per deadline: the
date it was sent for is stored on the row (restart-safe), and changing the
deadline clears it. Low stock is checked on every stock change instead
(`consumables.py`).
"""

import asyncio
import contextlib
import logging
from datetime import date, timedelta

from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core import domain_events
from app.core.database import SessionFactory, commit
from app.core.datetime import get_datetime_utc
from app.modules.assets.config import get_settings
from app.modules.assets.contracts import current_end, notice_date
from app.modules.assets.models import Asset, Contract, SoftwareLicense

logger = logging.getLogger(__name__)
INTERVAL_SECONDS = 3600


def _due(day: date | None, today: date, horizon: date) -> bool:
    return day is not None and today <= day <= horizon


async def _publish(
    session: AsyncSession,
    event: str,
    subject: object,
    title: str,
    day: date,
    detail: str,
) -> None:
    await domain_events.publish(
        session,
        event,
        domain_events.AssetReminder(
            subject_id=subject.id,  # type: ignore[attr-defined]
            title=title,
            detail=detail,
            due_date=day,
        ),
    )


async def sweep(session: AsyncSession, today: date | None = None) -> int:
    """Send due reminders; returns how many were sent."""
    today = today or get_datetime_utc().date()
    horizon = today + timedelta(days=get_settings().ASSET_REMINDER_DAYS)
    sent: list[tuple[str, object, str, date, str]] = []

    licenses = await session.exec(
        select(SoftwareLicense).where(
            col(SoftwareLicense.expires_date).between(today, horizon)
        )
    )
    for license_ in licenses.all():
        if license_.expiry_notified_date != license_.expires_date:
            assert license_.expires_date is not None
            license_.expiry_notified_date = license_.expires_date
            sent.append(
                ("assets.license_expiring", license_, license_.name,
                 license_.expires_date, "License expires")
            )  # fmt: skip

    contracts = await session.exec(
        select(Contract).where(col(Contract.status) == "active")
    )
    for contract in contracts.all():
        notice = notice_date(contract, today)
        if _due(notice, today, horizon) and contract.notice_notified_date != notice:
            assert notice is not None
            contract.notice_notified_date = notice
            sent.append(
                ("assets.contract_notice_due", contract, contract.name, notice,
                 "Last day to give notice")
            )  # fmt: skip
        end = current_end(contract, today)
        if (
            not contract.auto_renew
            and _due(end, today, horizon)
            and contract.end_notified_date != end
        ):
            assert end is not None
            contract.end_notified_date = end
            sent.append(
                (
                    "assets.contract_ending",
                    contract,
                    contract.name,
                    end,
                    "Contract ends",
                )
            )

    assets = await session.exec(
        select(Asset).where(
            col(Asset.warranty_end_date).between(today, horizon),
            col(Asset.status).not_in(("retired", "disposed")),
        )
    )
    for asset in assets.all():
        if asset.warranty_notified_date != asset.warranty_end_date:
            assert asset.warranty_end_date is not None
            asset.warranty_notified_date = asset.warranty_end_date
            sent.append(
                ("assets.warranty_ending", asset, asset.name, asset.warranty_end_date,
                 "Warranty ends")
            )  # fmt: skip

    # Mark first, then notify: a crash never repeats a sent reminder.
    await commit(session)
    for event, subject, title, day, detail in sent:
        await _publish(session, event, subject, title, day, detail)
    return len(sent)


class AssetReminders:
    """Hourly background loop of the API process."""

    def __init__(self, sessions: SessionFactory):
        self.sessions = sessions
        self.task: asyncio.Task[None] | None = None

    def start(self) -> None:
        self.task = asyncio.create_task(self.run())

    async def run(self) -> None:
        while True:
            try:
                async with self.sessions() as session:
                    await sweep(session)
            except Exception as exc:
                logger.warning("Asset reminder check failed (%s)", type(exc).__name__)
            await asyncio.sleep(INTERVAL_SECONDS)

    async def close(self) -> None:
        if self.task is not None:
            self.task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.task
