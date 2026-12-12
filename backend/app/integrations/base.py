"""Shared building blocks of the integrations: HTTP requests with consistent
error mapping, the integration error and the registry of integrations."""

import json
import ssl
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from importlib import import_module
from typing import Any

import httpx2 as httpx
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.exceptions import DomainError
from app.modules.app_settings.sections import Section


class IntegrationError(DomainError):
    """The external system could not be reached or answered unexpectedly (502).

    `may_have_arrived` is False when the request certainly did not change
    anything (no connection, rejected credentials), so a retry is safe.
    """

    def __init__(self, detail: str, may_have_arrived: bool = True):
        super().__init__(status_code=502, detail=detail)
        self.may_have_arrived = may_have_arrived


Verify = bool | ssl.SSLContext

# Longest reason taken over from an error answer.
MAX_REASON = 300


def error_reason(body: bytes) -> str | None:
    """The reason in a JSON error answer: OpenSearch (`error.reason`), Wazuh
    API and Django REST (`detail`), others (`message`, `error`)."""
    try:
        data = json.loads(body)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    error = data.get("error")
    candidates = [
        error.get("reason") if isinstance(error, dict) else error,
        data.get("detail"),
        data.get("message"),
        data.get("title"),
    ]
    for value in candidates:
        if isinstance(value, str) and value.strip():
            text = " ".join(value.split())
            return text if len(text) <= MAX_REASON else text[: MAX_REASON - 1] + "…"
    return None


def denied(label: str, status: int, body: bytes) -> IntegrationError:
    """401: credentials rejected; 403: logged in but without the right,
    each with the reason the system gave."""
    reason = error_reason(body)
    text = (
        f"{label} rejected the credentials"
        if status == 401
        else f"{label} denied access (missing permission)"
    )
    return IntegrationError(
        f"{text}: {reason}" if reason else text, may_have_arrived=False
    )


def tls_verify(enabled: bool, ca_file: str | None, label: str) -> Verify:
    """Certificate check: off, the system CAs, or a CA file (PEM), e.g. for
    a self-signed certificate."""
    if not enabled:
        return False
    if not ca_file:
        return True
    try:
        return ssl.create_default_context(cafile=ca_file)
    except (OSError, ssl.SSLError) as exc:
        raise IntegrationError(
            f"{label}: CA file {ca_file} cannot be read ({type(exc).__name__})",
            may_have_arrived=False,
        ) from exc


async def request_json(
    label: str,
    method: str,
    url: str,
    *,
    timeout: float,
    headers: dict[str, str] | None = None,
    verify: Verify = True,
    **kwargs: Any,
) -> Any:
    """JSON from an external HTTP API (no redirects, no proxy environment).

    404 becomes `DomainError(404)`, other failures `IntegrationError` with a
    message naming the system (`label`); an empty answer returns None.
    """
    try:
        async with httpx.AsyncClient(
            timeout=timeout, follow_redirects=False, trust_env=False, verify=verify
        ) as client:
            response = await client.request(method, url, headers=headers, **kwargs)
    except httpx.HTTPError as exc:
        if "CERTIFICATE_VERIFY_FAILED" in str(exc):
            raise IntegrationError(
                f"{label}: the certificate check failed (set a CA file or turn "
                "the check off for a self-signed certificate)",
                may_have_arrived=False,
            ) from exc
        # Without a connection nothing was sent; timeouts may have arrived.
        sent = not isinstance(exc, httpx.ConnectError | httpx.ConnectTimeout)
        raise IntegrationError(
            f"{label} is unreachable ({type(exc).__name__})", may_have_arrived=sent
        ) from exc
    if response.status_code == 404:
        raise DomainError(status_code=404, detail=f"Not found in {label}")
    if response.status_code in (401, 403):
        raise denied(label, response.status_code, response.content)
    if response.status_code >= 400:
        reason = error_reason(response.content)
        raise IntegrationError(
            f"{label} returned HTTP {response.status_code}"
            + (f": {reason}" if reason else ""),
            may_have_arrived=response.status_code >= 500,
        )
    if response.status_code == 204 or not response.content:
        return None
    try:
        return response.json()
    except ValueError as exc:
        raise IntegrationError(f"{label} returned invalid JSON") from exc


