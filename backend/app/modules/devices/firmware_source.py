"""Firmware images from a package registry (Forgejo, built by CI): list the
published versions and import their images like an upload (docs/guide/devices.md).

Nothing is installed here: an imported image is offered under "Update
firmware" like an uploaded one.
"""

import hashlib
import io
import uuid
from typing import Any

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.exceptions import DomainError
from app.integrations.base import IntegrationError, with_capability
from app.integrations.contracts import FirmwareFile, FirmwareSource
from app.modules.devices import firmware
from app.modules.devices.config import get_settings
from app.modules.devices.models import DeviceFirmware

RELEASES = 10


async def _source(session: AsyncSession) -> tuple[str, FirmwareSource]:
    for integration in with_capability(FirmwareSource):
        client = await integration.client(session)
        if client is not None:
            source: FirmwareSource = client
            return integration.label, source
    raise DomainError(status_code=409, detail="No firmware registry is configured")


async def _imported(session: AsyncSession) -> dict[str, DeviceFirmware]:
    rows = (await session.exec(select(DeviceFirmware))).all()
    return {item.sha256: item for item in rows}


async def available(session: AsyncSession) -> dict[str, Any]:
    """Published versions with their images, each marked if it is here."""
    label, source = await _source(session)
    releases = await source.releases(RELEASES)
    imported = await _imported(session)
    by_name = {(item.version, item.filename): item for item in imported.values()}

    def here(version: str, file: FirmwareFile) -> uuid.UUID | None:
        """Imported before: same content, or same version and file name."""
        found = imported.get(file.sha256 or "") or by_name.get((version, file.name))
        return found.id if found else None

    return {
        "source": label,
        "package": source.package,
        "releases": [
            {
                "version": release.version,
                "created_at": release.created_at,
                "url": release.url,
                "files": [
                    {
                        "name": file.name,
                        "size": file.size,
                        "firmware_id": here(release.version, file),
                    }
                    for file in release.files
                    if file.name.lower().endswith(firmware.EXTENSION)
                ],
            }
            for release in releases
        ],
    }


async def import_release(
    session: AsyncSession, version: str, actor: str, client_ip: str
) -> dict[str, Any]:
    """Download the images of one version that are not here yet; each file on
    its own (one failing does not stop the others)."""
    label, source = await _source(session)
    release = next(
        (item for item in await source.releases(RELEASES) if item.version == version),
        None,
    )
    if release is None:
        raise DomainError(
            status_code=404, detail=f"{version} is not among the latest versions"
        )
    imported = await _imported(session)
    limit = get_settings().DEVICE_FIRMWARE_MAX_BYTES
    created: list[DeviceFirmware] = []
    skipped: list[dict[str, str]] = []
    for file in release.files:
        if not file.name.lower().endswith(firmware.EXTENSION):
            continue
        if file.sha256 and file.sha256 in imported:
            skipped.append({"name": file.name, "reason": "already here"})
            continue
        try:
            content = (await source.download(version, file.name, limit)).content
            digest = hashlib.sha256(content).hexdigest()
            if file.sha256 and digest != file.sha256:
                raise IntegrationError(
                    f"{file.name}: the download does not match the registry's hash"
                )
            created.append(
                await firmware.create_firmware(
                    session,
                    file.name,
                    io.BytesIO(content),
                    None,
                    f"From {label} package {source.package} {version}",
                    actor,
                    client_ip,
                )
            )
        except DomainError as exc:
            skipped.append({"name": file.name, "reason": str(exc.detail)})
    return {"created": created, "skipped": skipped}
