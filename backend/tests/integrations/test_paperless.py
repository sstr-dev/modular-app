import httpx2 as httpx
import pytest

from app.core.exceptions import DomainError
from app.integrations.base import IntegrationError
from app.integrations.paperless import client
from app.integrations.paperless.config import get_settings
from tests.integrations.fakes import configure, mock_http

pytestmark = pytest.mark.anyio

DOCS = {
    7: {"id": 7, "title": "Invoice NAS", "created": "2025-03-04",
        "original_file_name": "invoice.pdf"},
    8: {"id": 8, "title": "Old style", "created": "2024-01-02T10:00:00+01:00"},
}  # fmt: skip


def paperless_api(seen):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, dict(request.url.params),
                     request.headers.get("authorization")))  # fmt: skip
        path = request.url.path
        if path == "/api/documents/":
            return httpx.Response(
                200, json={"count": 2, "results": list(DOCS.values())}
            )
        if path.startswith("/api/documents/") and path.endswith("/thumb/"):
            return httpx.Response(
                200, content=b"RIFFwebp", headers={"content-type": "image/webp"}
            )
        if path.endswith("/download/"):
            return httpx.Response(200, content=b"%PDF" + b"x" * 100,
                                  headers={"content-type": "application/pdf"})  # fmt: skip
        number = path.removeprefix("/api/documents/").strip("/")
        if number.isdigit() and int(number) in DOCS:
            return httpx.Response(200, json=DOCS[int(number)])
        return httpx.Response(404)

    return handler


async def test_paperless_client(monkeypatch):
    assert await client() is None
    configure(monkeypatch, get_settings(), "PAPERLESS", "http://paperless:8000",
              public="https://docs.example.com")  # fmt: skip
    seen = []
    mock_http(monkeypatch, paperless_api(seen))
    paperless = await client()
    assert paperless is not None

    found = await paperless.search("invoice", 5)
    assert seen[-1] == ("/api/documents/", {"page_size": "5", "query": "invoice"},
                        "Token secret")  # fmt: skip
    assert [(item.id, str(item.created)) for item in found] == [
        (7, "2025-03-04"), (8, "2024-01-02"),
    ]  # fmt: skip
    assert found[0].url == "https://docs.example.com/documents/7/details"
    await paperless.search(None, 3)
    assert seen[-1][1] == {"page_size": "3", "ordering": "-created"}

    assert (await paperless.document(7)).filename == "invoice.pdf"
    with pytest.raises(DomainError) as missing:
        await paperless.document(99)
    assert missing.value.status_code == 404

    thumb = await paperless.thumbnail(7)
    assert thumb.content_type == "image/webp"
    assert (await paperless.download(7, 1000)).content.startswith(b"%PDF")
    with pytest.raises(IntegrationError, match="too large"):
        await paperless.download(7, 50)


async def test_paperless_errors(monkeypatch):
    configure(monkeypatch, get_settings(), "PAPERLESS", "http://paperless:8000")
    mock_http(monkeypatch, lambda request: httpx.Response(401))
    paperless = await client()
    with pytest.raises(IntegrationError, match="rejected the credentials") as denied:
        await paperless.search(None, 1)
    assert denied.value.status_code == 502

    def offline(_request):
        raise httpx.ConnectError("down")

    mock_http(monkeypatch, offline)
    with pytest.raises(IntegrationError, match="unreachable"):
        await paperless.thumbnail(1)
