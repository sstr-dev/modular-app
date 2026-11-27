"""Fake HTTP for integration tests: all `request_json`/`request_bytes`
calls go to a handler instead of the network."""

import httpx2 as httpx
from pydantic import SecretStr

from app.integrations import base

REAL_CLIENT = httpx.AsyncClient


def mock_http(monkeypatch, handler):
    """Replace the network (again, when called twice in one test)."""
    original = REAL_CLIENT
    monkeypatch.setattr(
        base.httpx,
        "AsyncClient",
        lambda **kwargs: original(transport=httpx.MockTransport(handler), **kwargs),
    )


def configure(monkeypatch, settings, prefix, url, token="secret", public=None):
    monkeypatch.setattr(settings, f"{prefix}_URL", url)
    monkeypatch.setattr(
        settings, f"{prefix}_TOKEN", SecretStr(token) if token else None
    )
    monkeypatch.setattr(settings, f"{prefix}_PUBLIC_URL", public)
