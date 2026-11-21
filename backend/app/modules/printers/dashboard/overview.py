"""Read-only printer overview for authenticated users; no connection secrets."""

import math
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, ValidationError
from redis.exceptions import RedisError
from sqlmodel import select

from app.core.datetime import get_datetime_utc
from app.core.dependencies import SessionDep
from app.core.schemas import STRICT_RESPONSE_SCHEMA
from app.modules.agents.models import Agent
from app.modules.agents.schemas import AgentConfiguration
from app.modules.agents.store import communication_store
from app.modules.auth.dependencies import CurrentUser
from app.modules.printers.camera.config import CameraView
from app.modules.printers.camera.config import views as camera_views
from app.modules.printers.materials.colors import color_hex, material_name
from app.modules.printers.models import Printer
from app.modules.printers.schemas import ToolSlot
from app.modules.printers.service import list_printers
from app.modules.printers.wire import (
    PrinterConnection,
    PrinterMaterialSlot,
    PrinterMaterialUnit,
    PrinterMessage,
    PrinterState,
)
from app.modules.rbac.dependencies import PermissionKeysDep, require_permission

router = APIRouter(
    prefix="/printer-dashboard",
    tags=["printers"],
    dependencies=[Depends(require_permission("printers:read"))],
)


class Temperature(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    name: str
    current: float | None = None
    target: float | None = None


class MaterialSlotView(PrinterMaterialSlot):
    """Reported slot plus a readable material name and normalized color."""

    material_name: str | None = None
    color_hex: str | None = None


class PrinterOverview(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    id: uuid.UUID
    name: str
    provider: str = ""
    group: str | None
    model: str | None
    detected_model: str | None
    detected_name: str | None
    detected_version: str | None
    is_active: bool = True
    is_held: bool = False
    loaded_material: str | None = None
    loaded_color: str | None = None
    spool_provider: str | None = None
    spool_id: int | None = None
    tool_count: int = 1
    tools: list[ToolSlot] = Field(default_factory=list)
    connection: Literal["unknown", "online", "offline", "stale"] = "unknown"
    state: str = "unknown"
    message: str | None = None
    observed_at: datetime | None = None
    filename: str | None = None
    progress: float | None = None
    print_duration: float | None = None
    estimated_duration: float | None = Field(
        default=None, ge=0, description="Estimated total print duration in seconds"
    )
    current_layer: int | None = None
    total_layers: int | None = None
    current_object: str | None = None
    active_tool: str | None = None
    filament_used_mm: float | None = None
    active_material_slot: str | None = None
    last_material_slot: str | None = None
    material_slots: list[MaterialSlotView] = Field(default_factory=list)
    material_units: list[PrinterMaterialUnit] = Field(default_factory=list)
    temperatures: list[Temperature] = Field(default_factory=list)
    # The printer's cameras (name, orientation); empty without details.
    cameras: list[CameraView] = Field(default_factory=list)


class Dashboard(BaseModel):
    model_config = STRICT_RESPONSE_SCHEMA
    data: list[PrinterOverview]
    count: int
    live_available: bool = True


def timestamp(value: Any) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value)
        return parsed if parsed.tzinfo else None
    except ValueError, TypeError:
        return None


def number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return value if math.isfinite(value) else None


def apply_snapshot(
    view: PrinterOverview, row: dict[str, Any], online: bool, now: datetime
) -> None:
    payload = row.get("payload", {})
    standard = None
    if "schema_version" in payload:
        try:
            standard = PrinterMessage.validate_python(payload)
        except ValidationError:
            return
        if not isinstance(standard, (PrinterState, PrinterConnection)):
            return
    observed = timestamp(payload.get("observed_at"))
    if (
        observed is None
        or observed > now
        or (view.observed_at and observed <= view.observed_at)
    ):
        return
    view.observed_at = observed
    view.connection = (
        "offline"
        if not online
        else "stale"
        if (now - observed).total_seconds() > 90
        else "online"
    )
    if isinstance(standard, PrinterConnection):
        if standard.connection != "online":
            view.connection = standard.connection
        return
    if isinstance(standard, PrinterState):
        view.state = standard.state
        view.message = standard.message
        view.filename = standard.filename
        view.progress = standard.progress
        view.print_duration = standard.print_duration
        view.estimated_duration = standard.estimated_duration
        view.current_layer = standard.current_layer
        view.total_layers = standard.total_layers
        view.current_object = standard.current_object
        view.active_tool = standard.active_tool
        view.filament_used_mm = standard.filament_used_mm
        view.active_material_slot = standard.active_material_slot
        view.last_material_slot = standard.last_material_slot
        view.material_slots = [
            MaterialSlotView(
                **slot.model_dump(),
                material_name=material_name(slot.source_material_id),
                color_hex=color_hex(slot.source_color),
            )
            for slot in standard.material_slots
        ]
        view.material_units = standard.material_units
        view.temperatures = [
            Temperature(**item.model_dump()) for item in standard.temperatures
        ]
        return
    if row.get("topic") == "moonraker.connection":
        if payload.get("state") != "online":
            view.connection = "offline"
        return
    status = payload.get("status")
    if not isinstance(status, dict):
        return

    def obj(name: str) -> dict[str, Any]:
        value = status.get(name)
        return value if isinstance(value, dict) else {}

    stats, sd = obj("print_stats"), obj("virtual_sdcard")
    state = stats.get("state")
    view.state = (
        state
        if state in {"standby", "printing", "paused", "complete", "cancelled", "error"}
        else "unknown"
    )
    if obj("webhooks").get("state") in {"shutdown", "error"}:
        view.state = "error"
    filename = stats.get("filename")
    view.filename = filename[:1024] if isinstance(filename, str) else None
    progress = number(sd.get("progress"))
    view.progress = max(0, min(1, progress)) if progress is not None else None
    duration = number(stats.get("print_duration"))
    view.print_duration = max(0, duration) if duration is not None else None
    estimate = number(payload.get("estimated_duration"))
    view.estimated_duration = (
        estimate if estimate is not None and estimate >= 0 else None
    )
    view.temperatures = [
        Temperature(
            name=name,
            current=number(obj(name).get("temperature")),
            target=number(obj(name).get("target")),
        )
        for name in ("extruder", "heater_bed")
        if obj(name)
    ]


async def overview(
    session: SessionDep,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 24,
    group: Annotated[str | None, Query(max_length=128)] = None,
    printer_id: uuid.UUID | None = None,
    include_inactive: bool = False,
) -> Dashboard:
    if printer_id is None:
        inventory = await list_printers(
            session, skip, limit, group, None if include_inactive else True
        )
    else:
        printer = await session.get(Printer, printer_id)
        inventory = {
            "data": [printer] if printer else [],
            "count": int(printer is not None),
        }
    printers = {str(printer.id): printer for printer in inventory["data"]}
    views = {
        key: PrinterOverview(
            **{
                name: getattr(printer, name)
                for name in (
                    "id",
                    "name",
                    "provider",
                    "group",
                    "model",
                    "detected_model",
                    "detected_name",
                    "detected_version",
                    "is_active",
                    "is_held",
                    "loaded_material",
                    "loaded_color",
                    "spool_provider",
                    "spool_id",
                    "tool_count",
                    "tools",
                )
            },
            cameras=camera_views(printer.cameras),
        )
        for key, printer in printers.items()
    }
    result = Dashboard(data=list(views.values()), count=inventory["count"])
    if not printers:
        return result
    agents = (await session.exec(select(Agent).where(Agent.enabled == True))).all()  # noqa: E712
    assignments = []
    for agent in agents:
        if agent.applied_revision != agent.config_revision:
            continue
        instances = {
            str(instance.id): str(instance.config.get("printer_id"))
            for instance in AgentConfiguration.model_validate(
                agent.configuration
            ).instances
            if instance.enabled
            and str(instance.config.get("printer_id")) in printers
            and printers[str(instance.config.get("printer_id"))].provider
            == instance.plugin
        }
        if instances:
            assignments.append((agent, instances))
    now = get_datetime_utc().astimezone(UTC)
    try:
        async with communication_store() as store:
            presence = await store.presence([agent.id for agent, _ in assignments])
            candidates = []
            for (agent, instances), seen in zip(assignments, presence, strict=True):
                at = timestamp(seen.get("at")) if seen else None
                online = bool(
                    at
                    and seen is not None
                    and 0 <= (now - at).total_seconds() < 60
                    and seen.get("session_id") == str(agent.session_id)
                )
                rows = await store.messages(agent.id, store.settings.AGENT_COMMS_LIMIT)
                for row in rows:
                    key = instances.get(str(row.get("device_id")))
                    payload = row.get("payload", {})
                    if (
                        key
                        and row.get("type") == "event"
                        and (
                            row.get("topic")
                            in {"moonraker.status", "moonraker.connection"}
                            or (
                                payload.get("schema_version") == 1
                                and payload.get("kind") in {"state", "connection"}
                                and row.get("topic")
                                == f"{printers[key].provider}.{'status' if payload.get('kind') == 'state' else 'connection'}"
                            )
                        )
                        and payload.get("printer_id") == key
                        and payload.get("printer_version") == printers[key].version
                    ):
                        candidates.append((row, key, online))
            # Apply older snapshots first so a later disconnect retains last-known data.
            for row, key, online in sorted(
                candidates, key=lambda item: item[0].get("created_at", "")
            ):
                apply_snapshot(views[key], row, online, now)
    except RedisError, OSError:
        result.live_available = False
        for view in views.values():
            view.connection = "unknown"
    return result


def visible_dashboard(result: Dashboard, details: bool) -> Dashboard:
    if not details:
        for printer in result.data:
            printer.model = printer.model or printer.detected_model
            printer.detected_model = None
            printer.detected_name = None
            printer.detected_version = None
            printer.print_duration = None
            printer.estimated_duration = None
            printer.current_layer = None
            printer.total_layers = None
            printer.current_object = None
            printer.active_tool = None
            printer.filament_used_mm = None
            printer.active_material_slot = None
            printer.last_material_slot = None
            printer.material_slots = []
            printer.material_units = []
            printer.cameras = []
    return result


@router.get("/", response_model=Dashboard)
async def read_dashboard(
    session: SessionDep,
    current_user: CurrentUser,
    permission_keys: PermissionKeysDep,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 24,
    group: Annotated[str | None, Query(max_length=128)] = None,
    printer_id: uuid.UUID | None = None,
    include_inactive: bool = False,
) -> Dashboard:
    """Printers with live state; decommissioned ones only with include_inactive."""
    if printer_id is not None and not (
        current_user.is_superuser or "printers:details" in permission_keys
    ):
        raise HTTPException(status_code=403, detail="Permission denied")
    return visible_dashboard(
        await overview(session, skip, limit, group, printer_id, include_inactive),
        current_user.is_superuser or "printers:details" in permission_keys,
    )
