import logging

import pytest

from app.core import domain_events
from app.core.event_bus import EventBus
from app.core.exceptions import DomainError
from app.modules.api_keys import service as keys
from app.modules.api_keys.schemas import ApiKeyCreate
from app.modules.apps import service as apps
from app.modules.apps.schemas import ApplicationCreate
from app.modules.auth import service as auth
from app.modules.notifications.event_handlers import register_event_handlers
from app.modules.users import service as users
from app.modules.users.schemas import UserUpdate, UserUpdateMe
from tests.utils.utils import TEST_PASSWORD, TEST_SUPERUSER_EMAIL

pytestmark = pytest.mark.anyio


@pytest.fixture
async def tracking(db):
    bus = EventBus()
    domain_events.register_events(bus)
    scope = register_event_handlers(bus)
    db.info["event_bus"] = bus
    events = []
    for name in domain_events.EVENTS:
        bus.subscribe(name, lambda event, data, caller: events.append((event, data)))
    yield events
    scope.close()


async def test_login_only_emits_on_success(db, tracking):
    with pytest.raises(DomainError):
        await auth.handle_login_access_token(
            session=db, client_ip="", email=TEST_SUPERUSER_EMAIL, password="wrong"
        )
    assert tracking == []
    result = await auth.handle_login_access_token(
        session=db, client_ip="", email=TEST_SUPERUSER_EMAIL, password=TEST_PASSWORD
    )
    assert tracking[0][0] == "auth.login_succeeded"
    assert result["access_token"] not in tracking[0][1].model_dump_json()


async def test_created_resources_emit_without_secrets(db, tracking):
    user = await users.get_user_by_email(session=db, email=TEST_SUPERUSER_EMAIL)
    app = await apps.create_application(
        db, ApplicationCreate(id="example", name="Example", install_method="upload")
    )
    key, raw = await keys.create_api_key(
        session=db, key_in=ApiKeyCreate(name="test", user_id=user.id)
    )
    assert [name for name, _ in tracking] == ["apps.created", "api_keys.created"]
    assert tracking[0][1].app_id == app.id
    assert tracking[1][1].api_key_id == key.id
    assert raw not in tracking[1][1].model_dump_json()
    assert "hashed_key" not in tracking[1][1].model_dump()


async def test_user_updates_and_noop(db, tracking):
    user = await users.get_user_by_email(session=db, email=TEST_SUPERUSER_EMAIL)
    await users.update_user(
        session=db, db_user=user, user_in=UserUpdate(full_name="Changed")
    )
    assert tracking[-1][1].changed_fields == ("full_name",)
    tracking.clear()
    await users.update_user(
        session=db, db_user=user, user_in=UserUpdate(full_name="Changed")
    )
    assert tracking == []
    await users.handle_update_user_me(
        session=db,
        client_ip="",
        current_user=user,
        user_in=UserUpdateMe(full_name="Self update"),
    )
    assert tracking[-1][0] == "users.updated"
    assert tracking[-1][1].changed_fields == ("full_name",)


async def test_failed_commit_does_not_emit(db, tracking, monkeypatch):
    async def fail(_session):
        raise RuntimeError("commit failed")

    monkeypatch.setattr(apps, "commit", fail)
    with pytest.raises(RuntimeError):
        await apps.create_application(
            db, ApplicationCreate(id="failed", name="Failed", install_method="upload")
        )
    assert tracking == []
    await db.rollback()


async def test_example_logging_and_handler_failure(db, tracking, caplog):
    user = await users.get_user_by_email(session=db, email=TEST_SUPERUSER_EMAIL)

    def fail(_event, _data, _caller):
        raise RuntimeError("sensitive handler exception")

    db.info["event_bus"].subscribe("users.updated", fail)
    with caplog.at_level(logging.INFO, logger="app"):
        result = await users.update_user(
            session=db, db_user=user, user_in=UserUpdate(full_name="Saved")
        )
    assert tracking[-1][0] == "users.updated"
    assert result.full_name == "Saved"
    assert "Domain event: users.updated" in caplog.text
    assert "Domain event handler failed: users.updated" in caplog.text
    assert "sensitive handler exception" not in caplog.text


@pytest.mark.parametrize("caller", [None, "module.auth.login", ""])
async def test_publisher_forwards_only_explicit_caller(db, tracking, caller):
    received = []
    db.info["event_bus"].subscribe(
        "apps.created", lambda event, data, source: received.append(source)
    )
    await domain_events.publish(
        db,
        "apps.created",
        domain_events.ApplicationCreated(app_id="test"),
        caller=caller,
    )
    assert received == [caller]
    assert tracking[-1][0] == "apps.created"
