import uuid
from datetime import timedelta
from types import SimpleNamespace

import pytest

from app.core.datetime import get_datetime_utc
from app.modules.notifications.dispatcher import notice_for
from app.modules.printers import offline_watch
from app.modules.printers.dashboard import overview as dashboard

pytestmark = pytest.mark.anyio

PRINTER = uuid.uuid4()


def view(connection, state="printing", filename="part.gcode"):
    return SimpleNamespace(
        id=PRINTER,
        name="K1C",
        group="Farm",
        connection=connection,
        state=state,
        filename=filename,
    )


@pytest.fixture
def live(monkeypatch):
    current = {"view": view("online")}
    published = []

    async def overview(*_args):
        return SimpleNamespace(data=[current["view"]])

    async def publish(_session, event, data):
        published.append((event, data))

    monkeypatch.setattr(dashboard, "overview", overview)
    monkeypatch.setattr(offline_watch.domain_events, "publish", publish)
    return SimpleNamespace(current=current, published=published)


async def test_reports_once_after_delay_during_print(live):
    watch = offline_watch.OfflineWatch(sessions=None)  # type: ignore[arg-type]
    start = get_datetime_utc()
    assert await watch.sweep(None, start) == 0  # type: ignore[arg-type]
    live.current["view"] = view("stale")
    assert await watch.sweep(None, start + timedelta(minutes=1)) == 0  # type: ignore[arg-type]
    assert await watch.sweep(None, start + timedelta(minutes=5)) == 0  # type: ignore[arg-type]
    assert await watch.sweep(None, start + timedelta(minutes=7)) == 1  # type: ignore[arg-type]
    event, data = live.published[0]
    assert event == "printers.offline" and data.printer_name == "K1C"
    assert "part.gcode" in (data.note or "")
    notice = notice_for(event, data)
    assert notice.title == "K1C: printer offline during a print" and notice.urgent
    # Only once while offline.
    assert await watch.sweep(None, start + timedelta(minutes=20)) == 0  # type: ignore[arg-type]
    # Back online and printing, then lost again: reported again.
    live.current["view"] = view("online")
    await watch.sweep(None, start + timedelta(minutes=21))  # type: ignore[arg-type]
    live.current["view"] = view("offline")
    await watch.sweep(None, start + timedelta(minutes=22))  # type: ignore[arg-type]
    assert await watch.sweep(None, start + timedelta(minutes=28)) == 1  # type: ignore[arg-type]


@pytest.mark.parametrize("first", [view("online", state="idle"), view("unknown")])
async def test_idle_or_unseen_printers_are_not_reported(live, first):
    watch = offline_watch.OfflineWatch(sessions=None)  # type: ignore[arg-type]
    start = get_datetime_utc()
    live.current["view"] = first
    await watch.sweep(None, start)  # type: ignore[arg-type]
    live.current["view"] = view("offline")
    await watch.sweep(None, start + timedelta(minutes=1))  # type: ignore[arg-type]
    assert await watch.sweep(None, start + timedelta(minutes=10)) == 0  # type: ignore[arg-type]
    assert not live.published
