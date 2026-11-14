"""NFC tag UID assignments: which spool or filament profile a tag belongs to.

Works with any tag, also ones without filament data (ICODE SLIX-L, MIFARE
Classic): the UID alone identifies it. Where an assignment lives:

- spool, FilaMan active: FilaMan's own RFID fields of the spool (two slots),
  so FilaMan stations recognise the same tags; nothing is stored locally;
- spool, other inventory (Spoolman): local `tag_binding` row with provider;
- filament profile: local `tag_binding` row (any mode).

A UID has one owner: assigning moves it. Inventory outages are reported in
`TagOwner.error` and never break tag reading.
"""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import ConfigDict, model_validator
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.dependencies import SessionDep
from app.core.exceptions import DomainError
from app.core.schemas import STRICT_RESPONSE_SCHEMA, ErrorResponse, Schema
from app.modules.audit.service import write_audit_log
from app.modules.printers import inventory
from app.modules.printers.inventory import PROVIDERS
from app.modules.printers.inventory.base import Spool, normalize_uid
from app.modules.printers.models import FilamentProfile, TagBinding
from app.modules.rbac.dependencies import require_permission
from app.modules.users.models import User


class TagOwner(Schema):
    model_config = ConfigDict(**STRICT_RESPONSE_SCHEMA)
    uid: str
    # "inventory": the spool's own RFID fields (FilaMan); "local": this app.
    source: Literal["inventory", "local"] | None = None
    spool: Spool | None = None
    profile_id: uuid.UUID | None = None
    # Why the owner could not be determined (e.g. inventory unreachable).
    error: str | None = None


class TagAssignment(Schema):
    model_config = ConfigDict(extra="forbid")
    spool_id: int | None = None
    profile_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def one_target(self) -> TagAssignment:
        if (self.spool_id is None) == (self.profile_id is None):
            raise ValueError("Set either spool_id or profile_id")
        return self


def _uid(raw: str) -> str:
    uid = normalize_uid(raw)
    if not 4 <= len(uid) <= 32 or len(uid) % 2:
        raise DomainError(status_code=422, detail="Invalid tag UID")
    return uid


def _native(provider: str | None) -> bool:
    """The inventory stores tag UIDs on its spools itself."""
    return provider is not None and hasattr(PROVIDERS[provider], "spool_by_uid")


async def _linked(session: AsyncSession, provider: str, spool: Spool) -> Spool:
    from app.modules.printers.materials.profiles import link_spools

    linked: list[Spool] = await link_spools(session, provider, [spool])
    return linked[0]


async def resolve(session: AsyncSession, raw_uid: str) -> TagOwner:
    """Owner of a tag UID; empty owner when unassigned."""
    uid = _uid(raw_uid)
    owner = TagOwner(uid=uid)
    provider = await inventory.active()
    try:
        if provider and _native(provider):
            spool = await PROVIDERS[provider].spool_by_uid(uid)
            if spool is not None:
                owner.source = "inventory"
                owner.spool = await _linked(session, provider, spool)
                return owner
        row = await session.get(TagBinding, uid)
        if row is None:
            return owner
        if row.profile_id is not None:
            if await session.get(FilamentProfile, row.profile_id) is not None:
                owner.source = "local"
                owner.profile_id = row.profile_id
        elif provider and row.provider == provider and row.spool_id is not None:
            spool = await PROVIDERS[provider].get_spool(row.spool_id)
            owner.source = "local"
            owner.spool = await _linked(session, provider, spool)
    except DomainError as exc:
        owner.error = str(exc.detail)
    return owner


async def _release_inventory(provider: str | None, uid: str) -> None:
    if provider and _native(provider):
        module = PROVIDERS[provider]
        spool = await module.spool_by_uid(uid)
        if spool is not None:
            await module.release_uid(spool.id, uid)


async def assign(
    session: AsyncSession, raw_uid: str, body: TagAssignment, actor: str
) -> TagOwner:
    uid = _uid(raw_uid)
    provider = await inventory.active()
    row = await session.get(TagBinding, uid)
    if body.spool_id is not None:
        if provider is None:
            raise DomainError(
                status_code=409, detail="No spool inventory is configured"
            )
        module = PROVIDERS[provider]
        spool = await module.get_spool(body.spool_id)  # 404 when unknown
        if _native(provider):
            await module.assign_uid(spool.id, uid)
            if row is not None:
                await session.delete(row)
        else:
            row = row or TagBinding(uid=uid)
            row.provider, row.spool_id, row.profile_id = provider, spool.id, None
            session.add(row)
        target = f"spool {spool.id} ({spool.name})"
    else:
        profile = await session.get(FilamentProfile, body.profile_id)
        if profile is None:
            raise DomainError(status_code=404, detail="Filament profile not found")
        await _release_inventory(provider, uid)
        row = row or TagBinding(uid=uid)
        row.provider, row.spool_id, row.profile_id = None, None, profile.id
        session.add(row)
        target = f"profile {profile.name}"
    await write_audit_log(
        session, actor, "nfc.tag_assigned", message=f"Tag {uid}: {target}"
    )
    return await resolve(session, uid)


async def release(session: AsyncSession, raw_uid: str, actor: str) -> None:
    uid = _uid(raw_uid)
    await _release_inventory(await inventory.active(), uid)
    row = await session.get(TagBinding, uid)
    if row is not None:
        await session.delete(row)
    await write_audit_log(session, actor, "nfc.tag_released", message=f"Tag {uid}")


router = APIRouter(
    prefix="/nfc/tags",
    tags=["nfc"],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        502: {"model": ErrorResponse},
    },
)
Reader = Depends(require_permission("printers:read"))
Operator = Annotated[User, Depends(require_permission("printers:operate"))]


@router.get("/{uid}", response_model=TagOwner, dependencies=[Reader])
async def read_tag_owner(uid: str, session: SessionDep) -> TagOwner:
    """Spool or filament profile a tag UID is assigned to."""
    return await resolve(session, uid)


@router.put("/{uid}", response_model=TagOwner)
async def assign_tag(
    uid: str, body: TagAssignment, session: SessionDep, user: Operator
) -> TagOwner:
    """Assign a tag UID to a spool or a filament profile (moves it)."""
    return await assign(session, uid, body, user.email)


@router.delete("/{uid}", status_code=204)
async def release_tag(uid: str, session: SessionDep, user: Operator) -> None:
    """Remove a tag UID's assignment."""
    await release(session, uid, user.email)
