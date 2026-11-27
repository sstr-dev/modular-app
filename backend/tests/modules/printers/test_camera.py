"""Camera proxy: configuration, MJPEG parsing, shared feeds and image endpoints."""

import asyncio

import httpx2 as httpx
import pytest
from cryptography.fernet import Fernet

from app.core import encryption
from app.core.config import EncryptionSettings
from app.integrations import base as integration_base
from app.modules.app_settings import sections
from app.modules.printers.camera import feed as camera_feed
from app.modules.printers.camera import router as camera_router
from app.modules.printers.camera.feed import CameraError, Feed, Source, split_jpegs
from app.modules.printers.models import Printer
from tests.modules.printers.test_inventory import grant

pytestmark = pytest.mark.anyio
URL = "/api/v1/printer-cameras"
JPEG_A = b"\xff\xd8AAAA\xff\xd9"
JPEG_B = b"\xff\xd8BBBBBB\xff\xd9"


@pytest.fixture
def encryption_key(monkeypatch):
    settings = EncryptionSettings(
        _env_file=None, DB_ENC_KEY=Fernet.generate_key().decode("ascii")
    )
    monkeypatch.setattr(encryption, "get_encryption_settings", lambda: settings)
    monkeypatch.setattr(sections, "get_encryption_settings", lambda: settings)


@pytest.fixture
def camera(monkeypatch):
    """Fake camera: /snap returns a JPEG, /stream an MJPEG stream."""
    seen: list[httpx.Request] = []
    state = {"fail": False, "frames": [JPEG_A, JPEG_B]}

    async def mjpeg():
        for frame in state["frames"]:
            # Boundary text and frames split across chunks.
            yield b"--x\r\nContent-Type: image/jpeg\r\n\r\n" + frame[:3]
            yield frame[3:] + b"\r\n"
            await asyncio.sleep(0)
        await asyncio.sleep(3600)  # stays open

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if state["fail"]:
            raise httpx.ConnectError("refused", request=request)
        if request.url.path == "/snap":
            return httpx.Response(200, content=JPEG_A)
        if request.url.path == "/stream":
            return httpx.Response(200, content=mjpeg())
        return httpx.Response(404)

    def client(self):
        auth = (
            httpx.BasicAuth(self.username, self.password or "")
            if self.username
            else None
        )
        return httpx.AsyncClient(transport=httpx.MockTransport(handler), auth=auth)

    monkeypatch.setattr(Source, "client", client)
    monkeypatch.setattr(camera_feed, "IDLE_SECONDS", 0.05)
    monkeypatch.setattr(camera_feed, "RETRY_SECONDS", (0.01,))
    monkeypatch.setattr(camera_feed, "FIRST_FRAME_SECONDS", 1.0)
    yield seen, state
    camera_feed.hub.close()


def test_split_jpegs():
    buffer = bytearray(b"--b\r\n\r\n" + JPEG_A + b"\r\n--b\r\n" + JPEG_B[:4])
    assert split_jpegs(buffer) == [JPEG_A]
    buffer += JPEG_B[4:] + b"\r\n--b"
    assert split_jpegs(buffer) == [JPEG_B]
    assert split_jpegs(bytearray(b"no jpeg here")) == []


async def test_feed_is_shared(camera):
    seen, _state = camera
    feed = Feed(Source(stream_url="http://cam/stream", snapshot_url=None))
    first, second = feed.frames(), feed.frames()
    assert await anext(first) == JPEG_A
    assert await anext(second) in (JPEG_A, JPEG_B)
    # Two viewers, one connection to the camera.
    assert len(seen) == 1
    await first.aclose()
    await second.aclose()
    assert feed.viewers == 0
    # A changed configuration ends the reader.
    feed.stop()
    await asyncio.sleep(0.01)
    assert feed.task is not None and feed.task.done()


async def test_snapshot_while_the_camera_changes(camera, monkeypatch):
    _seen, state = camera
    state["frames"] = []  # the stream sends nothing
    monkeypatch.setattr(camera_feed, "FIRST_FRAME_SECONDS", 5.0)
    feed = Feed(Source(stream_url="http://cam/stream", snapshot_url=None))
    waiting = asyncio.create_task(feed.snapshot())
    await asyncio.sleep(0.05)
    feed.stop()  # settings saved meanwhile
    with pytest.raises(CameraError, match="settings changed"):
        await waiting


