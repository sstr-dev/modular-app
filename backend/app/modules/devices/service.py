"""Pairing, device tokens and heartbeats."""

import asyncio
import hashlib
import hmac
import secrets
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import delete, func, update
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.datetime import get_datetime_utc
from app.core.encryption import encrypt_db_secret
from app.core.exceptions import DomainError
from app.modules.audit import service as audit_service
from app.modules.devices import firmware, remote
from app.modules.devices.config import get_settings
from app.modules.devices.models import Device, DeviceJob, DevicePairing
from app.modules.devices.schemas import (
    DeviceJobResult,
    DeviceUpdate,
    Heartbeat,
    PairingRequest,
)

TOKEN_PREFIX = "dev"
PIN_ITERATIONS = 10_000  # the device checks a PIN in ~0.1 s
PIN_SALT_BYTES = 16
PIN_TIMEOUT_S = 10
_CODE_ATTEMPTS = 20  # draws until a code is free among the open pairings


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _same_hash(value: str, expected: str | None) -> bool:
    return expected is not None and hmac.compare_digest(digest(value), expected)


def _new_token(device_id: uuid.UUID) -> tuple[str, str]:
    """A token `dev.<id>.<secret>` and the hash of its secret."""
    secret = secrets.token_urlsafe(32)
    return f"{TOKEN_PREFIX}.{device_id.hex}.{secret}", digest(secret)


def parse_token(token: str) -> tuple[uuid.UUID, str] | None:
    parts = token.split(".")
    if len(parts) != 3 or parts[0] != TOKEN_PREFIX or not parts[2]:
        return None
    try:
        return uuid.UUID(hex=parts[1]), parts[2]
    except ValueError:
        return None


def pin_hash(pin: str, salt: bytes | None = None) -> dict[str, Any]:
    """PBKDF2-HMAC-SHA256 of a PIN, as the device stores and checks it."""
    salt = salt if salt is not None else secrets.token_bytes(PIN_SALT_BYTES)
    hashed = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt, PIN_ITERATIONS)
    return {"salt": salt.hex(), "hash": hashed.hex(), "iterations": PIN_ITERATIONS}


async def _drop_expired_pairings(session: AsyncSession) -> None:
    await session.exec(
        delete(DevicePairing).where(col(DevicePairing.expires_at) <= get_datetime_utc())
    )


# Pairing -----------------------------------------------------------------


async def start_pairing(
    session: AsyncSession, body: PairingRequest, request_ip: str
) -> dict[str, Any]:
    """Open a pairing request; the device shows the code and polls for its token."""
    settings = get_settings()
    await _drop_expired_pairings(session)
    pending = (
        await session.exec(
            select(func.count())
            .select_from(DevicePairing)
            .where(col(DevicePairing.device_id).is_(None))
        )
    ).one()
    if pending >= settings.DEVICE_MAX_PENDING_PAIRINGS:
        await session.commit()
        raise DomainError(
            status_code=429, detail="Too many open pairing requests, try again later"
        )
    for _ in range(_CODE_ATTEMPTS):
        code = f"{secrets.randbelow(1_000_000):06d}"
        taken = (
            await session.exec(
                select(DevicePairing.id).where(
                    col(DevicePairing.code_hash) == digest(code)
                )
            )
        ).first()
        if taken is None:
            break
    else:  # pragma: no cover - needs ~1e6 open pairings
        raise DomainError(status_code=503, detail="No pairing code available")
    secret = secrets.token_urlsafe(24)
    expires_at = get_datetime_utc() + timedelta(minutes=settings.DEVICE_PAIRING_MINUTES)
    pairing = DevicePairing(
        code_hash=digest(code),
        secret_hash=digest(secret),
        kind=body.kind,
        firmware=body.firmware,
        request_ip=request_ip or None,
        expires_at=expires_at,
    )
    session.add(pairing)
    await session.commit()
    return {
        "pairing_id": pairing.id,
        "secret": secret,
        "code": code,
        "expires_at": expires_at,
        "poll_seconds": settings.DEVICE_PAIRING_POLL_SECONDS,
    }


