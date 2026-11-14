"""Low-stock thresholds for inventory spools.

The threshold comes from the spool's material in the filament library
(`FilamentType.low_stock_g`) or the inventory setting `low_stock_g`; 0
disables the warning. After usage is booked, a spool that dropped to its
threshold with this print raises `printers.spool_low` once.
"""

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core import domain_events
from app.modules.printers.inventory.base import LABELS, Spool, grams
from app.modules.printers.models import FilamentType, Printer, PrinterLogEntry


async def thresholds(session: AsyncSession) -> tuple[float, dict[str, float]]:
    from app.modules.printers.settings import inventory_config

    default = (await inventory_config(session)).low_stock_g
    materials = {
        item.name.lower(): item.low_stock_g
        for item in (await session.exec(select(FilamentType))).all()
        if item.low_stock_g is not None
    }
    return default, materials


def threshold(spool: Spool, default: float, materials: dict[str, float]) -> float:
    return materials.get((spool.material or "").lower(), default)


def is_low(spool: Spool, limit: float) -> bool:
    return (
        limit > 0
        and spool.remaining_weight is not None
        and spool.remaining_weight <= limit
    )


async def mark(session: AsyncSession, spools: list[Spool]) -> list[Spool]:
    default, materials = await thresholds(session)
    return [
        spool.model_copy(
            update={"low_stock": is_low(spool, threshold(spool, default, materials))}
        )
        for spool in spools
    ]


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
    default, materials = await thresholds(session)
    limit = threshold(spool, default, materials)
    if not is_low(spool, limit):
        return False
    used = used_g or (
        grams(used_mm, spool.diameter_mm, spool.density) if used_mm else None
    )
    remaining = spool.remaining_weight or 0.0
    if used and remaining + used <= limit:
        return False  # already low before this print
    note = (
        f"{LABELS.get(provider, provider)} spool #{spool.id} {spool.name} is low: "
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
            spool_name=spool.name,
            material=spool.material,
            tool=tool,
            remaining_g=round(remaining, 1),
            threshold_g=limit,
        ),
    )
    return True
