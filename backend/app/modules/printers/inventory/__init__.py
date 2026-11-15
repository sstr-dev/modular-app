"""Spool inventory: FilaMan or Spoolman when configured, else the local one.

A configured external inventory always takes precedence and stays the source
of truth for its spools; without one, the built-in local inventory
(`local.py`) is used. The package lists spools for selection, imports
materials/colors into the filament library, assigns a spool to each printer
tool and books each recorded print's filament usage per tool. Outages of an
external inventory never switch to the local one and never affect printing.
"""

from types import ModuleType
from typing import Any

from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.exceptions import DomainError
from app.modules.printers.inventory import filaman, spoolman
from app.modules.printers.inventory.base import (
    LABELS,
    InventoryError,
    InventoryFilament,
    InventoryStatus,
    Spool,
)

# External inventories (they lead the filament catalogue when active).
PROVIDERS: dict[str, ModuleType] = {"spoolman": spoolman, "filaman": filaman}
LOCAL = "local"

__all__ = [
    "LOCAL",
    "InventoryError",
    "InventoryFilament",
    "InventoryStatus",
    "Spool",
    "active",
    "client",
    "enabled",
    "mode",
    "provider",
    "status",
]


async def active() -> str | None:
    """Configured external inventory, or None (local inventory and catalogue)."""
    from app.modules.printers.settings import inventory_config

    return (await inventory_config()).active


async def mode() -> str:
    """Inventory that holds the spools: the external one, else `local`."""
    return await active() or LOCAL


async def enabled() -> bool:
    """An external inventory is configured."""
    return await active() is not None


def provider(name: str, session: AsyncSession) -> Any:
    """Client of an inventory: a provider module or the local inventory."""
    if name == LOCAL:
        from app.modules.printers.inventory.local import LocalInventory

        return LocalInventory(session)
    if name not in PROVIDERS:
        raise DomainError(status_code=409, detail=f"Unknown spool inventory {name}")
    return PROVIDERS[name]


async def client(session: AsyncSession) -> Any:
    """Client of the inventory in use (see `mode`)."""
    return provider(await mode(), session)


async def web_url(name: str, spool_id: int) -> str | None:
    """The spool in the external inventory's web UI."""
    from app.modules.printers.settings import inventory_config

    config = await inventory_config()
    base = {"spoolman": config.spoolman_url, "filaman": config.filaman_url}.get(name)
    return PROVIDERS[name].web_url(base.rstrip("/"), spool_id) if base else None


async def status() -> InventoryStatus:
    name = await mode()
    base = InventoryStatus(provider=name, label=LABELS[name], enabled=True)  # type: ignore[arg-type]
    if name == LOCAL:
        return base.model_copy(update={"reachable": True})
    try:
        version = await PROVIDERS[name].version()
    except DomainError as exc:
        return base.model_copy(update={"error": exc.detail})
    return base.model_copy(update={"reachable": True, "version": version})