async def _open_pairing(
    session: AsyncSession, pairing_id: uuid.UUID, secret: str
) -> DevicePairing:
    pairing = (
        await session.exec(
            select(DevicePairing).where(
                col(DevicePairing.id) == pairing_id,
                col(DevicePairing.expires_at) > get_datetime_utc(),
            )
        )
    ).first()
    if pairing is None or not _same_hash(secret, pairing.secret_hash):
        raise DomainError(status_code=404, detail="Pairing not found or expired")
    return pairing


async def poll_pairing(
    session: AsyncSession, pairing_id: uuid.UUID, secret: str
) -> dict[str, Any]:
    """Pending until an admin entered the code; then a fresh token for the device.

    Polling again after approval issues a new token and invalidates the previous
    one, so a lost response does not lock the device out.
    """
    pairing = await _open_pairing(session, pairing_id, secret)
    if pairing.device_id is None:
        return {"status": "pending"}
    device = await session.get(Device, pairing.device_id)
    if device is None:  # deleted meanwhile; the FK cascade removes the pairing too
        raise DomainError(status_code=404, detail="Pairing not found or expired")
    token, token_hash = _new_token(device.id)
    device.token_hash = token_hash
    device.next_token_hash = None
    device.rotation_requested_at = None
    session.add(device)
    await session.commit()
    pin = None
    if pairing.pin_salt and pairing.pin_hash:
        pin = {
            "salt": pairing.pin_salt,
            "hash": pairing.pin_hash,
            "iterations": PIN_ITERATIONS,
        }
    return {"status": "approved", "device_id": device.id, "token": token, "pin": pin}


async def claim_pairing(
    session: AsyncSession, code: str, name: str, pin: str, actor: str, client_ip: str
) -> Device:
    """An admin entered the code shown on a device: create the device for it."""
    await _drop_expired_pairings(session)
    pairing = (
        await session.exec(
            select(DevicePairing).where(
                col(DevicePairing.code_hash) == digest(code),
                col(DevicePairing.device_id).is_(None),
            )
        )
    ).first()
    if pairing is None:
        await session.commit()
        raise DomainError(status_code=404, detail="Unknown or expired pairing code")
    device = Device(name=name, kind=pairing.kind, firmware=pairing.firmware)
    session.add(device)
    await session.flush()
    pairing.device_id = device.id
    hashed = pin_hash(pin)
    pairing.pin_salt = hashed["salt"]
    pairing.pin_hash = hashed["hash"]
    session.add(pairing)
    await audit_service.write_audit_log(
        session,
        actor,
        "device.pair",
        client_ip=client_ip,
        message=f"{device.id} {name}",
    )
    await session.refresh(device)
    return device


# Device authentication -----------------------------------------------------


async def authenticate(session: AsyncSession, token: str) -> Device:
    """Device for a token; switches to the rotated token on its first use."""
    parsed = parse_token(token)
    device = await session.get(Device, parsed[0]) if parsed else None
    if device is None or parsed is None:
        raise DomainError(status_code=401, detail="Invalid device token")
    secret = parsed[1]
    if _same_hash(secret, device.next_token_hash):
        device.token_hash = device.next_token_hash
        device.next_token_hash = None
        device.rotation_requested_at = None
        session.add(device)
        await session.commit()
    elif not _same_hash(secret, device.token_hash):
        raise DomainError(status_code=401, detail="Invalid device token")
    if not device.enabled:
        raise DomainError(status_code=403, detail="Device disabled")
    return device


