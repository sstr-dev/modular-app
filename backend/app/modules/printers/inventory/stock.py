"""Low-stock thresholds for inventory spools.

The threshold comes from the spool itself (`SpoolThreshold`), its material in
the filament library (`FilamentType.low_stock_g`) or the inventory setting
`low_stock_g`; 0
disables the warning. After usage is booked, a spool that dropped to its
threshold with this print raises `printers.spool_low` once.
"""

from dataclasses import dataclass

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core import domain_events
from app.core.datetime import get_datetime_utc
from app.modules.printers.inventory.base import LABELS, Spool, grams
from app.modules.printers.models import (
    FilamentType,
    Printer,
    PrinterLogEntry,
    SpoolThreshold,
)


@dataclass
class Thresholds:
    default: float
    materials: dict[str, float]
    # Own thresholds of spools of the active provider.
    spools: dict[int, float]

    def of(self, spool: Spool) -> float:
        own = self.spools.get(spool.id)
        if own is not None:
            return own
        return self.materials.get((spool.material or "").lower(), self.default)


async def thresholds(session: AsyncSession, provider: str | None) -> Thresholds:
    from app.modules.printers.settings import inventory_config

    default = (await inventory_config(session)).low_stock_g
    materials = {
        item.name.lower(): item.low_stock_g
        for item in (await session.exec(select(FilamentType))).all()
        if item.low_stock_g is not None
    }
    spools = (
        {
            row.spool_id: row.low_stock_g
            for row in (
                await session.exec(
                    select(SpoolThreshold).where(SpoolThreshold.provider == provider)
                )
            ).all()
        }
        if provider
        else {}
    )
    return Thresholds(default, materials, spools)


def is_low(spool: Spool, limit: float) -> bool:
    return (
        limit > 0
        and spool.remaining_weight is not None
        and spool.remaining_weight <= limit
    )


async def mark[S: Spool](
    session: AsyncSession, provider: str | None, spools: list[S]
) -> list[S]:
    limits = await thresholds(session, provider)
    return [
        spool.model_copy(
            update={
                "low_stock": is_low(spool, limits.of(spool)),
                "threshold_g": limits.of(spool),
                "low_stock_g": limits.spools.get(spool.id),
            }
        )
        for spool in spools
    ]


async def set_threshold(
    session: AsyncSession, provider: str, spool_id: int, low_stock_g: float | None
) -> None:
    """Store or remove (None) a spool's own threshold; the caller commits."""
    row = await session.get(SpoolThreshold, (provider, spool_id))
    if low_stock_g is None:
        if row is not None:
            await session.delete(row)
        return
    if row is None:
        row = SpoolThreshold(provider=provider, spool_id=spool_id, low_stock_g=0)
    row.low_stock_g = low_stock_g
    row.updated_at = get_datetime_utc()
    session.add(row)


async def check_after_use(
    session: AsyncSession,
    printer: Printer,
    provider: str,
    spool: Spool,
    tool: int,
    used_mm: float | None,
    used_g: float | None,
) -> bool:
    """Log and publish when this booking took the spool to its threshold."""
    limit = (await thresholds(session, provider)).of(spool)
    if not is_low(spool, limit):
        return False
    used = used_g or (
        grams(used_mm, spool.diameter_mm, spool.density) if used_mm else None
    )
    remaining = spool.remaining_weight or 0.0
    if used and remaining + used <= limit:
        return False  # already low before this print
    note = (
        f"{LABELS.get(provider, provider)} spool #{spool.id} {spool.title} is low: "
        f"{remaining:.0f} g left (threshold {limit:.0f} g)"
    )
    session.add(PrinterLogEntry(printer_id=printer.id, kind="spool", note=note))
    await domain_events.publish(
        session,
        "printers.spool_low",
        domain_events.SpoolLow(
            printer_id=printer.id,
            printer_name=printer.name,
            group=printer.group,
            provider=provider,
            spool_id=spool.id,
            spool_name=spool.title,
            material=spool.material,
            tool=tool,
            remaining_g=round(remaining, 1),
            threshold_g=limit,
        ),
    )
    return True