@dataclass(frozen=True)
class Binary:
    content: bytes
    content_type: str


async def request_bytes(
    label: str,
    url: str,
    *,
    timeout: float,
    max_bytes: int,
    headers: dict[str, str] | None = None,
    redirect_hosts: frozenset[str] = frozenset(),
    **kwargs: Any,
) -> Binary:
    """A file (thumbnail, document) from an external HTTP API, at most
    `max_bytes`; errors as in `request_json`, too large → 502.

    Redirects are followed only to HTTPS URLs on `redirect_hosts` (at most
    three), e.g. a download host; Authorization goes only to the first host.
    """
    try:
        async with httpx.AsyncClient(
            timeout=timeout, follow_redirects=False, trust_env=False
        ) as client:
            first_host = httpx.URL(url).host
            for _hop in range(4):
                async with client.stream(
                    "GET", url, headers=headers, **kwargs
                ) as response:
                    if response.is_redirect and redirect_hosts:
                        target = response.url.join(response.headers["location"])
                        if (
                            target.scheme != "https"
                            or target.host not in redirect_hosts
                        ):
                            raise IntegrationError(
                                f"{label} redirected to an unexpected address",
                                may_have_arrived=False,
                            )
                        url, kwargs = str(target), {}
                        if headers and target.host != first_host:
                            headers = {
                                key: value
                                for key, value in headers.items()
                                if key.lower() != "authorization"
                            }
                        continue
                    return await _read(label, response, max_bytes)
            raise IntegrationError(
                f"{label}: too many redirects", may_have_arrived=False
            )
    except httpx.HTTPError as exc:
        raise IntegrationError(
            f"{label} is unreachable ({type(exc).__name__})", may_have_arrived=False
        ) from exc


async def _read(label: str, response: httpx.Response, max_bytes: int) -> Binary:
    if response.status_code == 404:
        raise DomainError(status_code=404, detail=f"Not found in {label}")
    if response.status_code in (401, 403):
        raise denied(label, response.status_code, await response.aread())
    if response.status_code >= 300:
        raise IntegrationError(
            f"{label} returned HTTP {response.status_code}",
            may_have_arrived=False,
        )
    chunks: list[bytes] = []
    size = 0
    async for chunk in response.aiter_bytes():
        size += len(chunk)
        if size > max_bytes:
            raise IntegrationError(
                f"The file from {label} is too large", may_have_arrived=False
            )
        chunks.append(chunk)
    content_type = response.headers.get("content-type", "application/octet-stream")
    return Binary(b"".join(chunks), content_type.split(";")[0].strip())


@dataclass(frozen=True)
class Integration:
    """Registry entry: what an integration is and what it can do."""

    key: str
    label: str
    #: Settings section (stored values, environment, connection test).
    section: Section[Any]
    #: Contracts (`contracts.py`) the client implements.
    capabilities: tuple[type, ...]
    #: The configured client, or None when the integration is not set up.
    client: Callable[[AsyncSession | None], Awaitable[Any]]
    description: str = ""


_registry: dict[str, Integration] = {}


def register(integration: Integration) -> Integration:
    _registry[integration.key] = integration
    return integration


PACKAGES = (
    "app.integrations.forgejo",
    "app.integrations.github",
    "app.integrations.homeassistant",
    "app.integrations.netbox",
    "app.integrations.paperless",
    "app.integrations.wazuh",
)


def integrations() -> list[Integration]:
    """Registered integrations (importing their packages registers them)."""
    for name in PACKAGES:
        import_module(name)
    return sorted(_registry.values(), key=lambda item: item.label)


def get_integration(key: str) -> Integration:
    integrations()
    try:
        return _registry[key]
    except KeyError:
        raise DomainError(status_code=404, detail="Unknown integration") from None


def with_capability(capability: type) -> list[Integration]:
    return [item for item in integrations() if capability in item.capabilities]
