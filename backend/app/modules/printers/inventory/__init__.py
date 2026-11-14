"""Optional spool inventory: Spoolman or FilaMan (one active at a time).

The inventory stays the source of truth for spools. This package lists spools
for selection, imports materials/colors into the filament library, assigns a
spool to each printer tool and books each recorded print's filament usage per
tool. Disabled unless Spoolman or FilaMan is configured (settings page or
env); outages never affect printing.
"""

from types import ModuleType

from app.core.exceptions import DomainError
from app.modules.printers.inventory import filaman, spoolman
from app.modules.printers.inventory.base import (
    LABELS,
    InventoryError,
    InventoryFilament,
    InventoryStatus,
    Spool,
)

PROVIDERS: dict[str, ModuleType] = {"spoolman": spoolman, "filaman": filaman}

__all__ = [
    "InventoryError",
    "InventoryFilament",
    "InventoryStatus",
    "Spool",
    "active",
    "client",
    "enabled",
    "status",
]


async def active() -> str | None:
    from app.modules.printers.settings import inventory_config

    return (await inventory_config()).active


async def enabled() -> bool:
    return await active() is not None


async def client() -> ModuleType:
    name = await active()
    if name is None:
        raise DomainError(status_code=409, detail="No spool inventory is configured")
    return PROVIDERS[name]


async def status() -> InventoryStatus:
    name = await active()
    if name is None:
        return InventoryStatus(enabled=False)
    base = InventoryStatus(provider=name, label=LABELS[name], enabled=True)  # type: ignore[arg-type]
    try:
        version = await PROVIDERS[name].version()
    except DomainError as exc:
        return base.model_copy(update={"error": exc.detail})
    return base.model_copy(update={"reachable": True, "version": version})
