"""Measured spool weights, written to the inventory after confirmation.

A measurement is the spool's gross weight (filament + empty spool), from a
scale or typed in. Without `apply` it is a preview: remaining weight before and
after (gross minus the spool's tare). With `apply` it is sent to the inventory,
which subtracts the tare itself (FilaMan measurements, Spoolman measure).
Nothing is written without an explicit apply.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.exceptions import DomainError
from app.core.schemas import STRICT_RESPONSE_SCHEMA
from app.modules.audit.service import write_audit_log
from app.modules.printers import inventory
from app.modules.printers.inventory.base import LABELS, Spool


class MeasurementInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    gross_weight_g: float = Field(gt=0, le=20_000)
    # False: preview only; True: write to the inventory.
    apply: bool = False
    source: Literal["manual", "scale"] = "manual"


class MeasurementResult(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    spool_id: int
    gross_weight_g: float
    tare_g: float | None = None
    remaining_before_g: float | None = None
    # Gross minus tare; None without a known tare.
    remaining_after_g: float | None = None
    applied: bool = False
    # The spool as the inventory reports it after applying.
    spool: Spool | None = None


async def measure_spool(
    session: AsyncSession, spool_id: int, body: MeasurementInput, actor: str
) -> MeasurementResult:
    provider = await inventory.active()
    if provider is None:
        raise DomainError(status_code=409, detail="No spool inventory is configured")
    module = inventory.PROVIDERS[provider]
    spool = await module.get_spool(spool_id)
    tare = spool.spool_weight
    result = MeasurementResult(
        spool_id=spool.id,
        gross_weight_g=round(body.gross_weight_g, 1),
        tare_g=tare,
        remaining_before_g=spool.remaining_weight,
        remaining_after_g=round(max(0.0, body.gross_weight_g - tare), 1)
        if tare is not None
        else None,
    )
    if not body.apply:
        return result
    if tare is None:
        raise DomainError(
            status_code=422,
            detail=f"Set the empty spool weight in {LABELS[provider]} first",
        )
    await module.measure(
        spool.id,
        body.gross_weight_g,
        f"Weighed {result.gross_weight_g} g ({body.source})",
    )
    await write_audit_log(
        session,
        actor,
        "inventory.spool_measured",
        message=f"{LABELS[provider]} spool #{spool.id}: {result.gross_weight_g} g "
        f"gross ({body.source})",
    )
    result.applied = True
    try:
        result.spool = await module.get_spool(spool.id)
    except DomainError:
        pass  # written; the refreshed view is optional
    return result
