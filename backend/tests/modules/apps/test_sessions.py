import uuid
from unittest.mock import AsyncMock, Mock

import pytest
from sqlmodel import select

from app.core.exceptions import DomainError
from app.modules.apps import config, launch, sessions
from app.modules.apps.models import ApplicationRecord
from app.modules.users.models import User
from tests.utils.utils import TEST_SUPERUSER_EMAIL

pytestmark = pytest.mark.anyio


@pytest.fixture
def redis_client(monkeypatch):
    client = AsyncMock()
    client.__aenter__.return_value = client
    client.get.return_value = None
    client.expire.return_value = True
    monkeypatch.setattr(sessions.Redis, "from_url", Mock(return_value=client))
    return client


@pytest.fixture
async def installed_app(db):
    app = ApplicationRecord(
        id="sample", name="Sample", install_method="upload", current_generation="a" * 32
    )
    db.add(app)
    await db.commit()
    return app


async def test_session_creation_has_ttl_and_hashed_key(redis_client):
    record = sessions.AppSession(
        user_id=uuid.uuid4(), app_id="sample", generation="a" * 32, revision=1
    )
    ticket, expires = await sessions.create(record)
    assert len(ticket) == 43
    args, kwargs = redis_client.set.call_args
    assert ticket not in args[0]
    assert args[0] == sessions.key(ticket)
    assert sessions.AppSession.model_validate_json(args[1]) == record
    assert kwargs["ex"] == config.get_settings().APP_LAUNCH_TTL_SECONDS
    assert expires > 0
    redis_client.get.return_value = args[1]
    assert await sessions.read(ticket) == record


@pytest.mark.parametrize("ticket", ["", "short", "/" * 43, "é" * 43])
async def test_invalid_ticket_rejected_before_redis(redis_client, ticket):
    with pytest.raises(DomainError) as error:
        await sessions.read(ticket)
    assert error.value.status_code == 403
    redis_client.get.assert_not_awaited()


@pytest.mark.parametrize("value", [None, "invalid-json", "{}"])
async def test_missing_or_corrupt_session_is_expired(redis_client, value):
    redis_client.get.return_value = value
    with pytest.raises(DomainError) as error:
        await sessions.read("a" * 43)
    assert error.value.status_code == 403


async def test_expired_session_cannot_be_recreated_by_renewal(redis_client):
    redis_client.expire.return_value = False
    with pytest.raises(DomainError) as error:
        await sessions.extend("a" * 43)
    assert error.value.status_code == 403
    redis_client.set.assert_not_awaited()


async def test_owner_can_renew_current_release(db, installed_app, redis_client):
    owner = (
        await db.exec(select(User).where(User.email == TEST_SUPERUSER_EMAIL))
    ).one()
    record = sessions.AppSession(
        user_id=owner.id,
        app_id=installed_app.id,
        generation=installed_app.current_generation,
        revision=installed_app.revision,
    )
    redis_client.get.return_value = record.model_dump_json()
    assert await launch.renew(db, owner, installed_app.id, "a" * 43) > 0
    redis_client.expire.assert_awaited_once()


@pytest.mark.parametrize(
    "field,value",
    [
        ("user_id", str(uuid.UUID(int=1))),
        ("app_id", "different"),
        ("generation", "b" * 32),
        ("revision", 2),
    ],
)
async def test_session_owner_app_and_release_boundaries(
    db, installed_app, redis_client, field, value
):
    owner = (
        await db.exec(select(User).where(User.email == TEST_SUPERUSER_EMAIL))
    ).one()
    data = {
        "user_id": str(owner.id),
        "app_id": installed_app.id,
        "generation": installed_app.current_generation,
        "revision": installed_app.revision,
    }
    data[field] = value
    redis_client.get.return_value = sessions.AppSession.model_validate(
        data
    ).model_dump_json()
    with pytest.raises(DomainError) as error:
        await launch.renew(db, owner, installed_app.id, "a" * 43)
    assert error.value.status_code == 403
    redis_client.expire.assert_not_awaited()


async def test_deactivated_owner_cannot_use_existing_ticket(
    db, installed_app, redis_client
):
    owner = (
        await db.exec(select(User).where(User.email == TEST_SUPERUSER_EMAIL))
    ).one()
    redis_client.get.return_value = sessions.AppSession(
        user_id=owner.id,
        app_id=installed_app.id,
        generation=installed_app.current_generation,
        revision=1,
    ).model_dump_json()
    owner.is_active = False
    db.add(owner)
    await db.commit()
    with pytest.raises(DomainError) as error:
        await launch.session_app(db, installed_app.id, "a" * 43)
    assert error.value.status_code == 403