async def heartbeat(
    session: AsyncSession, device: Device, body: Heartbeat, client_ip: str
) -> dict[str, Any]:
    """Record a heartbeat; hand out a new token if a rotation is pending."""
    device.last_seen_at = get_datetime_utc()
    device.last_ip = client_ip or None
    if body.firmware:
        device.firmware = body.firmware
    device.status = body.model_dump(
        exclude={"firmware", "inventory", "has_command_key", "update_error"},
        exclude_none=True,
    )
    firmware.record_heartbeat(device, body.firmware, body.update_error)
    if body.inventory is not None:
        device.inventory = body.inventory
        device.inventory_at = device.last_seen_at
    token = None
    if device.rotation_requested_at is not None:
        # The device still uses the old token: (re)issue the new one. A lost
        # response just leads to another new token on the next heartbeat.
        token, device.next_token_hash = _new_token(device.id)
    command_key = None
    if body.has_command_key is False or (
        body.has_command_key and device.command_key is None
    ):
        # A lost response only leads to another new key on the next heartbeat.
        command_key = secrets.token_hex(remote.KEY_BYTES)
        device.command_key = encrypt_db_secret(command_key)
    session.add(device)
    await session.commit()
    return {
        "device_id": device.id,
        "name": device.name,
        "heartbeat_seconds": get_settings().DEVICE_HEARTBEAT_SECONDS,
        "server_time": device.last_seen_at,
        "server_epoch": int(device.last_seen_at.timestamp()),
        "token": token,
        "command_key": command_key,
    }


# Administration --------------------------------------------------------------


async def get_device(session: AsyncSession, device_id: uuid.UUID) -> Device:
    device = await session.get(Device, device_id)
    if device is None:
        raise DomainError(status_code=404, detail="Device not found")
    return device


async def list_devices(session: AsyncSession, skip: int, limit: int) -> list[Device]:
    rows = await session.exec(
        select(Device)
        .order_by(col(Device.created_at), col(Device.id))
        .offset(skip)
        .limit(limit)
    )
    return list(rows.all())


async def update_device(
    session: AsyncSession,
    device_id: uuid.UUID,
    body: DeviceUpdate,
    actor: str,
    client_ip: str,
) -> Device:
    device = await get_device(session, device_id)
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    for key, value in changes.items():
        setattr(device, key, value)
    session.add(device)
    await audit_service.write_audit_log(
        session,
        actor,
        "device.update",
        client_ip=client_ip,
        message=f"{device_id} {sorted(changes)}",
    )
    await session.refresh(device)
    return device


async def request_rotation(
    session: AsyncSession, device_id: uuid.UUID, actor: str, client_ip: str
) -> Device:
    """Ask for a new token; the old one stays valid until the device uses the new one."""
    device = await get_device(session, device_id)
    if device.token_hash is None:
        raise DomainError(status_code=409, detail="Device has no token yet")
    device.rotation_requested_at = get_datetime_utc()
    device.next_token_hash = None
    session.add(device)
    await audit_service.write_audit_log(
        session, actor, "device.rotate", client_ip=client_ip, message=str(device_id)
    )
    await session.refresh(device)
    return device


async def set_pin(
    session: AsyncSession, device_id: uuid.UUID, pin: str, actor: str, client_ip: str
) -> Device:
    """Send a new local page PIN to the device (signed request, it must be online)."""
    device = await get_device(session, device_id)
    if device.token_hash is None or not device.enabled:
        raise DomainError(
            status_code=409, detail="The device is not paired or disabled"
        )
    await remote.call(device, "/api/v1/pin", pin_hash(pin), PIN_TIMEOUT_S)
    await audit_service.write_audit_log(
        session, actor, "device.pin", client_ip=client_ip, message=str(device_id)
    )
    await session.refresh(device)
    return device


async def delete_device(
    session: AsyncSession, device_id: uuid.UUID, actor: str, client_ip: str
) -> None:
    device = await get_device(session, device_id)
    await session.exec(
        delete(DevicePairing).where(col(DevicePairing.device_id) == device_id)
    )
    await session.delete(device)
    await audit_service.write_audit_log(
        session, actor, "device.delete", client_ip=client_ip, message=str(device_id)
    )


