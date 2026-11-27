"""Device API: pairing and heartbeat for devices, administration for superusers."""

import uuid
from typing import Annotated, Any

from fastapi import (
    APIRouter,
    Depends,
    Form,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse

from app.core import storage
from app.core.dependencies import SessionDep
from app.core.schemas import ErrorResponse
from app.modules.auth.dependencies import get_client_ip, get_current_active_superuser
from app.modules.devices import firmware, firmware_source, service
from app.modules.devices.dependencies import CurrentDevice
from app.modules.devices.schemas import (
    DeviceFirmwarePublic,
    DeviceJobPoll,
    DeviceJobPublic,
    DeviceJobResult,
    DevicePin,
    DevicePublic,
    DeviceUpdate,
    FirmwareUpdateRequest,
    Heartbeat,
    HeartbeatPublic,
    PairingClaim,
    PairingPoll,
    PairingRequest,
    PairingStarted,
    PairingStatus,
    RegistryFirmware,
    RegistryImport,
    RegistryImportResult,
)
from app.modules.users.models import User

router = APIRouter(prefix="/devices", tags=["devices"])
Admin = Annotated[User, Depends(get_current_active_superuser)]
_ADMIN_ERRORS: dict[int | str, dict[str, Any]] = {
    401: {"model": ErrorResponse, "description": "Authentication required"},
    403: {"model": ErrorResponse, "description": "Superuser access required"},
    404: {"model": ErrorResponse, "description": "Device not found"},
}
_DEVICE_ERRORS: dict[int | str, dict[str, Any]] = {
    401: {"model": ErrorResponse, "description": "Missing or invalid device token"},
    403: {"model": ErrorResponse, "description": "Device disabled"},
}


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


# Device side -----------------------------------------------------------------


@router.post(
    "/pairing",
    response_model=PairingStarted,
    status_code=status.HTTP_201_CREATED,
    summary="Start device pairing",
    responses={429: {"model": ErrorResponse, "description": "Too many open requests"}},
)
async def start_pairing(
    body: PairingRequest, session: SessionDep, request: Request, response: Response
) -> Any:
    """Called by a device without token. Returns a 6-digit code for its display
    and a secret to poll for the token; an admin enters the code in the UI."""
    _no_store(response)
    return await service.start_pairing(session, body, get_client_ip(request))


@router.post(
    "/pairing/{pairing_id}/poll",
    response_model=PairingStatus,
    summary="Poll device pairing",
    responses={404: {"model": ErrorResponse, "description": "Unknown or expired"}},
)
async def poll_pairing(
    pairing_id: uuid.UUID, body: PairingPoll, session: SessionDep, response: Response
) -> Any:
    """`pending` until the code was entered, then `approved` with the device token."""
    _no_store(response)
    return await service.poll_pairing(session, pairing_id, body.secret)


@router.post(
    "/heartbeat",
    response_model=HeartbeatPublic,
    summary="Device heartbeat",
    responses=_DEVICE_ERRORS,
)
async def heartbeat(
    body: Heartbeat,
    device: CurrentDevice,
    session: SessionDep,
    request: Request,
    response: Response,
) -> Any:
    """Report that the device is alive. After a token rotation the response
    carries the new token once."""
    _no_store(response)
    return await service.heartbeat(session, device, body, get_client_ip(request))


@router.post(
    "/jobs/next",
    response_model=DeviceJobPublic | None,
    summary="Fetch the next device job",
    responses=_DEVICE_ERRORS,
)
async def next_job(
    body: DeviceJobPoll, device: CurrentDevice, session: SessionDep, response: Response
) -> Any:
    """Long poll: the oldest pending job (now running), or `null` after
    `wait_s` seconds without one. Report the outcome with `/jobs/{id}/result`."""
    _no_store(response)
    await service.drop_old_jobs(session)
    return await service.next_job(session, device, body.wait_s)


@router.post(
    "/jobs/{job_id}/result",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Report a device job result",
    responses={
        **_DEVICE_ERRORS,
        404: {"model": ErrorResponse, "description": "Job not found"},
        409: {"model": ErrorResponse, "description": "Job expired or finished"},
    },
)
async def report_job_result(
    job_id: uuid.UUID, body: DeviceJobResult, device: CurrentDevice, session: SessionDep
) -> None:
    """Result of a job fetched with `/jobs/next`."""
    await service.finish_job(session, device, job_id, body)


@router.get(
    "/firmware/{firmware_id}/image",
    response_class=FileResponse,
    summary="Download firmware for an update",
    responses={
        **_DEVICE_ERRORS,
        404: {"model": ErrorResponse, "description": "No such update pending"},
    },
)
async def download_firmware_image(
    firmware_id: uuid.UUID, device: CurrentDevice, session: SessionDep
) -> Response:
    """The image the device was told to install with a signed `/api/v1/ota`
    request; other images are not served to devices."""
    item = await firmware.image_for_device(session, device, firmware_id)
    return await storage.blob_response(
        firmware.blob_key(item), item.filename, "application/octet-stream"
    )


# Firmware files (declared before /{device_id}) ---------------------------------


@router.get(
    "/firmware",
    response_model=list[DeviceFirmwarePublic],
    summary="List firmware files",
    responses=_ADMIN_ERRORS,
)
async def list_firmware(
    session: SessionDep,
    _user: Admin,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> Any:
    """Uploaded firmware images, newest first (superuser only)."""
    return await firmware.list_firmware(session, skip, limit)


@router.post(
    "/firmware",
    response_model=DeviceFirmwarePublic,
    status_code=status.HTTP_201_CREATED,
    summary="Upload firmware file",
    responses={
        **_ADMIN_ERRORS,
        413: {"model": ErrorResponse, "description": "File too large"},
        422: {"model": ErrorResponse, "description": "Not an ESP32 app image"},
    },
)
async def upload_firmware(
    file: UploadFile,
    session: SessionDep,
    user: Admin,
    request: Request,
    version: Annotated[str | None, Form(max_length=64)] = None,
    notes: Annotated[str | None, Form(max_length=500)] = None,
) -> Any:
    """Upload an ESP32 app image (`firmware.bin`, superuser only). Chip, board
    and version are read from the image; `version` is needed only for images
    without the station's version marker."""
    try:
        return await firmware.create_firmware(
            session,
            file.filename,
            file.file,
            version,
            notes,
            user.email,
            get_client_ip(request),
        )
    finally:
        await file.close()


@router.get(
    "/firmware/registry",
    response_model=RegistryFirmware,
    summary="Firmware versions in the package registry",
    responses={
        **_ADMIN_ERRORS,
        409: {"model": ErrorResponse, "description": "No registry configured"},
        502: {"model": ErrorResponse, "description": "The registry failed"},
    },
)
async def registry_firmware(session: SessionDep, _user: Admin) -> Any:
    """The latest versions of the firmware package (Forgejo, built by CI),
    each image marked if it is imported (superuser only)."""
    return await firmware_source.available(session)


@router.post(
    "/firmware/registry/import",
    response_model=RegistryImportResult,
    summary="Import a firmware version from the package registry",
    responses={
        **_ADMIN_ERRORS,
        409: {"model": ErrorResponse, "description": "No registry configured"},
        502: {"model": ErrorResponse, "description": "The registry failed"},
    },
)
async def import_registry_firmware(
    body: RegistryImport, session: SessionDep, user: Admin, request: Request
) -> Any:
    """Download the version's images that are not here yet and store them
    like an upload (checked against the registry's SHA-256). Nothing is
    installed; use "Update firmware" on the devices."""
    return await firmware_source.import_release(
        session, body.version, user.email, get_client_ip(request)
    )


@router.delete(
    "/firmware/{firmware_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete firmware file",
    responses={
        **_ADMIN_ERRORS,
        404: {"model": ErrorResponse, "description": "Firmware not found"},
    },
)
async def delete_firmware(
    firmware_id: uuid.UUID, session: SessionDep, user: Admin, request: Request
) -> None:
    """Remove an image (superuser only); a pending update with it fails."""
    await firmware.delete_firmware(
        session, firmware_id, user.email, get_client_ip(request)
    )


# Administration --------------------------------------------------------------


@router.post(
    "/pairing/claim",
    response_model=DevicePublic,
    status_code=status.HTTP_201_CREATED,
    summary="Pair device with code",
    responses={
        **_ADMIN_ERRORS,
        404: {"model": ErrorResponse, "description": "Unknown or expired code"},
    },
)
async def claim_pairing(
    body: PairingClaim, session: SessionDep, user: Admin, request: Request
) -> Any:
    """Enter the code a device shows; creates the device (superuser only)."""
    return await service.claim_pairing(
        session, body.code, body.name, body.pin, user.email, get_client_ip(request)
    )


@router.get(
    "/",
    response_model=list[DevicePublic],
    summary="List devices",
    responses=_ADMIN_ERRORS,
)
async def list_devices(
    session: SessionDep,
    _user: Admin,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> Any:
    """Paired devices with online state (superuser only)."""
    return await service.list_devices(session, skip, limit)


@router.get(
    "/{device_id}",
    response_model=DevicePublic,
    summary="Read device",
    responses=_ADMIN_ERRORS,
)
async def read_device(device_id: uuid.UUID, session: SessionDep, _user: Admin) -> Any:
    """One device without token hashes (superuser only)."""
    return await service.get_device(session, device_id)


@router.patch(
    "/{device_id}",
    response_model=DevicePublic,
    summary="Update device",
    responses=_ADMIN_ERRORS,
)
async def update_device(
    device_id: uuid.UUID,
    body: DeviceUpdate,
    session: SessionDep,
    user: Admin,
    request: Request,
) -> Any:
    """Rename, disable or enable a device (superuser only). A disabled device
    gets 403 until it is enabled again; its token stays."""
    return await service.update_device(
        session, device_id, body, user.email, get_client_ip(request)
    )


@router.post(
    "/{device_id}/rotate-token",
    response_model=DevicePublic,
    summary="Rotate device token",
    responses={
        **_ADMIN_ERRORS,
        409: {"model": ErrorResponse, "description": "Device has no token yet"},
    },
)
async def rotate_device_token(
    device_id: uuid.UUID, session: SessionDep, user: Admin, request: Request
) -> Any:
    """The next heartbeat hands out a new token; the old one stays valid until
    the device uses the new one (superuser only)."""
    return await service.request_rotation(
        session, device_id, user.email, get_client_ip(request)
    )


@router.post(
    "/{device_id}/pin",
    response_model=DevicePublic,
    summary="Set device PIN",
    responses={
        **_ADMIN_ERRORS,
        409: {"model": ErrorResponse, "description": "Device cannot be asked"},
        502: {"model": ErrorResponse, "description": "Device unreachable"},
        504: {"model": ErrorResponse, "description": "Device did not answer"},
    },
)
async def set_device_pin(
    device_id: uuid.UUID,
    body: DevicePin,
    session: SessionDep,
    user: Admin,
    request: Request,
) -> Any:
    """Set the PIN for the device's local settings page; sent to the device
    right away, which must be online (superuser only)."""
    return await service.set_pin(
        session, device_id, body.pin, user.email, get_client_ip(request)
    )


@router.post(
    "/{device_id}/firmware-update",
    response_model=DevicePublic,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Update device firmware",
    responses={
        **_ADMIN_ERRORS,
        409: {
            "model": ErrorResponse,
            "description": "Firmware does not fit or device cannot be asked",
        },
        502: {"model": ErrorResponse, "description": "Device unreachable"},
        504: {"model": ErrorResponse, "description": "Device did not answer"},
    },
)
async def update_device_firmware(
    device_id: uuid.UUID,
    body: FirmwareUpdateRequest,
    session: SessionDep,
    user: Admin,
    request: Request,
) -> Any:
    """Send the device a signed request to install a firmware file over the
    air (superuser only). The device must be online; it downloads the image,
    restarts, and its next heartbeat reports the new version (`update.state`
    `done`), or `failed` with the reason."""
    device = await service.get_device(session, device_id)
    return await firmware.start_update(
        session, device, body.firmware_id, user.email, get_client_ip(request)
    )


@router.delete(
    "/{device_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete device",
    responses=_ADMIN_ERRORS,
)
async def delete_device(
    device_id: uuid.UUID, session: SessionDep, user: Admin, request: Request
) -> None:
    """Remove a device; its token stops working, it has to pair again (superuser only)."""
    await service.delete_device(session, device_id, user.email, get_client_ip(request))
