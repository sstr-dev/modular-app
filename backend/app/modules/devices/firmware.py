"""Firmware images and over-the-air updates for devices (docs/guide/devices.md).

An admin uploads an ESP32 app image (`firmware.bin`); chip and version are
read from the image. "Update firmware" sends the station a signed request
(`POST /api/v1/ota`, see `remote.py`) naming the image; the station downloads
it with its device token from `GET /devices/firmware/{id}/image`, checks size
and SHA-256, flashes the inactive OTA slot and restarts. The update counts as
done when a heartbeat reports the new version, as failed when the station
reports an error or nothing happens within DEVICE_UPDATE_TIMEOUT_MINUTES.
"""

import asyncio
import re
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, BinaryIO

from sqlmodel import col, func, or_, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core import storage
from app.core.database import commit
from app.core.datetime import get_datetime_utc
from app.core.exceptions import DomainError
from app.core.storage.integrity import REFERENCES
from app.modules.audit import service as audit_service
from app.modules.devices import remote
from app.modules.devices.config import get_settings
from app.modules.devices.models import Device, DeviceFirmware
from app.modules.devices.schemas import FirmwareUpdateStatus

NAMESPACE = "device-firmware"
EXTENSION = ".bin"
OTA_PATH = "/api/v1/ota"
OTA_TIMEOUT_S = 10
IMAGE_MAGIC = 0xE9
IMAGE_HEADER_BYTES = 24
# esp_chip_id_t in the extended image header (bytes 12-13, little endian).
CHIP_IDS = {
    0x0000: "esp32",
    0x0002: "esp32s2",
    0x0005: "esp32c3",
    0x0009: "esp32s3",
    0x000C: "esp32c2",
    0x000D: "esp32c6",
    0x0010: "esp32h2",
    0x0012: "esp32p4",
}
# Written by the station firmware (src/version.h) so the server can tell
# version and board from the image.
MARKER = re.compile(
    rb"STATION-FIRMWARE;version=([\x20-\x3a\x3c-\x7e]{1,64});"
    rb"board=([\x20-\x3a\x3c-\x7e]{0,128});"
)
MARKER_SCAN_BYTES = 16 * 1024 * 1024


# Image inspection ------------------------------------------------------------


def inspect_image(path: Path) -> dict[str, str | None]:
    """Chip, version and board of an ESP32 app image; 422 for anything else."""
    with path.open("rb") as source:
        header = source.read(IMAGE_HEADER_BYTES)
        if len(header) < IMAGE_HEADER_BYTES or header[0] != IMAGE_MAGIC:
            raise DomainError(
                status_code=422,
                detail="Not an ESP32 app image (use firmware.bin, not the merged factory image)",
            )
        chip = CHIP_IDS.get(int.from_bytes(header[12:14], "little"))
        if chip is None:
            raise DomainError(
                status_code=422, detail="Unknown chip in the image header"
            )
        content = header + source.read(MARKER_SCAN_BYTES)
    found = MARKER.search(content)
    version = found.group(1).decode().strip() if found else None
    board = found.group(2).decode().strip()[:64] if found else None
    return {"chip": chip, "version": version or None, "board": board or None}


def _chip_from_model(model: str) -> str | None:
    """ESP.getChipModel() ("ESP32-S3", "ESP32-D0WD-V3") -> IDF target."""
    name = model.lower().replace("-", "")
    if not name.startswith("esp32"):
        return None
    for target in sorted(CHIP_IDS.values(), key=len, reverse=True):
        if target != "esp32" and name.startswith(target):
            return target
    return "esp32"


def device_chip(inventory: dict[str, Any]) -> str | None:
    """IDF target of a device from its inventory (`chip_target` or `chip`)."""
    target = inventory.get("chip_target")
    if isinstance(target, str) and target in CHIP_IDS.values():
        return target
    model = inventory.get("chip")
    return _chip_from_model(model) if isinstance(model, str) else None


def safe_filename(name: str | None) -> str:
    name = Path(name or "").name.strip()
    if not name.lower().endswith(EXTENSION):
        raise DomainError(status_code=422, detail="Upload a .bin firmware image")
    if len(name) > 255 or any(ord(char) < 32 for char in name):
        raise DomainError(status_code=422, detail="Invalid file name")
    return name