# Jobs ------------------------------------------------------------------------

JOB_POLL_INTERVAL_S = 0.25


async def _expire_jobs(session: AsyncSession) -> None:
    await session.exec(
        update(DeviceJob)
        .where(
            col(DeviceJob.status).in_(("pending", "running")),
            col(DeviceJob.expires_at) <= get_datetime_utc(),
        )
        .values(status="expired", finished_at=get_datetime_utc())
    )


async def run_job(
    session: AsyncSession,
    device_id: uuid.UUID,
    action: str,
    params: dict[str, Any],
    timeout_s: float,
    *,
    no_answer: str = "The device did not answer in time",
) -> dict[str, Any]:
    """Queue a job, wait for the device's result and return it.

    502 when the device reports a failure, 504 when it did not answer in
    time (the job then expires and is not picked up later).
    """
    job = DeviceJob(
        device_id=device_id,
        action=action,
        params=params,
        expires_at=get_datetime_utc() + timedelta(seconds=timeout_s),
    )
    session.add(job)
    await session.commit()
    job_id = job.id
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout_s
    while loop.time() < deadline:
        await asyncio.sleep(JOB_POLL_INTERVAL_S)
        # Reload only the job: expiring the session would also expire the
        # caller's objects (profile, device), which cannot lazy-load here.
        current = await session.get(DeviceJob, job_id, populate_existing=True)
        if current is None:  # device deleted meanwhile
            raise DomainError(status_code=404, detail="Device not found")
        if current.status == "done":
            return dict(current.result or {})
        if current.status == "failed":
            raise DomainError(
                status_code=409, detail=current.error or "The device reported an error"
            )
    await session.exec(
        update(DeviceJob)
        .where(
            col(DeviceJob.id) == job_id,
            col(DeviceJob.status).in_(("pending", "running")),
        )
        .values(status="expired", finished_at=get_datetime_utc())
    )
    await session.commit()
    raise DomainError(status_code=504, detail=no_answer)


async def next_job(
    session: AsyncSession, device: Device, wait_s: int
) -> DeviceJob | None:
    """The oldest pending job of the device, waiting up to `wait_s` seconds."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + wait_s
    while True:
        await _expire_jobs(session)
        job = (
            await session.exec(
                select(DeviceJob)
                .where(
                    col(DeviceJob.device_id) == device.id,
                    col(DeviceJob.status) == "pending",
                )
                .order_by(col(DeviceJob.created_at))
                .limit(1)
                .execution_options(populate_existing=True)
            )
        ).first()
        if job is not None:
            job.status = "running"
            session.add(job)
            await session.commit()
            await session.refresh(job)
            return job
        await session.commit()
        if loop.time() >= deadline:
            return None
        await asyncio.sleep(JOB_POLL_INTERVAL_S)


async def finish_job(
    session: AsyncSession, device: Device, job_id: uuid.UUID, body: DeviceJobResult
) -> None:
    job = await session.get(DeviceJob, job_id)
    if job is None or job.device_id != device.id:
        raise DomainError(status_code=404, detail="Job not found")
    if job.status != "running":
        raise DomainError(status_code=409, detail=f"Job is {job.status}")
    job.status = "done" if body.ok else "failed"
    job.result = body.result
    job.error = body.error
    job.finished_at = get_datetime_utc()
    session.add(job)
    await session.commit()


async def drop_old_jobs(session: AsyncSession, keep_s: int = 3600) -> None:
    """Finished jobs are only needed while the API waits for them."""
    await session.exec(
        delete(DeviceJob).where(
            col(DeviceJob.status).in_(("done", "failed", "expired")),
            col(DeviceJob.finished_at)
            <= get_datetime_utc() - timedelta(seconds=keep_s),
        )
    )
