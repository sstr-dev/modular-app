"""Print-end snapshots, timelapse capture/rendering and the media endpoints."""

import asyncio
import shutil
import subprocess

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core import domain_events, storage
from app.core.datetime import get_datetime_utc
from app.core.event_bus import EventBus
from app.modules.printers.camera import capture as capture_module
from app.modules.printers.camera.capture import MJPEG, PrintCapture, render
from app.modules.printers.config import get_settings
from app.modules.printers.models import Printer, PrintJob, PrintMedia
from tests.modules.printers.test_camera import JPEG_A, JPEG_B, camera  # noqa: F401
from tests.modules.printers.test_inventory import grant

pytestmark = pytest.mark.anyio


@pytest.fixture
def frames(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "TIMELAPSE_DIR", tmp_path / "timelapse")
    return tmp_path / "timelapse"


def capture_service(db_engine) -> PrintCapture:
    sessions = async_sessionmaker(
        db_engine, class_=AsyncSession, expire_on_commit=False
    )
    bus = EventBus()
    domain_events.register_events(bus)
    return PrintCapture(bus, sessions)


async def test_render_without_ffmpeg_keeps_mjpeg(tmp_path, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    path = tmp_path / "cam.mjpeg"
    path.write_bytes(JPEG_A + JPEG_B + JPEG_A)
    assert await render(path) == (path, MJPEG, 3)
    empty = tmp_path / "empty.mjpeg"
    empty.write_bytes(b"")
    assert await render(empty) is None


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
async def test_render_mp4_with_ffmpeg(tmp_path):
    frames = [
        subprocess.run(
            [
                "ffmpeg",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"color=c={color}:s=64x48",
                "-frames:v",
                "1",
                "-f",
                "image2",
                "-c:v",
                "mjpeg",
                "-",
            ],
            check=True,
            capture_output=True,
        ).stdout
        for color in ("red", "blue", "green")
    ]
    path = tmp_path / "cam.mjpeg"
    path.write_bytes(b"".join(frames))
    target, media_type, count = await render(path)
    assert (media_type, count) == ("video/mp4", 3)
    assert target.suffix == ".mp4" and target.stat().st_size > 0


async def test_timelapse_and_snapshot_of_a_print(
    client,
    superuser_token_headers,
    normal_user_token_headers,
    db,
    db_engine,
    camera,  # noqa: F811
    frames,
    monkeypatch,
):
    seen, _state = camera
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    printer = Printer(
        name="MK4",
        provider="prusalink",
        cameras=[
            {
                "id": "nozzle",
                "name": "Nozzle",
                "snapshot_url": "http://cam/snap",
                "timelapse": True,
                "timelapse_interval_s": 5,
            },
            {
                "id": "room",
                "name": "Room",
                "snapshot_url": "http://cam/snap",
                "snapshot_on_finish": False,
            },
        ],
    )
    db.add(printer)
    await db.commit()
    now = get_datetime_utc()
    job = PrintJob(
        printer_id=printer.id,
        filename="part.gcode",
        state="printing",
        started_at=now,
        last_observed_at=now,
    )
    db.add(job)
    await db.commit()
    job_id = job.id

    service = capture_service(db_engine)
    try:
        await service.check()
        assert list(service.captures) == [(job_id, "nozzle")]
        for _ in range(50):
            if (frames / str(job_id) / "nozzle.mjpeg").is_file():
                break
            await asyncio.sleep(0.02)
        assert (frames / str(job_id) / "nozzle.mjpeg").read_bytes() == JPEG_A

        job.state, job.finished_at = "completed", get_datetime_utc()
        db.add(job)
        await db.commit()
        await service.receive(
            "printers.print_completed", type("E", (), {"job_id": job_id})()
        )
        await asyncio.gather(*service.finishing.values())
    finally:
        await service.close()

    media = (await db.exec(select(PrintMedia).where(PrintMedia.job_id == job_id))).all()
    assert sorted((m.camera_name, m.kind, m.media_type, m.frames) for m in media) == [
        ("Nozzle", "snapshot", "image/jpeg", None),
        ("Nozzle", "timelapse", MJPEG, 1),
    ]
    assert not (frames / str(job_id)).exists()
    assert service.captures == {}

    # Endpoints: list, content, delete (with the blob when unused).
    headers = normal_user_token_headers
    await grant(db, "printers:read", "printers:details")
    listed = (
        await client.get(
            "/api/v1/print-media", headers=headers, params={"job_id": str(job_id)}
        )
    ).json()
    assert {item["kind"] for item in listed} == {"snapshot", "timelapse"}
    snapshot = next(item for item in listed if item["kind"] == "snapshot")
    content = await client.get(f"/api/v1/print-media/{snapshot['id']}", headers=headers)
    assert content.content == JPEG_A
    assert content.headers["content-type"] == "image/jpeg"
    assert (
        await client.delete(f"/api/v1/print-media/{snapshot['id']}", headers=headers)
    ).status_code == 403
    sha = next(m.sha256 for m in media if m.kind == "snapshot")
    timelapse_sha = next(m.sha256 for m in media if m.kind == "timelapse")
    # Snapshot and the one-frame timelapse share the bytes: the blob stays.
    assert sha == timelapse_sha
    deleted = await client.delete(
        f"/api/v1/print-media/{snapshot['id']}", headers=superuser_token_headers
    )
    assert deleted.status_code == 204
    key = storage.blob_key("print-media", sha)
    assert await storage.get_store().exists(key)
    timelapse = next(item for item in listed if item["kind"] == "timelapse")
    await client.delete(
        f"/api/v1/print-media/{timelapse['id']}", headers=superuser_token_headers
    )
    assert not await storage.get_store().exists(key)


@pytest.mark.usefixtures("camera")
async def test_leftover_frames_of_ended_prints_are_rendered(
    db, db_engine, frames, monkeypatch
):
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    printer = Printer(
        name="MK4",
        provider="prusalink",
        # Would answer, but a snapshot now would not show the print's end.
        cameras=[{"id": "nozzle", "snapshot_url": "http://cam/snap"}],
    )
    db.add(printer)
    await db.commit()
    now = get_datetime_utc()
    job = PrintJob(
        printer_id=printer.id,
        filename="part.gcode",
        state="completed",
        started_at=now,
        finished_at=now,
        last_observed_at=now,
    )
    db.add(job)
    await db.commit()
    folder = frames / str(job.id)
    folder.mkdir(parents=True)
    (folder / "gone.mjpeg").write_bytes(JPEG_A + JPEG_B)
    (frames / "not-a-job").mkdir()

    service = capture_service(db_engine)
    try:
        await service.check()
        await asyncio.gather(*service.finishing.values())
    finally:
        await service.close()
    media = (await db.exec(select(PrintMedia))).all()
    # The camera was removed meanwhile: stored under a generic name.
    assert [(m.camera_name, m.kind, m.frames) for m in media] == [
        ("Camera", "timelapse", 2)
    ]
    assert not folder.exists()
    assert capture_module.frames_dir().is_dir()


@pytest.mark.usefixtures("camera")
async def test_layer_change_timelapse(db, db_engine, frames, monkeypatch):
    monkeypatch.setattr(capture_module, "LAYER_POLL_SECONDS", 0.01)
    printer = Printer(
        name="K1C",
        provider="moonraker",
        cameras=[
            {
                "id": "nozzle",
                "snapshot_url": "http://cam/snap",
                "timelapse": True,
                "timelapse_mode": "layer",
                "timelapse_interval_s": 3600,
            }
        ],
    )
    db.add(printer)
    await db.commit()
    now = get_datetime_utc()
    job = PrintJob(
        printer_id=printer.id,
        filename="part.gcode",
        state="printing",
        started_at=now,
        last_observed_at=now,
    )
    db.add(job)
    await db.commit()

    # Reported layers; no layer for a moment (no extra frame: interval 1 h).
    layers = iter([1, 1, 2, 2, None, None, 3, 3])
    done = asyncio.Event()

    async def current_layer(_printer_id):
        try:
            return next(layers)
        except StopIteration:
            done.set()
            return 3

    service = capture_service(db_engine)
    monkeypatch.setattr(service, "current_layer", current_layer)
    try:
        await service.check()
        await asyncio.wait_for(done.wait(), 5)
    finally:
        await service.close()
    content = (frames / str(job.id) / "nozzle.mjpeg").read_bytes()
    assert content == JPEG_A * 3
