import asyncio
import uuid

import pytest
from pydantic import SecretStr

from app.core import domain_events
from app.core.exceptions import DomainError
from app.modules.notifications import channels, dispatcher, service
from app.modules.notifications.settings import NotificationConfig

pytestmark = pytest.mark.anyio


class FakeResponse:
    def __init__(self, status_code=200, body=None):
        self.status_code = status_code
        self.body = body or {"status": 1}

    def json(self):
        return self.body


class FakeClient:
    calls: list = []
    response = FakeResponse()

    def __init__(self, **_kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return False

    async def post(self, url, data):
        FakeClient.calls.append((url, data))
        return FakeClient.response


class FakeHA:
    def __init__(self, fail=()):
        self.sent = []
        self.fail = fail

    async def notify(self, target, title, message, url=None):
        if target in self.fail:
            raise DomainError(status_code=404, detail="Not found in Home Assistant")
        self.sent.append((target, title, message))


def config(**values):
    return NotificationConfig(
        pushover_token=SecretStr("app"),
        pushover_user=SecretStr("user"),
        homeassistant_targets="mobile_app_pixel, mobile_app_ipad",
        smtp_host="smtp",
        from_email="farm@example.com",
        email_recipients="a@example.com, b@example.com",
        **values,
    )


@pytest.fixture
def fakes(monkeypatch):
    FakeClient.calls = []
    FakeClient.response = FakeResponse()
    monkeypatch.setattr(channels.httpx, "AsyncClient", FakeClient)
    ha = FakeHA(fail={"mobile_app_ipad"})

    async def client():
        return ha

    monkeypatch.setattr("app.modules.printers.power.home_assistant.client", client)
    mails = []
    monkeypatch.setattr(service, "send_email", lambda **kwargs: mails.append(kwargs))
    return ha, mails


async def test_deliver_through_all_channels(fakes):
    ha, mails = fakes
    notice = channels.Notice(
        title="Alpha: print failed", message="part.gcode", urgent=True
    )
    results = await channels.deliver(
        config(pushover_priority=0), notice, ["pushover", "homeassistant", "email"]
    )
    assert results == {
        "pushover": None,
        "homeassistant": "mobile_app_ipad: Not found in Home Assistant",
        "email": None,
    }
    url, data = FakeClient.calls[0]
    assert url == channels.PUSHOVER_URL
    assert data == {
        "token": "app",
        "user": "user",
        "title": "Alpha: print failed",
        "message": "part.gcode",
        "priority": "1",  # urgent raises the configured priority
    }
    assert ha.sent == [("mobile_app_pixel", "Alpha: print failed", "part.gcode")]
    assert [mail["email_to"] for mail in mails] == ["a@example.com", "b@example.com"]
    assert mails[0]["subject"] == "Alpha: print failed"

    FakeClient.response = FakeResponse(400, {"errors": ["user key is invalid"]})
    failed = await channels.deliver(config(), notice, ["pushover"])
    assert failed == {"pushover": "Pushover rejected the message: user key is invalid"}
    missing = await channels.deliver(
        NotificationConfig(), notice, ["pushover", "email"]
    )
    assert missing == {
        "pushover": "Set the Pushover app token and user key",
        "email": "Set the SMTP host and sender",
    }


def test_settings_check_requires_configured_channels():
    from app.modules.notifications.settings import _check

    with pytest.raises(ValueError, match="Pushover"):
        _check(NotificationConfig(channels=["pushover"]))
    with pytest.raises(ValueError, match="notify service"):
        _check(NotificationConfig(homeassistant_targets="notify.mobile_app_x"))
    _check(config(channels=["pushover", "homeassistant", "email"]))


def printer_event(state="failed"):
    return domain_events.PrintEvent(
        printer_id=uuid.uuid4(),
        printer_name="Alpha",
        job_id=uuid.uuid4(),
        filename="bracket.gcode",
        state=state,
        message="Thermal runaway",
        print_duration=5400,
    )


def test_notice_texts():
    failed = dispatcher.notice_for("printers.print_failed", printer_event())
    assert failed.title == "Alpha: print failed"
    assert failed.message == "bracket.gcode\n1h 30m\nThermal runaway"
    assert failed.urgent
    low = dispatcher.notice_for(
        "printers.spool_low",
        domain_events.SpoolLow(
            printer_id=uuid.uuid4(),
            printer_name="Alpha",
            provider="spoolman",
            spool_id=7,
            spool_name="Galaxy Black",
            tool=1,
            remaining_g=80,
            threshold_g=100,
        ),
    )
    assert (low.title, low.message) == (
        "Alpha: spool low (T1)",
        "#7 Galaxy Black: 80 g left (threshold 100 g)",
    )


async def test_dispatcher_sends_selected_events(monkeypatch):
    from app.core.event_bus import EventBus

    bus = EventBus()
    domain_events.register_events(bus)
    sent = []

    async def deliver(_config, notice, selected, **_kwargs):
        sent.append((notice.title, selected))
        return dict.fromkeys(selected)

    settings = config(channels=["pushover"], events=["printers.print_failed"])

    async def notification_config(_session):
        return settings

    class Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_exc):
            return False

    monkeypatch.setattr(dispatcher.channels, "deliver", deliver)
    monkeypatch.setattr(dispatcher, "notification_config", notification_config)
    notifier = dispatcher.NotificationDispatcher(bus, Session)
    await bus.emit("printers.print_failed", printer_event())
    await bus.emit("printers.print_completed", printer_event("completed"))
    await asyncio.sleep(0)
    await asyncio.gather(*notifier.tasks)
    assert sent == [("Alpha: print failed", ["pushover"])]
    await notifier.close()
