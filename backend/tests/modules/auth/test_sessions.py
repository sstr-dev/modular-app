import hashlib
import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from app.core import security
from app.modules.auth.config import get_settings
from app.modules.auth.models import OAuthIdentity, UserSession
from app.modules.auth.service import (
    authenticate,
    create_user_session,
)
from app.modules.users.models import User
from tests.utils.utils import TEST_PASSWORD, TEST_USER_EMAIL

pytestmark = pytest.mark.anyio
BASE = "/api/v1"


async def test_login_creates_session_and_logout_revokes(
    client, db, normal_user_token_headers
):
    headers = normal_user_token_headers
    user = (await db.exec(select(User).where(User.email == TEST_USER_EMAIL))).one()
    assert user.last_login_at is not None
    token = headers["Authorization"].split()[1]
    claims = jwt.decode(token, options={"verify_signature": False})
    row = await db.get(UserSession, uuid.UUID(claims["sid"]))
    assert row.user_id == user.id
    assert row.token_hash == hashlib.sha256(token.encode()).hexdigest()
    response = await client.get(BASE + "/login/sessions", headers=headers)
    assert response.status_code == 200
    assert len(response.json()) == 1 and response.json()[0]["current"]
    assert "token_hash" not in response.text and token not in response.text
    assert (
        await client.post(BASE + "/login/logout", headers=headers)
    ).status_code == 200
    assert (await client.get(BASE + "/users/me", headers=headers)).status_code == 403
    await db.refresh(row)
    assert row.revoked_at is not None


async def test_revoke_only_owned_session(
    client, db, normal_user_token_headers, superuser_token_headers
):
    own = (
        await client.get(BASE + "/login/sessions", headers=normal_user_token_headers)
    ).json()[0]["id"]
    assert (
        await client.delete(
            BASE + f"/login/sessions/{own}", headers=superuser_token_headers
        )
    ).status_code == 404
    user = (await db.exec(select(User).where(User.email == TEST_USER_EMAIL))).one()
    second = {"Authorization": f"Bearer {await create_user_session(db, user)}"}
    assert (
        await client.delete(BASE + f"/login/sessions/{own}", headers=second)
    ).status_code == 200
    assert (
        await client.get(BASE + "/users/me", headers=normal_user_token_headers)
    ).status_code == 403
    assert (await client.get(BASE + "/users/me", headers=second)).status_code == 200


@pytest.mark.parametrize(
    "change", ["expired", "missing", "wrong_hash", "wrong_user", "legacy"]
)
async def test_invalid_session_rejected(client, db, normal_user_token_headers, change):
    token = normal_user_token_headers["Authorization"].split()[1]
    claims = jwt.decode(token, options={"verify_signature": False})
    row = await db.get(UserSession, uuid.UUID(claims["sid"]))
    if change == "expired":
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    elif change == "missing":
        await db.delete(row)
    elif change == "wrong_hash":
        row.token_hash = "0" * 64
    else:
        payload = {
            "sub": claims["sub"],
            "exp": datetime.now(UTC) + timedelta(minutes=5),
        }
        if change == "wrong_user":
            other = User(email="different@example.com")
            db.add(other)
            await db.flush()
            payload.update(sub=str(other.id), sid=claims["sid"], purpose="access")
        token = jwt.encode(
            payload,
            get_settings().SECRET_KEY.get_secret_value(),
            algorithm=security.ALGORITHM,
        )
    await db.commit()
    assert (
        await client.get(
            BASE + "/users/me", headers={"Authorization": f"Bearer {token}"}
        )
    ).status_code == 403


async def test_last_used_updates(client, db, normal_user_token_headers):
    token = normal_user_token_headers["Authorization"].split()[1]
    row = await db.get(
        UserSession,
        uuid.UUID(jwt.decode(token, options={"verify_signature": False})["sid"]),
    )
    old = datetime.now(UTC) - timedelta(minutes=5)
    row.last_used_at = old
    await db.commit()
    assert (
        await client.get(BASE + "/users/me", headers=normal_user_token_headers)
    ).status_code == 200
    await db.refresh(row)
    assert row.last_used_at.replace(tzinfo=UTC) > old


