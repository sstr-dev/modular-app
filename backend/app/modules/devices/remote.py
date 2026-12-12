"""Signed requests from the server to a device's local API (docs/guide/devices.md).

The device reports its LAN address in the inventory (`ip`, `api_port`) and
gets a command key in a heartbeat reply. Each request carries

    X-Station-Time       Unix seconds (the device's clock comes from heartbeats)
    X-Station-Nonce      random hex, accepted once
    X-Station-Signature  hex HMAC-SHA256(key, "METHOD\\nPATH\\nTIME\\nNONCE\\n" + body)

and the device signs its answer with HMAC-SHA256(key, "STATUS\\nNONCE\\n" +
body), so neither a request nor an answer can be forged or replayed by
others in the LAN.
"""

import hashlib
import hmac
import ipaddress
import json
import logging
import secrets
import time
from typing import Any

import httpx2

from app.core.encryption import decrypt_db_secret
from app.core.exceptions import DomainError

logger = logging.getLogger(__name__)

KEY_BYTES = 32
NONCE_BYTES = 16
TIME_HEADER = "X-Station-Time"
NONCE_HEADER = "X-Station-Nonce"
SIGNATURE_HEADER = "X-Station-Signature"

# Replaced by tests with an httpx2.MockTransport (fake device).
transport: httpx2.AsyncBaseTransport | None = None


def sign(key: bytes, *parts: str | int, body: bytes) -> str:
    text = "".join(f"{part}\n" for part in parts).encode() + body
    return hmac.new(key, text, hashlib.sha256).hexdigest()


def address(inventory: dict[str, Any]) -> tuple[str, int] | None:
    """LAN address the device reported; None if missing or not usable."""
    try:
        ip = ipaddress.ip_address(str(inventory.get("ip") or ""))
        port = int(inventory.get("api_port") or 0)
    except TypeError, ValueError:
        return None
    if (
        ip.is_unspecified
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or not 0 < port < 65536
    ):
        return None
    return str(ip), port


def _error(answer: httpx2.Response) -> str | None:
    try:
        data = answer.json()
    except ValueError:
        return None
    error = data.get("error") if isinstance(data, dict) else None
    return str(error)[:200] if error else None


async def call(
    device: Any, path: str, payload: dict[str, Any], timeout: float
) -> dict[str, Any]:
    """POST `payload` to the device's local API and return its JSON answer.

    409 when the device cannot be asked or reports an error, 502 when it is
    unreachable or the answer is not authentic, 504 on timeout.
    """
    target = address(device.inventory or {})
    if target is None:
        raise DomainError(
            status_code=409, detail="The station did not report its LAN address yet"
        )
    if device.command_key is None:
        raise DomainError(
            status_code=409,
            detail="The station has no command key yet; wait for its next heartbeat",
        )
    key = bytes.fromhex(decrypt_db_secret(device.command_key))
    body = json.dumps(payload, separators=(",", ":")).encode()
    stamp = int(time.time())
    nonce = secrets.token_hex(NONCE_BYTES)
    host, port = target
    shown = f"[{host}]" if ":" in host else host  # IPv6
    url = f"http://{shown}:{port}{path}"
    headers = {
        "Content-Type": "application/json",
        TIME_HEADER: str(stamp),
        NONCE_HEADER: nonce,
        SIGNATURE_HEADER: sign(key, "POST", path, stamp, nonce, body=body),
    }
    try:
        async with httpx2.AsyncClient(
            timeout=timeout,
            trust_env=False,
            follow_redirects=False,
            transport=transport,
        ) as client:
            answer = await client.post(url, content=body, headers=headers)
    except httpx2.TimeoutException:
        raise DomainError(
            status_code=504, detail="The station did not answer in time"
        ) from None
    except httpx2.HTTPError as exc:
        logger.warning("Station %s unreachable: %s", device.id, type(exc).__name__)
        raise DomainError(
            status_code=502, detail=f"The station is not reachable at {shown}:{port}"
        ) from None
    expected = sign(key, answer.status_code, nonce, body=answer.content)
    if not hmac.compare_digest(answer.headers.get(SIGNATURE_HEADER, ""), expected):
        if answer.status_code == 404:
            raise DomainError(
                status_code=409,
                detail="Update the station firmware to read and write tags",
            )
        raise DomainError(
            status_code=502, detail="The station's answer is not signed correctly"
        )
    if answer.status_code == 401:
        raise DomainError(
            status_code=502,
            detail=f"The station rejected the request: {_error(answer) or 'signature'}",
        )
    if answer.status_code >= 400:
        raise DomainError(
            status_code=409,
            detail=_error(answer) or f"The station answered HTTP {answer.status_code}",
        )
    try:
        data = answer.json()
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise DomainError(status_code=502, detail="The station returned invalid data")
    return data