async def test_polling_stops_when_idle(camera, monkeypatch):
    seen, _state = camera
    monkeypatch.setattr(camera_feed, "SNAPSHOT_INTERVAL", 0.01)
    feed = Feed(Source(stream_url=None, snapshot_url="http://cam/snap"))
    frames = feed.frames()
    assert await anext(frames) == JPEG_A
    await frames.aclose()
    await asyncio.sleep(0.3)
    assert feed.task is not None and feed.task.done()
    polled = len(seen)
    await asyncio.sleep(0.05)
    assert len(seen) == polled


async def test_configuration(client, superuser_token_headers, db, encryption_key):
    del encryption_key
    printer = Printer(name="MK4", provider="prusalink")
    db.add(printer)
    await db.commit()
    url = f"{URL}/{printer.id}"
    headers = superuser_token_headers
    assert (await client.get(url, headers=headers)).json() == []

    bad = [
        {},
        {"stream_url": "ftp://cam/stream"},
        {"stream_url": "http://user:secret@cam/stream"},
    ]
    for body in bad:
        assert (await client.post(url, headers=headers, json=body)).status_code == 422

    created = await client.post(
        url,
        headers=headers,
        json={
            "name": " Nozzle ",
            "stream_url": "http://cam/stream/",
            "username": "viewer",
            "password": "secret",
            "rotation": 180,
        },
    )
    assert created.status_code == 201, created.text
    nozzle = created.json()
    assert nozzle == {
        "id": nozzle["id"],
        "name": "Nozzle",
        "rotation": 180,
        "flip_horizontal": False,
        "flip_vertical": False,
        "stream_url": "http://cam/stream",
        "snapshot_url": None,
        "username": "viewer",
        "auth": "basic",
        "snapshot_on_finish": True,
        "timelapse": False,
        "timelapse_mode": "interval",
        "timelapse_interval_s": 30,
        "has_password": True,
    }
    chamber = (
        await client.post(
            url,
            headers=headers,
            json={"name": "Chamber", "snapshot_url": "http://cam/snap"},
        )
    ).json()
    await db.refresh(printer)
    token = printer.cameras[0]["password"]
    assert token and "secret" not in token
    assert [cam["name"] for cam in printer.cameras] == ["Nozzle", "Chamber"]

    # Without a password the stored one is kept.
    kept = await client.put(
        f"{url}/{nozzle['id']}",
        headers=headers,
        json={
            "name": "Nozzle",
            "snapshot_url": "http://cam/snap",
            "username": "viewer",
        },
    )
    assert kept.json()["has_password"] is True
    await db.refresh(printer)
    assert printer.cameras[0]["password"] == token
    assert (
        await client.put(
            f"{url}/nope", headers=headers, json={"snapshot_url": "http://x"}
        )
    ).status_code == 404

    # Viewers get names and orientation in the dashboard, never the URLs.
    overview = await client.get(
        "/api/v1/printer-dashboard/",
        headers=headers,
        params={"printer_id": str(printer.id)},
    )
    assert overview.json()["data"][0]["cameras"] == [
        {
            "id": nozzle["id"],
            "name": "Nozzle",
            "rotation": 0,
            "flip_horizontal": False,
            "flip_vertical": False,
        },
        {
            "id": chamber["id"],
            "name": "Chamber",
            "rotation": 0,
            "flip_horizontal": False,
            "flip_vertical": False,
        },
    ]

    removed = await client.put(
        f"{url}/{nozzle['id']}",
        headers=headers,
        json={"snapshot_url": "http://cam/snap", "username": "viewer", "password": ""},
    )
    assert removed.json()["has_password"] is False
    assert (
        await client.delete(f"{url}/{nozzle['id']}", headers=headers)
    ).status_code == 204
    assert [cam["id"] for cam in (await client.get(url, headers=headers)).json()] == [
        chamber["id"]
    ]


async def test_camera_limit(client, superuser_token_headers, db):
    printer = Printer(
        name="INDX",
        provider="prusalink",
        cameras=[{"id": str(i), "snapshot_url": "http://cam/snap"} for i in range(8)],
    )
    db.add(printer)
    await db.commit()
    response = await client.post(
        f"{URL}/{printer.id}",
        headers=superuser_token_headers,
        json={"snapshot_url": "http://cam/snap"},
    )
    assert response.status_code == 409


