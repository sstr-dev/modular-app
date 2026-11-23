"""Asset lifecycle: statuses and allowed transitions."""

from enum import StrEnum


class AssetStatus(StrEnum):
    ORDERED = "ordered"
    IN_STOCK = "in_stock"
    IN_USE = "in_use"
    REPAIR = "repair"
    RETIRED = "retired"
    DISPOSED = "disposed"


TRANSITIONS: dict[AssetStatus, frozenset[AssetStatus]] = {
    AssetStatus.ORDERED: frozenset(
        {AssetStatus.IN_STOCK, AssetStatus.IN_USE, AssetStatus.RETIRED}
    ),
    AssetStatus.IN_STOCK: frozenset(
        {AssetStatus.IN_USE, AssetStatus.REPAIR, AssetStatus.RETIRED}
    ),
    AssetStatus.IN_USE: frozenset(
        {AssetStatus.IN_STOCK, AssetStatus.REPAIR, AssetStatus.RETIRED}
    ),
    AssetStatus.REPAIR: frozenset(
        {AssetStatus.IN_STOCK, AssetStatus.IN_USE, AssetStatus.RETIRED}
    ),
    AssetStatus.RETIRED: frozenset({AssetStatus.IN_STOCK, AssetStatus.DISPOSED}),
    AssetStatus.DISPOSED: frozenset(),
}


def allowed(current: AssetStatus, target: AssetStatus) -> bool:
    return target in TRANSITIONS[current]
