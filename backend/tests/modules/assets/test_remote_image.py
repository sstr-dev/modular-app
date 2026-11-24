import httpx2
import pytest

from app.modules.assets import remote_image
from app.modules.assets.config import AssetSettings
from tests.modules.assets.test_assets import ALL, BASE, grant

pytestmark = pytest.mark.anyio
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 100
HOSTS = {"img.example.com": "93.184.216.34", "intranet.example.com": "10.0.0.5"}


def handler(request: httpx2.Request) -> httpx2.Response:
    match request.url.path:
        case "/photo.png":
            return httpx2.Response(
                200, content=PNG, headers={"content-type": "image/png"}
            )
        case "/page":
            return httpx2.Response(
                200, text="<html>", headers={"content-type": "text/html"}
            )
        case "/hop":
            return httpx2.Response(
                302, headers={"location": "http://intranet.example.com/x.png"}
            )
        case "/moved":
            return httpx2.Response(301, headers={"location": "/photo.png"})
        case _:
            return httpx2.Response(404)


@pytest.fixture(autouse=True)
def network(monkeypatch):
    async def resolve(host, _port):
        if host not in HOSTS:
            raise OSError("unknown host")
        return [HOSTS[host]]

    monkeypatch.setattr(remote_image, "resolve", resolve)
    monkeypatch.setattr(remote_image, "transport", httpx2.MockTransport(handler))


async def fetch(client, headers, url):
    return await client.post(
        f"{BASE}/attachments/fetch-image", headers=headers, json={"url": url}
    )


async def test_fetch_image(client, db, normal_user_token_headers, monkeypatch):
    headers = normal_user_token_headers
    await grant(db, *ALL)
    response = await fetch(client, headers, "https://img.example.com/photo.png")
    assert response.status_code == 200, response.text
    assert (response.content, response.headers["content-type"]) == (PNG, "image/png")
    response = await fetch(client, headers, "https://img.example.com/moved")
    assert response.content == PNG  # redirect followed

    for url, status, detail in (
        ("http://intranet.example.com/x.png", 422, "Only public addresses"),
        ("https://img.example.com/hop", 422, "Only public addresses"),
        ("http://127.0.0.1/x.png", 422, "Only public addresses"),
        ("ftp://img.example.com/photo.png", 422, "http(s)"),
        ("https://img.example.com/page", 422, "not an image"),
        ("https://img.example.com/missing", 502, "answered 404"),
        ("https://unknown.invalid/x.png", 422, "cannot be resolved"),
    ):
        response = await fetch(client, headers, url)
        assert response.status_code == status, (url, response.text)
        assert detail in response.json()["detail"], url

    monkeypatch.setattr(
        remote_image,
        "get_settings",
        lambda: AssetSettings(ASSET_IMAGE_FETCH_MAX_BYTES=64 * 1024),
    )
    big = b"0" * (70 * 1024)
    monkeypatch.setattr(
        remote_image,
        "transport",
        httpx2.MockTransport(
            lambda _r: httpx2.Response(
                200, content=big, headers={"content-type": "image/jpeg"}
            )
        ),
    )
    response = await fetch(client, headers, "https://img.example.com/big.jpg")
    assert response.status_code == 413


async def test_fetch_needs_write(client, db, normal_user_token_headers):
    await grant(db, "assets:read")
    response = await fetch(
        client, normal_user_token_headers, "https://img.example.com/photo.png"
    )
    assert response.status_code == 403