# Firmware files --------------------------------------------------------------


def blob_key(item: DeviceFirmware) -> str:
    return storage.blob_key(NAMESPACE, item.sha256)


async def firmware_references(session: AsyncSession) -> set[str]:
    return set((await session.exec(select(DeviceFirmware.sha256).distinct())).all())


REFERENCES[NAMESPACE] = firmware_references


async def create_firmware(
    session: AsyncSession,
    name: str | None,
    source: BinaryIO,
    version: str | None,
    notes: str | None,
    actor: str,
    client_ip: str,
) -> DeviceFirmware:
    """Store an uploaded image; the version comes from the image or the form."""
    filename = safe_filename(name)
    limit = get_settings().DEVICE_FIRMWARE_MAX_BYTES
    async with storage.stage(source, limit) as staged:
        found = await asyncio.to_thread(inspect_image, staged.path)
        version = (version or "").strip() or found["version"]
        if not version:
            raise DomainError(
                status_code=422,
                detail="The image has no version marker; enter the version",
            )
        if found["version"] and version != found["version"]:
            raise DomainError(
                status_code=422,
                detail=f"The image reports version {found['version']!r}",
            )
        version = version[:64]
        await _check_unique(
            session, str(found["chip"]), found["board"], version, staged.sha256
        )
        item = DeviceFirmware(
            version=version,
            chip=str(found["chip"]),
            board=found["board"],
            filename=filename,
            size=staged.size,
            sha256=staged.sha256,
            notes=(notes or "").strip()[:500] or None,
            uploaded_by=actor,
        )
        session.add(item)
        await commit(session)
        try:
            await storage.commit(NAMESPACE, staged)
        except BaseException:
            await session.delete(item)
            await commit(session)
            raise
    await audit_service.write_audit_log(
        session,
        actor,
        "device.firmware.upload",
        client_ip=client_ip,
        message=f"{item.id} {item.version} {item.chip}",
    )
    await session.refresh(item)
    return item


async def _check_unique(
    session: AsyncSession, chip: str, board: str | None, version: str, sha256: str
) -> None:
    """409 for a repeated upload or a reused version with other content.

    Updates finish when a heartbeat reports the new version, so a version must
    name exactly one image per chip and board.
    """
    same = (
        await session.exec(
            select(DeviceFirmware).where(
                DeviceFirmware.chip == chip,
                col(DeviceFirmware.board).is_(None)
                if board is None
                else DeviceFirmware.board == board,
                or_(
                    DeviceFirmware.version == version,
                    DeviceFirmware.sha256 == sha256,
                ),
            )
        )
    ).first()
    if same is None:
        return
    if same.sha256 == sha256:
        raise DomainError(
            status_code=409,
            detail=f"This image is already uploaded as {same.version}",
        )
    raise DomainError(
        status_code=409,
        detail=(
            f"{version} for {chip} is already uploaded with other content; "
            "raise the firmware version"
        ),
    )


async def list_firmware(
    session: AsyncSession, skip: int, limit: int
) -> list[DeviceFirmware]:
    rows = await session.exec(
        select(DeviceFirmware)
        .order_by(col(DeviceFirmware.created_at).desc(), col(DeviceFirmware.id))
        .offset(skip)
        .limit(limit)
    )
    return list(rows.all())


async def get_firmware(session: AsyncSession, firmware_id: uuid.UUID) -> DeviceFirmware:
    item = await session.get(DeviceFirmware, firmware_id)
    if item is None:
        raise DomainError(status_code=404, detail="Firmware not found")
    return item


async def delete_firmware(
    session: AsyncSession, firmware_id: uuid.UUID, actor: str, client_ip: str
) -> None:
    item = await get_firmware(session, firmware_id)
    sha256 = item.sha256
    await session.delete(item)
    await audit_service.write_audit_log(
        session,
        actor,
        "device.firmware.delete",
        client_ip=client_ip,
        message=f"{firmware_id} {item.version}",
    )
    used = (
        await session.exec(
            select(func.count())
            .select_from(DeviceFirmware)
            .where(DeviceFirmware.sha256 == sha256)
        )
    ).one()
    if not used:
        await storage.get_store().delete(storage.blob_key(NAMESPACE, sha256))