async def test_passwordless_identity_session_and_cascade(client, db):
    user = User(email="sso@example.com", password_login_enabled=False)
    db.add(user)
    await db.flush()
    identity = OAuthIdentity(
        user_id=user.id, issuer="https://identity.example", subject="subject"
    )
    db.add(identity)
    await db.commit()
    assert user.hashed_password is None
    assert (
        await authenticate(session=db, email=user.email, password=TEST_PASSWORD) is None
    )
    token = await create_user_session(db, user, identity=identity)
    assert identity.last_used_at is not None
    assert user.last_login_at is not None
    headers = {"Authorization": f"Bearer {token}"}
    assert (await client.get(BASE + "/users/me", headers=headers)).status_code == 200
    response = await client.patch(
        BASE + "/users/me/password",
        headers=headers,
        json={"current_password": TEST_PASSWORD, "new_password": "different-password"},
    )
    assert response.status_code == 400
    session_id = uuid.UUID(
        jwt.decode(token, options={"verify_signature": False})["sid"]
    )
    identity_id = identity.id
    await db.delete(user)
    await db.commit()
    db.expunge_all()
    assert await db.get(OAuthIdentity, identity_id) is None
    assert await db.get(UserSession, session_id) is None
    assert (await client.get(BASE + "/users/me", headers=headers)).status_code in (
        403,
        404,
    )


async def test_identity_uniqueness_is_scoped_to_issuer(db):
    user = User(email="identity@example.com")
    db.add(user)
    await db.flush()
    db.add_all(
        [
            OAuthIdentity(user_id=user.id, issuer=issuer, subject="same")
            for issuer in ("https://one.example", "https://two.example")
        ]
    )
    await db.commit()
    db.add(OAuthIdentity(user_id=user.id, issuer="https://one.example", subject="same"))
    with pytest.raises(IntegrityError):
        await db.commit()
    await db.rollback()


async def test_password_change_revokes_sessions(client, normal_user_token_headers):
    response = await client.patch(
        BASE + "/users/me/password",
        headers=normal_user_token_headers,
        json={"current_password": TEST_PASSWORD, "new_password": "different-password"},
    )
    assert response.status_code == 200
    assert (
        await client.get(BASE + "/users/me", headers=normal_user_token_headers)
    ).status_code == 403


async def test_superuser_can_inspect_and_revoke_user_sessions(
    client, db, normal_user_token_headers, superuser_token_headers
):
    user = (await db.exec(select(User).where(User.email == TEST_USER_EMAIL))).one()
    url = BASE + f"/users/{user.id}/sessions"
    assert (await client.get(url)).status_code == 401
    assert (await client.get(url, headers=normal_user_token_headers)).status_code == 403
    response = await client.get(url, headers=superuser_token_headers)
    assert response.status_code == 200
    rows = response.json()
    assert len(rows) == 1 and not rows[0]["current"]
    assert "token_hash" not in response.text
    session_id = rows[0]["id"]
    assert (
        await client.delete(url + f"/{session_id}", headers=normal_user_token_headers)
    ).status_code == 403
    assert (
        await client.delete(url + f"/{session_id}", headers=superuser_token_headers)
    ).status_code == 200
    assert (await client.get(url, headers=superuser_token_headers)).json() == []
    assert (
        await client.get(BASE + "/users/me", headers=normal_user_token_headers)
    ).status_code == 403
    assert (
        await client.get(BASE + "/users/me", headers=superuser_token_headers)
    ).status_code == 200
    from app.modules.audit.models import AuditLog

    audit = (
        await db.exec(select(AuditLog).where(AuditLog.action == "user.session_revoked"))
    ).one()
    assert str(user.id) in audit.message and session_id in audit.message


