"""A spool loaded on or removed from a printer tool: status and location follow.

Runs after the assignment was committed and is best effort: the assignment
stays when the inventory refuses (e.g. the API key lacks a permission); the
printer log notes what failed.

- Loaded: a new, opened or drying spool becomes Active (FilaMan, local).
- FilaMan: the spool moves to the tool's location (named after the printer,
  plus " T<n>" on multi-tool printers), and back to its previous location
  when it is removed (unless it was moved since).
"""

import logging
from collections.abc import Awaitable, Callable

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import commit
from app.core.exceptions import DomainError
from app.modules.printers import inventory
from app.modules.printers.inventory import filaman
from app.modules.printers.inventory.base import LABELS, UNUSED_STATUSES, Spool
from app.modules.printers.models import Printer, PrinterLogEntry

logger = logging.getLogger(__name__)

type SpoolKey = tuple[str | None, int | None]


def _loaded_anywhere(printers: list[Printer], key: SpoolKey) -> bool:
    return any(
        (tool["spool_provider"], tool["spool_id"]) == key
        for printer in printers
        for tool in printer.tools
    )


async def follow(
    session: AsyncSession,
    printer: Printer,
    tool: int,
    spool: Spool | None,
    previous: SpoolKey,
    actor: str | None,
) -> None:
    """Update the inventory after `printer`'s tool got `spool` (None: cleared)
    instead of the `previous` spool. The assignment must be committed."""
    from app.modules.printers.settings import inventory_config

    config = await inventory_config(session)
    provider = await inventory.mode()
    where = printer.name + (f" T{tool}" if printer.tool_count > 1 else "")
    notes: list[str] = []
    current: SpoolKey = (provider, spool.id) if spool else (None, None)
    if current == previous:
        return

    async def attempt(action: str, step: Callable[[], Awaitable[None]]) -> None:
        try:
            await step()
        except DomainError as exc:
            logger.warning("%s for %s: %s", action, where, exc.detail)
            notes.append(f"{action} failed: {exc.detail}")

    if spool is not None:
        client = inventory.provider(provider, session)
        if (
            config.activate_loaded_spools
            and spool.status in UNUSED_STATUSES
            and hasattr(client, "set_status")
        ):

            async def activate() -> None:
                await client.set_status(spool.id, "active", f"Loaded on {where}")
                notes.append(f"{LABELS[provider]} #{spool.id} set to Active")

            await attempt("Setting Active", activate)
        if provider == "filaman" and config.filaman_printer_locations:

            async def load() -> None:
                location = await filaman.tool_location(
                    printer.id, tool, where, create=True
                )
                assert location is not None
                if await filaman.load_at(spool.id, location, f"Loaded on {where}"):
                    notes.append(f"FilaMan #{spool.id} moved to {where}")

            await attempt("Moving to the printer", load)

    old_provider, old_id = previous
    if (
        old_provider == "filaman"
        and old_id is not None
        and provider == "filaman"
        and config.filaman_printer_locations
        # Still on another tool of this (or any) printer: stays.
        and not _loaded_anywhere(
            list((await session.exec(select(Printer))).all()), previous
        )
    ):

        async def unload() -> None:
            location = await filaman.tool_location(
                printer.id, tool, where, create=False
            )
            if location is None:
                return
            back = await filaman.unload_from(old_id, location, f"Removed from {where}")
            if back is not None:
                notes.append(f"FilaMan #{old_id} moved back to {back or 'no location'}")

        await attempt("Moving back", unload)

    if notes:
        prefix = f"T{tool} " if printer.tool_count > 1 else ""
        session.add(
            PrinterLogEntry(
                printer_id=printer.id,
                kind="spool",
                note=f"{prefix}{'; '.join(notes)}",
                actor=actor,
            )
        )
        await commit(session)