async def test_password_needs_encryption_key(client, superuser_token_headers, db):
    printer = Printer(name="MK4", provider="prusalink")
    db.add(printer)
    await db.commit()
    settings = EncryptionSettings(_env_file=None, DB_ENC_KEY=None)
    sections.get_encryption_settings, original = (
        lambda: settings,
        sections.get_encryption_settings,
    )
    try:
        response = await client.post(
            f"{URL}/{printer.id}",
            headers=superuser_token_headers,
            json={"snapshot_url": "http://cam/snap", "username": "u", "password": "p"},
        )
    finally:
        sections.get_encryption_settings = original
    assert response.status_code == 422
    assert "DB_ENC_KEY" in response.json()["detail"]


async def test_snapshot_and_permissions(
    client, superuser_token_headers, normal_user_token_headers, db, camera
):
    seen, state = camera
    printer = Printer(
        name="MK4",
        provider="prusalink",
        cameras=[{"id": "c1", "snapshot_url": "http://cam/snap", "username": "viewer"}],
    )
    other = Printer(name="Core One", provider="prusalink")
    db.add_all([printer, other])
    await db.commit()

    response = await client.get(
        f"{URL}/{printer.id}/c1/snapshot", headers=superuser_token_headers
    )
    assert response.status_code == 200
    assert response.content == JPEG_A
    assert response.headers["content-type"] == "image/jpeg"
    assert response.headers["cache-control"] == "no-store"
    assert seen[0].headers["authorization"].startswith("Basic ")
    # Recent snapshots come from the feed.
    await client.get(f"{URL}/{printer.id}/c1/snapshot", headers=superuser_token_headers)
    assert len(seen) == 1

    normal = normal_user_token_headers
    assert (
        await client.get(f"{URL}/{printer.id}/c1/snapshot", headers=normal)
    ).status_code == 403
    await grant(db, "printers:read", "printers:details")
    assert (
        await client.get(f"{URL}/{printer.id}/c1/snapshot", headers=normal)
    ).status_code == 200
    # Configuration stays with superusers.
    assert (await client.get(f"{URL}/{printer.id}", headers=normal)).status_code == 403
    missing = await client.get(f"{URL}/{other.id}/c1/snapshot", headers=normal)
    assert missing.status_code == 404

    camera_feed.hub.close()
    state["fail"] = True
    failed = await client.get(f"{URL}/{printer.id}/c1/snapshot", headers=normal)
    assert failed.status_code == 502
    assert "unreachable" in failed.json()["detail"]
    stream = await client.get(f"{URL}/{printer.id}/c1/stream", headers=normal)
    assert stream.status_code == 502


async def test_test_endpoint_uses_the_sent_configuration(
    client, superuser_token_headers, db, camera
):
    seen, _state = camera
    printer = Printer(name="MK4", provider="prusalink")
    db.add(printer)
    await db.commit()
    response = await client.post(
        f"{URL}/{printer.id}/test",
        headers=superuser_token_headers,
        json={"stream_url": "http://cam/stream", "username": "u", "password": "p"},
    )
    assert response.status_code == 200, response.text
    assert response.content == JPEG_A
    assert seen[-1].url.path == "/stream"
    assert printer.cameras == []


async def test_moonraker_webcams(client, superuser_token_headers, db, monkeypatch):
    printer = Printer(
        name="K1C",
        provider="moonraker",
        provider_parms={"url": "http://k1c.local:7125", "api_key": "key"},
    )
    db.add(printer)
    await db.commit()
    calls = []

    async def fake(_label, _method, url, **kwargs):
        calls.append((url, kwargs["headers"]))
        return {
            "result": {
                "webcams": [
                    {
                        "name": "nozzle",
                        "stream_url": "/webcam/?action=stream",
                        "snapshot_url": "http://k1c.local:8080/?action=snapshot",
                        "rotation": 180,
                        "flip_horizontal": True,
                    },
                    {"name": "off", "enabled": False, "stream_url": "/x"},
                ]
            }
        }

    monkeypatch.setattr(integration_base, "request_json", fake)
    response = await client.get(
        f"{URL}/{printer.id}/moonraker", headers=superuser_token_headers
    )
    assert response.json() == [
        {
            "name": "nozzle",
            "stream_url": "http://k1c.local/webcam/?action=stream",
            "snapshot_url": "http://k1c.local:8080/?action=snapshot",
            "rotation": 180,
            "flip_horizontal": True,
            "flip_vertical": False,
        }
    ]
    assert calls == [
        ("http://k1c.local:7125/server/webcams/list", {"X-Api-Key": "key"})
    ]


def test_parts():
    part = camera_router._part(JPEG_A)
    assert part == (
        b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: 8\r\n\r\n"
        + JPEG_A
        + b"\r\n"
    )