@pytest.mark.usefixtures("normal_user_token_headers")
async def test_admin_session_endpoints_validate_owner_and_current_session(
    client, db, superuser_token_headers
):
    user = (await db.exec(select(User).where(User.email == TEST_USER_EMAIL))).one()
    admin = (
        await client.get(BASE + "/users/me", headers=superuser_token_headers)
    ).json()
    admin_url = BASE + f"/users/{admin['id']}/sessions"
    rows = (await client.get(admin_url, headers=superuser_token_headers)).json()
    assert rows[0]["current"]
    wrong_owner = BASE + f"/users/{user.id}/sessions/{rows[0]['id']}"
    assert (
        await client.delete(wrong_owner, headers=superuser_token_headers)
    ).status_code == 404
    assert (
        await client.get(
            BASE + f"/users/{uuid.uuid4()}/sessions", headers=superuser_token_headers
        )
    ).status_code == 404
    assert (
        await client.delete(
            admin_url + f"/{uuid.uuid4()}", headers=superuser_token_headers
        )
    ).status_code == 404
    assert (
        await client.get(BASE + "/users/me", headers=superuser_token_headers)
    ).status_code == 200


async def test_refresh_slides_the_session(
    client, db, normal_user_token_headers, monkeypatch
):
    from app.modules.auth import service

    headers = normal_user_token_headers
    token = headers["Authorization"].split()[1]
    # Younger than REFRESH_AFTER: the same token comes back.
    same = await client.post(BASE + "/login/refresh", headers=headers)
    assert same.status_code == 200 and same.json()["access_token"] == token

    monkeypatch.setattr(service, "REFRESH_AFTER", timedelta(0))
    sid = uuid.UUID(jwt.decode(token, options={"verify_signature": False})["sid"])
    row = await db.get(UserSession, sid)
    old_expiry = row.expires_at
    fresh = (await client.post(BASE + "/login/refresh", headers=headers)).json()[
        "access_token"
    ]
    assert fresh != token
    claims = jwt.decode(fresh, options={"verify_signature": False})
    assert uuid.UUID(claims["sid"]) == sid  # same session, listed once
    db.expire_all()
    row = await db.get(UserSession, sid)
    assert row.expires_at.replace(tzinfo=UTC) >= old_expiry.replace(tzinfo=UTC)
    assert row.token_hash == hashlib.sha256(fresh.encode()).hexdigest()
    new_headers = {"Authorization": f"Bearer {fresh}"}
    assert (
        await client.get(BASE + "/users/me", headers=new_headers)
    ).status_code == 200
    # The previous token still works during the grace time (parallel requests),
    # and refreshing with it returns it unchanged instead of rotating again.
    assert (await client.get(BASE + "/users/me", headers=headers)).status_code == 200
    again = await client.post(BASE + "/login/refresh", headers=headers)
    assert again.json()["access_token"] == token
    sessions = (await client.get(BASE + "/login/sessions", headers=new_headers)).json()
    assert len(sessions) == 1 and sessions[0]["current"]

    # After the grace time the previous token is rejected.
    row.previous_valid_until = datetime.now(UTC) - timedelta(seconds=1)
    db.add(row)
    await db.commit()
    assert (await client.get(BASE + "/users/me", headers=headers)).status_code == 403
    assert (
        await client.get(BASE + "/users/me", headers=new_headers)
    ).status_code == 200


async def test_refresh_does_not_revive_revoked_sessions(
    client, normal_user_token_headers, monkeypatch
):
    from app.modules.auth import service

    monkeypatch.setattr(service, "REFRESH_AFTER", timedelta(0))
    headers = normal_user_token_headers
    assert (
        await client.post(BASE + "/login/logout", headers=headers)
    ).status_code == 200
    assert (
        await client.post(BASE + "/login/refresh", headers=headers)
    ).status_code == 403
