"""Switching inventories: references to spools of another inventory.

Printer tools, NFC tag bindings and low-stock thresholds store the inventory
(`provider`) with each spool id. After a switch (e.g. FilaMan configured
while local spools were in use, or the other way round) these references are
not used anymore. They are listed here and moved explicitly to spools of the
active inventory, or cleared; nothing is matched automatically.
"""

import uuid
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, computed_field
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import commit
from app.core.exceptions import DomainError
from app.core.schemas import STRICT_RESPONSE_SCHEMA
from app.modules.audit.service import write_audit_log
from app.modules.printers import inventory
from app.modules.printers.inventory.base import LABELS, Spool, display_name
from app.modules.printers.models import (
    FilamentProfile,
    LocalSpool,
    Printer,
    PrinterLogEntry,
    SpoolThreshold,
    TagBinding,
)


class ToolReference(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    printer_id: uuid.UUID
    printer_name: str
    tool: int
    material: str | None = None
    color: str | None = None


class SpoolReference(BaseModel):
    """One spool of another inventory and what refers to it."""

    model_config = STRICT_RESPONSE_SCHEMA
    provider: str
    provider_label: str
    spool_id: int
    # Known for local spools and from the tools' loaded filament.
    name: str | None = None
    material: str | None = None
    color_hex: str | None = None
    tools: list[ToolReference] = []
    tags: list[str] = []
    threshold_g: float | None = None
    # Spool of the active inventory with the same name or material and color.
    suggestion: int | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def title(self) -> str | None:
        return display_name(None, self.material, self.name) or None


class Remap(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: str = Field(max_length=32)
    spool_id: int
    # Spool of the active inventory; None clears the references.
    target_spool_id: int | None


class RemapInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[Remap] = Field(min_length=1, max_length=500)
    # Archive local spools that were moved to the external inventory.
    archive_local: bool = False


class RemapResult(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    tools: int = 0
    tags: int = 0
    thresholds: int = 0
    archived: int = 0


def _key(provider: str | None, spool_id: int | None) -> tuple[str, int] | None:
    if not provider or spool_id is None:
        return None
    return provider, spool_id


async def _collect(
    session: AsyncSession, active: str
) -> dict[tuple[str, int], SpoolReference]:
    refs: dict[tuple[str, int], SpoolReference] = {}

    def ref(provider: str, spool_id: int) -> SpoolReference:
        return refs.setdefault(
            (provider, spool_id),
            SpoolReference(
                provider=provider,
                provider_label=LABELS.get(provider, provider),
                spool_id=spool_id,
            ),
        )

    for printer in (await session.exec(select(Printer))).all():
        for tool in printer.tools:
            key = _key(tool["spool_provider"], tool["spool_id"])
            if key is None or key[0] == active:
                continue
            item = ref(*key)
            item.tools.append(
                ToolReference(
                    printer_id=printer.id,
                    printer_name=printer.name,
                    tool=tool["index"],
                    material=tool["material"],
                    color=tool["color"],
                )
            )
            item.material = item.material or tool["material"]
    for binding in (await session.exec(select(TagBinding))).all():
        key = _key(binding.provider, binding.spool_id)
        if key is not None and key[0] != active:
            ref(*key).tags.append(binding.uid)
    for threshold in (await session.exec(select(SpoolThreshold))).all():
        if threshold.provider != active:
            ref(
                threshold.provider, threshold.spool_id
            ).threshold_g = threshold.low_stock_g
    # Thresholds alone are no reason to ask for a mapping.
    return {key: item for key, item in refs.items() if item.tools or item.tags}


async def _describe_local(session: AsyncSession, items: list[SpoolReference]) -> None:
    from app.modules.printers.inventory.local import to_spool

    for item in items:
        if item.provider != inventory.LOCAL:
            continue
        row = await session.get(LocalSpool, item.spool_id)
        if row is None:
            continue
        profile = (
            await session.get(FilamentProfile, row.profile_id)
            if row.profile_id
            else None
        )
        spool = to_spool(row, profile)
        item.name, item.material, item.color_hex = (
            spool.name,
            spool.material,
            spool.color_hex,
        )


def _norm(value: str | None) -> str:
    return (value or "").strip().lower()


def suggest(item: SpoolReference, targets: list[Spool]) -> int | None:
    """Unique target with the same name, else the same material and color."""
    if item.name:
        same = [spool for spool in targets if _norm(spool.name) == _norm(item.name)]
        if len(same) == 1:
            return same[0].id
    if item.material and item.color_hex:
        same = [
            spool
            for spool in targets
            if _norm(spool.material) == _norm(item.material)
            and _norm(spool.color_hex) == _norm(item.color_hex)
        ]
        if len(same) == 1:
            return same[0].id
    return None


async def count(session: AsyncSession) -> int:
    return len(await _collect(session, await inventory.mode()))


async def list_references(session: AsyncSession) -> list[SpoolReference]:
    active = await inventory.mode()
    items = sorted(
        (await _collect(session, active)).values(),
        key=lambda item: (item.provider, item.spool_id),
    )
    await _describe_local(session, items)
    try:
        targets = await inventory.provider(active, session).list_spools()
    except DomainError:
        targets = []  # suggestions are optional
    for item in items:
        item.suggestion = suggest(item, targets)
    return items


async def remap(session: AsyncSession, body: RemapInput, actor: str) -> RemapResult:
    """Move (or clear) references to spools of the active inventory."""
    from app.modules.printers.materials.profiles import profile_for_filament
    from app.modules.printers.nfc.bindings import _native

    active = await inventory.mode()
    client = inventory.provider(active, session)
    result = RemapResult()
    printers = (await session.exec(select(Printer))).all()
    loaded: list[tuple[Printer, int, Spool, tuple[str, int]]] = []
    for item in body.items:
        if item.provider == active:
            raise DomainError(
                status_code=422, detail="References of the active inventory stay"
            )
        target: Spool | None = None
        profile_id: Any = None
        if item.target_spool_id is not None:
            target = await client.get_spool(item.target_spool_id)  # 404 if unknown
            profile = await profile_for_filament(session, active, target.filament_id)
            profile_id = profile.id if profile else None
        source = f"{LABELS.get(item.provider, item.provider)} #{item.spool_id}"
        moved = f"{LABELS[active]} #{target.id} {target.title}" if target else "none"
        for printer in printers:
            for tool in printer.tools:
                if (tool["spool_provider"], tool["spool_id"]) != (
                    item.provider,
                    item.spool_id,
                ):
                    continue
                printer.set_tool(
                    tool["index"],
                    spool_provider=active if target else None,
                    spool_id=target.id if target else None,
                    profile_id=profile_id,
                )
                session.add(printer)
                if target is not None:
                    loaded.append(
                        (printer, tool["index"], target, (item.provider, item.spool_id))
                    )
                prefix = f"T{tool['index']} " if printer.tool_count > 1 else ""
                session.add(
                    PrinterLogEntry(
                        printer_id=printer.id,
                        kind="spool",
                        note=f"{prefix}Spool: {moved} (was {source})",
                        actor=actor,
                    )
                )
                result.tools += 1
        bindings = (
            await session.exec(
                select(TagBinding).where(
                    TagBinding.provider == item.provider,
                    TagBinding.spool_id == item.spool_id,
                )
            )
        ).all()
        for binding in bindings:
            if target is None:
                await session.delete(binding)
            elif _native(active):
                await client.assign_uid(target.id, binding.uid)
                await session.delete(binding)
            else:
                binding.provider, binding.spool_id = active, target.id
                session.add(binding)
            result.tags += 1
        threshold = await session.get(SpoolThreshold, (item.provider, item.spool_id))
        if threshold is not None:
            if target is not None and (
                await session.get(SpoolThreshold, (active, target.id)) is None
            ):
                session.add(
                    SpoolThreshold(
                        provider=active,
                        spool_id=target.id,
                        low_stock_g=threshold.low_stock_g,
                    )
                )
            await session.delete(threshold)
            result.thresholds += 1
        if (
            body.archive_local
            and target is not None
            and item.provider == inventory.LOCAL
        ):
            row = await session.get(LocalSpool, item.spool_id)
            if row is not None and row.status != "archived":
                row.status = "archived"
                session.add(row)
                result.archived += 1
        await session.flush()
    await write_audit_log(
        session,
        actor,
        "inventory.references_remapped",
        message=f"{len(body.items)} spool(s) to {LABELS[active]}: "
        f"{result.tools} tools, {result.tags} tags, {result.thresholds} thresholds",
    )
    await commit(session)
    from app.modules.printers.inventory.loading import follow

    for printer, index, spool, previous in loaded:
        await follow(session, printer, index, spool, previous, actor)
    return result