# Updates ---------------------------------------------------------------------


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def update_status(raw: dict[str, Any]) -> FirmwareUpdateStatus | None:
    """Stored update state for the API; an unanswered update times out."""
    if not raw:
        return None
    status = FirmwareUpdateStatus.model_validate(raw)
    timeout = timedelta(minutes=get_settings().DEVICE_UPDATE_TIMEOUT_MINUTES)
    if status.state == "sent" and _aware(status.requested_at) + timeout < datetime.now(
        UTC
    ):
        status.state = "failed"
        status.error = "The device did not report the new version in time"
    return status


def check_compatible(device: Device, item: DeviceFirmware) -> None:
    """409 when the image cannot run on the device."""
    if item.kind != device.kind:
        raise DomainError(
            status_code=409, detail=f"This firmware is for {item.kind} devices"
        )
    actions = str((device.inventory or {}).get("actions") or "").split(",")
    if "ota" not in actions:
        raise DomainError(
            status_code=409,
            detail=(
                "The device firmware cannot update over the air; "
                "flash a current version over USB once"
            ),
        )
    chip = device_chip(device.inventory or {})
    if chip is None:
        raise DomainError(
            status_code=409, detail="The device did not report its chip yet"
        )
    if chip != item.chip:
        raise DomainError(
            status_code=409,
            detail=f"This firmware is for {item.chip}, the device has {chip}",
        )
    board = (device.inventory or {}).get("board")
    if item.board and isinstance(board, str) and board and board[:64] != item.board:
        raise DomainError(
            status_code=409,
            detail=f"This firmware is for board {item.board}, the device is {board}",
        )


async def start_update(
    session: AsyncSession,
    device: Device,
    firmware_id: uuid.UUID,
    actor: str,
    client_ip: str,
) -> Device:
    """Tell the device to install an image (signed request, it must be online)."""
    item = await get_firmware(session, firmware_id)
    if device.token_hash is None or not device.enabled:
        raise DomainError(
            status_code=409, detail="The device is not paired or disabled"
        )
    check_compatible(device, item)
    if device.firmware == item.version:
        raise DomainError(
            status_code=409, detail=f"The device already runs {item.version}"
        )
    # Recorded first, so the device may download the image as soon as it
    # has the request; rolled back below if the device cannot be asked.
    previous = dict(device.firmware_update or {})
    now = get_datetime_utc()
    device.firmware_update = {
        "firmware_id": str(item.id),
        "version": item.version,
        "state": "sent",
        "error": None,
        "requested_at": now.isoformat(),
        "finished_at": None,
        "requested_by": actor,
    }
    session.add(device)
    await session.commit()
    payload = {
        "path": f"/devices/firmware/{item.id}/image",
        "size": item.size,
        "sha256": item.sha256,
        "version": item.version,
    }
    try:
        await remote.call(device, OTA_PATH, payload, OTA_TIMEOUT_S)
    except DomainError:
        device.firmware_update = previous
        session.add(device)
        await session.commit()
        raise
    await audit_service.write_audit_log(
        session,
        actor,
        "device.firmware.update",
        client_ip=client_ip,
        message=f"{device.id} -> {item.version}",
    )
    await session.refresh(device)
    return device


async def image_for_device(
    session: AsyncSession, device: Device, firmware_id: uuid.UUID
) -> DeviceFirmware:
    """The image a device was told to install; nothing else is served to it."""
    pending = device.firmware_update or {}
    if pending.get("state") != "sent" or pending.get("firmware_id") != str(firmware_id):
        raise DomainError(
            status_code=404, detail="No update with this firmware is pending"
        )
    return await get_firmware(session, firmware_id)


def record_heartbeat(device: Device, firmware: str | None, error: str | None) -> None:
    """Finish a pending update from what a heartbeat reports (no commit)."""
    pending = device.firmware_update or {}
    if pending.get("state") != "sent":
        return
    finished = get_datetime_utc().isoformat()
    if firmware and firmware == pending.get("version"):
        device.firmware_update = {**pending, "state": "done", "finished_at": finished}
    elif error:
        device.firmware_update = {
            **pending,
            "state": "failed",
            "error": error[:128],
            "finished_at": finished,
        }
