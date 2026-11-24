"""Load an image from a public web address for the browser.

Most image hosts do not allow the browser to read their images directly
(CORS), so the backend fetches them and hands the bytes back; the browser then
downsizes and re-encodes them like any upload. Only public addresses are
fetched (no private, loopback, link-local or reserved networks, checked for
every redirect), so the endpoint cannot be used to read internal services.
Limitation: the name is resolved twice (check and connect); a host that
changes its DNS answer in between could still reach an internal address.
"""

import asyncio
import ipaddress
import socket
from typing import Any

import httpx2

from app.core.exceptions import DomainError
from app.modules.assets.config import get_settings

TYPES = {
    "image/jpeg", "image/png", "image/webp", "image/gif", "image/avif", "image/bmp",
}  # fmt: skip
MAX_REDIRECTS = 3
TIMEOUT = 10
# Tests replace the transport (no network in tests).
transport: Any = None


async def resolve(host: str, port: int) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(
        host, port, type=socket.SOCK_STREAM
    )
    return [str(info[4][0]) for info in infos]


async def _check(url: httpx2.URL) -> None:
    if url.scheme not in ("http", "https") or not url.host:
        raise DomainError(status_code=422, detail="Use an http(s) address")
    try:
        addresses = [str(ipaddress.ip_address(url.host.strip("[]")))]
    except ValueError:  # a name, not an IP literal
        try:
            addresses = await resolve(
                url.host, url.port or (443 if url.scheme == "https" else 80)
            )
        except OSError:
            raise DomainError(
                status_code=422, detail="The host name cannot be resolved"
            ) from None
    if not addresses or not all(
        ipaddress.ip_address(address.split("%")[0]).is_global for address in addresses
    ):
        raise DomainError(status_code=422, detail="Only public addresses can be loaded")


async def fetch(url: str) -> tuple[bytes, str]:
    """Image bytes and content type from a public URL (size-limited)."""
    limit = get_settings().ASSET_IMAGE_FETCH_MAX_BYTES
    try:
        current = httpx2.URL(url.strip())
    except httpx2.InvalidURL, TypeError:
        raise DomainError(status_code=422, detail="Not a valid address") from None
    try:
        async with httpx2.AsyncClient(
            timeout=TIMEOUT,
            follow_redirects=False,
            trust_env=False,
            transport=transport,
            headers={"Accept": "image/*"},
        ) as client:
            for _ in range(MAX_REDIRECTS + 1):
                await _check(current)
                async with client.stream("GET", current) as response:
                    if response.is_redirect:
                        location = response.headers.get("location")
                        if not location:
                            break
                        current = current.join(location)
                        continue
                    if response.status_code != 200:
                        raise DomainError(
                            status_code=502,
                            detail=f"The server answered {response.status_code}",
                        )
                    kind = (
                        response.headers.get("content-type", "")
                        .split(";")[0]
                        .strip()
                        .lower()
                    )
                    if kind not in TYPES:
                        raise DomainError(
                            status_code=422,
                            detail="The address is not an image "
                            "(JPEG, PNG, WebP, GIF, AVIF or BMP)",
                        )
                    declared = response.headers.get("content-length", "")
                    if declared.isdigit() and int(declared) > limit:
                        raise DomainError(
                            status_code=413, detail="The image is too large"
                        )
                    content = bytearray()
                    async for chunk in response.aiter_bytes():
                        content += chunk
                        if len(content) > limit:
                            raise DomainError(
                                status_code=413, detail="The image is too large"
                            )
                    return bytes(content), kind
    except httpx2.HTTPError as error:
        raise DomainError(
            status_code=502,
            detail=f"The image could not be loaded ({type(error).__name__})",
        ) from None
    raise DomainError(status_code=502, detail="Too many redirects")
