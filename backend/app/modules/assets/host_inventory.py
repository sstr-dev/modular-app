"""Inventory and vulnerabilities of hosts linked to assets, read live from
integrations with the `HostInventory` capability (Wazuh). Nothing is
stored; the external system stays the source."""

import uuid
from typing import Any

from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.exceptions import DomainError
from app.integrations.base import get_integration, with_capability
from app.integrations.contracts import (
    HostInventory,
    InventoryRows,
    Vulnerabilities,
    VulnerabilitySummary,
)
from app.modules.assets.models import AssetExternalRef

FIELDS = ("critical", "high", "medium", "low", "other")


def supports(system: str) -> bool:
    try:
        return HostInventory in get_integration(system).capabilities
    except DomainError:
        return False


async def _host(
    session: AsyncSession, link_id: uuid.UUID
) -> tuple[AssetExternalRef, HostInventory]:
    ref = await session.get(AssetExternalRef, link_id)
    if ref is None or not supports(ref.system):
        raise DomainError(status_code=404, detail="No host inventory for this link")
    integration = get_integration(ref.system)
    client = await integration.client(session)
    if client is None:
        raise DomainError(
            status_code=409, detail=f"{integration.label} is not configured"
        )
    host: HostInventory = client
    return ref, host


async def overview(session: AsyncSession, link_id: uuid.UUID) -> dict[str, Any]:
    """The lists the host offers and its vulnerability counts."""
    ref, host = await _host(session, link_id)
    summary = await host.vulnerability_summaries(ref.object_type, [ref.external_id])
    return {
        "lists": [
            {"key": key, "label": text} for key, text in host.inventory_lists.items()
        ],
        "summary": summary.get(ref.external_id, VulnerabilitySummary()),
    }


async def inventory_list(
    session: AsyncSession, link_id: uuid.UUID, kind: str, q: str | None, limit: int
) -> InventoryRows:
    ref, host = await _host(session, link_id)
    return await host.inventory_list(ref.object_type, ref.external_id, kind, q, limit)


async def vulnerabilities(
    session: AsyncSession,
    link_id: uuid.UUID,
    severity: str | None,
    q: str | None,
    limit: int,
) -> Vulnerabilities:
    ref, host = await _host(session, link_id)
    return await host.vulnerabilities(
        ref.object_type, ref.external_id, severity, q, limit
    )


async def summaries(session: AsyncSession) -> list[dict[str, Any]]:
    """Vulnerability counts per asset over all its linked hosts (e.g. both
    systems of a dual boot); unreachable systems are left out."""
    totals: dict[uuid.UUID, VulnerabilitySummary] = {}
    for integration in with_capability(HostInventory):
        refs = (
            await session.exec(
                select(AssetExternalRef).where(
                    col(AssetExternalRef.system) == integration.key,
                    col(AssetExternalRef.asset_id).is_not(None),
                    col(AssetExternalRef.missing_since).is_(None),
                )
            )
        ).all()
        if not refs:
            continue
        client = await integration.client(session)
        if client is None:
            continue
        host: HostInventory = client
        by_type: dict[str, list[AssetExternalRef]] = {}
        for ref in refs:
            by_type.setdefault(ref.object_type, []).append(ref)
        for object_type, items in by_type.items():
            try:
                found = await host.vulnerability_summaries(
                    object_type, [ref.external_id for ref in items]
                )
            except DomainError:
                continue
            for ref in items:
                summary = found.get(ref.external_id)
                if summary is None or ref.asset_id is None:
                    continue
                total = totals.setdefault(ref.asset_id, VulnerabilitySummary())
                for field in FIELDS:
                    setattr(
                        total, field, getattr(total, field) + getattr(summary, field)
                    )
    return [
        {"asset_id": asset_id, "summary": summary}
        for asset_id, summary in totals.items()
    ]
