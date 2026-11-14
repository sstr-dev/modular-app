import base64
from datetime import UTC, datetime, timedelta
from functools import partial
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import httpx2
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlmodel import select

from app.modules.app_settings.models import AppSettings
from app.modules.auth import oidc_login as flow
from app.modules.auth.models import (
    OAuthIdentity,
    OIDCAuthState,
    OIDCLoginTicket,
    OIDCRoleGrant,
    OIDCSettings,
    UserSession,
)
from app.modules.rbac.models import Permission, Role, RolePermission, UserRole
from app.modules.rbac.service import get_user_permission_keys
from app.modules.users.models import User

pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("provider")]
ISSUER = "https://identity.example/realm"
BASE = "/api/v1/oidc"


@pytest.fixture
def provider_network(monkeypatch):
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    numbers = private.public_key().public_numbers()

    def encode(value):
        return (
            base64.urlsafe_b64encode(
                value.to_bytes((value.bit_length() + 7) // 8, "big")
            )
            .rstrip(b"=")
            .decode()
        )

    jwk = {
        "kty": "RSA",
        "kid": "signing",
        "use": "sig",
        "alg": "RS256",
        "n": encode(numbers.n),
        "e": encode(numbers.e),
    }
    state = {
        "nonce": "",
        "requests": [],
        "claims": {},
        "metadata": {},
        "userinfo": None,
        "bad_signature": False,
    }

    def handler(request):
        state["requests"].append(request)
        if request.url.path.endswith("openid-configuration"):
            return httpx2.Response(
                200,
                json={
                    "issuer": ISSUER,
                    "authorization_endpoint": ISSUER + "/authorize",
                    "token_endpoint": ISSUER + "/token",
                    "jwks_uri": ISSUER + "/jwks",
                    "token_endpoint_auth_methods_supported": [
                        "none",
                        "client_secret_basic",
                    ],
                    "id_token_signing_alg_values_supported": ["RS256"],
                    **state["metadata"],
                },
            )
        if request.url.path.endswith("/token"):
            now = int(datetime.now(UTC).timestamp())
            claims = {
                "iss": ISSUER,
                "sub": "subject-1",
                "aud": "client",
                "iat": now,
                "exp": now + 300,
                "nonce": state["nonce"],
                "email": "new-user@example.com",
                "email_verified": True,
                "groups": ["team"],
                **state["claims"],
            }
            key = (
                rsa.generate_private_key(public_exponent=65537, key_size=2048)
                if state["bad_signature"]
                else private
            )
            return httpx2.Response(
                200,
                json={
                    "access_token": "provider-access",
                    "token_type": "Bearer",
                    "id_token": jwt.encode(
                        claims, key, algorithm="RS256", headers={"kid": "signing"}
                    ),
                },
            )
        if request.url.path.endswith("/jwks"):
            return httpx2.Response(200, json={"keys": [jwk]})
        if request.url.path.endswith("/userinfo"):
            return httpx2.Response(200, json=state["userinfo"])
        raise AssertionError(f"Unexpected provider request: {request.url.path}")

    transport = httpx2.MockTransport(handler)
    monkeypatch.setattr(
        flow,
        "httpx2",
        SimpleNamespace(AsyncClient=partial(httpx2.AsyncClient, transport=transport)),
    )
    monkeypatch.setattr(
        flow, "AsyncOAuth2Client", partial(flow.AsyncOAuth2Client, transport=transport)
    )
    return state


@pytest.fixture
async def provider(db):
    row = OIDCSettings(
        slug="authentik",
        enabled=True,
        issuer_url=ISSUER,
        client_id="client",
        auto_create_users=True,
    )
    db.add(row)
    await db.commit()
    return row


async def begin(client, network, slug="authentik"):
    response = await client.get(f"{BASE}/{slug}/start")
    assert response.status_code == 302
    params = parse_qs(urlsplit(response.headers["location"]).query)
    network["nonce"] = params["nonce"][0]
    return response, params


async def finish_callback(client, params, slug="authentik"):
    return await client.get(
        f"{BASE}/{slug}/callback",
        params={"state": params["state"][0], "code": "provider-code"},
    )


def handoff(response):
    assert response.status_code == 302
    location = response.headers["location"]
    assert "error=" not in location
    assert "access_token" not in location
    return parse_qs(urlsplit(location).fragment)["oidc_code"][0]


async def exchange(client, code, **kwargs):
    return await client.post(
        BASE + "/complete",
        json={"code": code},
        headers={"Origin": "http://test"},
        **kwargs,
    )


async def test_full_login_and_single_use_handoff(client, db, provider_network):
    response, params = await begin(client, provider_network)
    assert params["response_type"] == ["code"]
    assert params["code_challenge_method"] == ["S256"]
    assert params["redirect_uri"] == ["http://test/api/v1/oidc/authentik/callback"]
    assert "HttpOnly" in response.headers["set-cookie"]
    assert response.headers["cache-control"] == "no-store"
    stored = (await db.exec(select(OIDCAuthState))).one()
    assert (
        params["code_challenge"][0]
        == base64.urlsafe_b64encode(
            __import__("hashlib").sha256(stored.code_verifier.encode()).digest()
        )
        .rstrip(b"=")
        .decode()
    )
    code = handoff(await finish_callback(client, params))
    replay = await finish_callback(client, params)
    assert "error=oidc_failed" in replay.headers["location"]
    response = await exchange(client, code)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    token = response.json()["access_token"]
    assert (await exchange(client, code)).status_code == 400
    user = (
        await db.exec(select(User).where(User.email == "new-user@example.com"))
    ).one()
    await db.refresh(user)
    assert (
        user.hashed_password is None
        and not user.password_login_enabled
        and not user.is_superuser
    )
    assert user.last_login_at is not None
    identity = (await db.exec(select(OAuthIdentity))).one()
    assert identity.last_used_at is not None and identity.provider_email_verified
    local_session = (await db.exec(select(UserSession))).one()
    assert local_session.oauth_identity_id == identity.id
    assert local_session.token_hash != token
    assert (
        await client.get(
            "/api/v1/users/me", headers={"Authorization": "Bearer " + token}
        )
    ).status_code == 200
    token_request = next(
        r for r in provider_network["requests"] if r.url.path.endswith("/token")
    )
    payload = parse_qs(token_request.content.decode())
    assert payload["code_verifier"] == [stored.code_verifier]
    assert payload["redirect_uri"] == params["redirect_uri"]


@pytest.mark.parametrize(
    "claims",
    [
        {"nonce": "wrong"},
        {"iss": "https://other.example"},
        {"aud": "wrong"},
        {"exp": 1},
        {"iat": 9999999999},
        {"aud": ["client", "other"]},
        {"azp": "other"},
        {"email_verified": "true"},
        {"groups": "team"},
        {"sub": ""},
        {"at_hash": "wrong"},
    ],
)
async def test_invalid_tokens_never_create_user(client, db, provider_network, claims):
    provider_network["claims"] = claims
    _, params = await begin(client, provider_network)
    response = await finish_callback(client, params)
    assert "error=oidc_failed" in response.headers["location"]
    assert not (await db.exec(select(OAuthIdentity))).all()
    assert not (await db.exec(select(OIDCLoginTicket))).all()


def at_hash(access_token: str) -> str:
    digest = __import__("hashlib").sha256(access_token.encode()).digest()
    return base64.urlsafe_b64encode(digest[:16]).rstrip(b"=").decode()


async def test_matching_at_hash_is_accepted(client, db, provider_network):
    provider_network["claims"] = {"at_hash": at_hash("provider-access")}
    _, params = await begin(client, provider_network)
    handoff(await finish_callback(client, params))
    assert (await db.exec(select(OAuthIdentity))).one()


def test_check_at_hash():
    flow.check_at_hash({}, None, "RS256")
    flow.check_at_hash({"at_hash": at_hash("token")}, "token", "RS256")
    for claims, token, algorithm in (
        ({"at_hash": at_hash("token")}, "other", "RS256"),
        ({"at_hash": at_hash("token")}, None, "RS256"),
        ({"at_hash": at_hash("token")}, "token", "RS384"),
        ({"at_hash": 1}, "token", "RS256"),
    ):
        with pytest.raises(ValueError):
            flow.check_at_hash(claims, token, algorithm)


async def test_signature_and_discovery_mismatch(client, db, provider_network):
    provider_network["metadata"]["issuer"] = "https://wrong.example"
    response = await client.get(BASE + "/authentik/start")
    assert "error=oidc_failed" in response.headers["location"]
    assert not (await db.exec(select(OIDCAuthState))).all()
    provider_network["metadata"] = {}
    provider_network["bad_signature"] = True
    _, params = await begin(client, provider_network)
    assert (
        "error=oidc_failed"
        in (await finish_callback(client, params)).headers["location"]
    )


async def test_browser_binding_expiry_and_provider_binding(
    client, db, provider_network
):
    _, params = await begin(client, provider_network)
    cookies = dict(client.cookies)
    client.cookies.clear()
    assert (
        "error=oidc_failed"
        in (await finish_callback(client, params)).headers["location"]
    )
    client.cookies.update(cookies)
    other = OIDCSettings(
        slug="other", enabled=True, issuer_url=ISSUER, client_id="client"
    )
    db.add(other)
    await db.commit()
    assert (
        "error=oidc_failed"
        in (await finish_callback(client, params, "other")).headers["location"]
    )
    client.cookies.update(cookies)
    stored = (await db.exec(select(OIDCAuthState))).one()
    stored.created_at = datetime.now(UTC) - timedelta(minutes=11)
    await db.commit()
    assert (
        "error=oidc_failed"
        in (await finish_callback(client, params)).headers["location"]
    )
    assert not any(r.url.path.endswith("/token") for r in provider_network["requests"])


async def test_existing_email_not_linked_and_auto_creation_switch(
    client, db, provider, provider_network
):
    db.add(User(email="new-user@example.com"))
    await db.commit()
    _, params = await begin(client, provider_network)
    assert (
        "error=oidc_failed"
        in (await finish_callback(client, params)).headers["location"]
    )
    assert not (await db.exec(select(OAuthIdentity))).all()
    provider_network["claims"]["email"] = "another@example.com"
    provider.auto_create_users = False
    db.add(provider)
    await db.commit()
    _, params = await begin(client, provider_network)
    assert (
        "error=oidc_failed"
        in (await finish_callback(client, params)).headers["location"]
    )


async def test_handoff_binding_origin_expiry_and_disabled_provider(
    client, db, provider, provider_network
):
    _, params = await begin(client, provider_network)
    code = handoff(await finish_callback(client, params))
    cookies = dict(client.cookies)
    client.cookies.clear()
    assert (await exchange(client, code)).status_code == 400
    client.cookies.update(cookies)
    assert (
        await client.post(
            BASE + "/complete",
            json={"code": code},
            headers={"Origin": "https://evil.example"},
        )
    ).status_code == 403
    ticket = await db.get(OIDCLoginTicket, flow.digest(code))
    ticket.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    await db.commit()
    assert (await exchange(client, code)).status_code == 400
    provider.enabled = False
    db.add(provider)
    await db.commit()
    assert (await client.get(BASE + "/authentik/start")).status_code == 404
    assert not (await db.exec(select(UserSession))).all()


async def test_global_disabled_and_configuration_change(
    client, db, provider, provider_network
):
    _, params = await begin(client, provider_network)
    provider.client_id = "changed"
    await db.commit()
    assert (
        "error=oidc_failed"
        in (await finish_callback(client, params)).headers["location"]
    )
    db.add(AppSettings(auth_mode="disabled"))
    await db.commit()
    assert (await client.get(BASE + "/authentik/start")).status_code == 404
    assert (await client.get(BASE + "/public-info")).json() == {
        "enabled": False,
        "providers": [],
    }


async def test_group_roles_sync_preserves_manual_assignments(
    client, db, provider, provider_network
):
    role = Role(key="team-reader", name="Team reader")
    manual = Role(key="manual", name="Manual")
    permission = Permission(key="notes:read")
    db.add_all([role, manual, permission])
    await db.flush()
    db.add(RolePermission(role_id=role.id, permission_id=permission.id))
    provider.group_role_mapping = {"team": ["team-reader"]}
    await db.commit()
    _, params = await begin(client, provider_network)
    assert (
        await exchange(client, handoff(await finish_callback(client, params)))
    ).status_code == 200
    user = (
        await db.exec(select(User).where(User.email == "new-user@example.com"))
    ).one()
    assert "notes:read" in await get_user_permission_keys(session=db, user_id=user.id)
    db.add(UserRole(user_id=user.id, role_id=manual.id))
    await db.commit()
    provider_network["claims"]["groups"] = []
    _, params = await begin(client, provider_network)
    assert (
        await exchange(client, handoff(await finish_callback(client, params)))
    ).status_code == 200
    assert "notes:read" not in await get_user_permission_keys(
        session=db, user_id=user.id
    )
    assert not (await db.exec(select(OIDCRoleGrant))).all()
    assert await db.get(UserRole, (user.id, manual.id)) is not None


async def test_userinfo_subject_must_match(client, db, provider, provider_network):
    provider_network["metadata"]["userinfo_endpoint"] = ISSUER + "/userinfo"
    provider.groups_claim = "roles"
    await db.commit()
    provider_network["userinfo"] = {"sub": "attacker", "email": "other@example.com"}
    _, params = await begin(client, provider_network)
    assert (
        "error=oidc_failed"
        in (await finish_callback(client, params)).headers["location"]
    )
    assert not (await db.exec(select(OAuthIdentity))).all()


async def test_confidential_client_and_explicit_discovery(
    client, db, provider, provider_network, monkeypatch
):
    from cryptography.fernet import Fernet

    from app.core import encryption
    from app.core.config import EncryptionSettings

    settings = EncryptionSettings(
        _env_file=None, DB_ENC_KEY=None, OIDC_ENC_KEY=Fernet.generate_key().decode()
    )
    monkeypatch.setattr(encryption, "get_encryption_settings", lambda: settings)
    provider.set_client_secret("confidential-secret")
    provider.discovery_url = ISSUER + "/custom/.well-known/openid-configuration"
    await db.commit()
    _, params = await begin(client, provider_network)
    response = await finish_callback(client, params)
    assert (await exchange(client, handoff(response))).status_code == 200
    requests = provider_network["requests"]
    assert any("/custom/" in r.url.path for r in requests)
    token_request = next(r for r in requests if r.url.path.endswith("/token"))
    assert (
        token_request.headers["Authorization"]
        == "Basic " + base64.b64encode(b"client:confidential-secret").decode()
    )
    assert "confidential-secret" not in response.headers["location"]


async def test_inactive_user_and_service_account_cannot_login(
    client, db, provider_network
):
    user = User(email="linked@example.com", is_active=False)
    db.add(user)
    await db.flush()
    db.add(OAuthIdentity(user_id=user.id, issuer=ISSUER, subject="subject-1"))
    await db.commit()
    _, params = await begin(client, provider_network)
    assert (
        "error=oidc_failed"
        in (await finish_callback(client, params)).headers["location"]
    )
    user = (await db.exec(select(User).where(User.email == "linked@example.com"))).one()
    user.is_active, user.is_service_account = True, True
    await db.commit()
    _, params = await begin(client, provider_network)
    assert (
        "error=oidc_failed"
        in (await finish_callback(client, params)).headers["location"]
    )
    assert not (await db.exec(select(UserSession))).all()


async def test_handoff_replay_with_restored_cookie_and_provider_disable(
    client, db, provider_network
):
    _, params = await begin(client, provider_network)
    code = handoff(await finish_callback(client, params))
    cookies = dict(client.cookies)
    assert (await exchange(client, code)).status_code == 200
    client.cookies.update(cookies)
    assert (await exchange(client, code)).status_code == 400
    _, params = await begin(client, provider_network)
    code = handoff(await finish_callback(client, params))
    provider = (
        await db.exec(select(OIDCSettings).where(OIDCSettings.slug == "authentik"))
    ).one()
    provider.enabled = False
    await db.commit()
    assert (await exchange(client, code)).status_code == 404
    assert len((await db.exec(select(UserSession))).all()) == 1


async def test_provider_rejection_consumes_state(client, db, provider_network):
    _, params = await begin(client, provider_network)
    cookies = dict(client.cookies)
    response = await client.get(
        BASE + "/authentik/callback",
        params={"state": params["state"][0], "error": "access_denied"},
    )
    assert "error=oidc_failed" in response.headers["location"]
    client.cookies.update(cookies)
    assert (
        "error=oidc_failed"
        in (await finish_callback(client, params)).headers["location"]
    )
    assert not (await db.exec(select(OIDCLoginTicket))).all()


async def test_https_flow_uses_host_bound_secure_cookies(client, db, provider_network):
    db.add(AppSettings(public_url="https://test"))
    await db.commit()
    client.base_url = "https://test"
    response, params = await begin(client, provider_network)
    cookie = response.headers["set-cookie"]
    assert cookie.startswith("__Host-oidc_state_")
    assert "Secure" in cookie and "HttpOnly" in cookie and "Path=/;" in cookie
    assert "Domain=" not in cookie
    response = await finish_callback(client, params)
    code = handoff(response)
    assert any(
        c.startswith("__Host-oidc_finish_")
        for c in response.headers.get_list("set-cookie")
    )
    result = await client.post(
        BASE + "/complete", json={"code": code}, headers={"Origin": "https://test"}
    )
    assert result.status_code == 200


async def begin_link(client, network, headers):
    response = await client.post(BASE + "/authentik/link", headers=headers)
    assert response.status_code == 200
    params = parse_qs(urlsplit(response.json()["authorization_url"]).query)
    network["nonce"] = params["nonce"][0]
    return params


async def finish_link(client, params, headers):
    response = await finish_callback(client, params)
    assert "oidc_link=" in response.headers["location"]
    assert "oidc_code=" not in response.headers["location"]
    code = parse_qs(urlsplit(response.headers["location"]).fragment)["oidc_link"][0]
    response = await client.post(
        BASE + "/identities/link/complete",
        headers={**headers, "Origin": "http://test"},
        json={"code": code},
    )
    return response, code


async def test_self_link_existing_account_without_email_matching(
    client, db, provider, provider_network, normal_user_token_headers
):
    from tests.utils.utils import TEST_USER_EMAIL

    provider.auto_create_users = False
    await db.commit()
    params = await begin_link(client, provider_network, normal_user_token_headers)
    assert not (await db.exec(select(OAuthIdentity))).all()
    response, code = await finish_link(client, params, normal_user_token_headers)
    assert response.status_code == 200
    local_user = (
        await db.exec(select(User).where(User.email == TEST_USER_EMAIL))
    ).one()
    identity = await db.get(
        OAuthIdentity, __import__("uuid").UUID(response.json()["id"])
    )
    assert identity.user_id == local_user.id
    assert identity.provider_email == "new-user@example.com"
    assert not (
        await db.exec(select(User).where(User.email == "new-user@example.com"))
    ).all()
    assert len((await db.exec(select(UserSession))).all()) == 1
    assert (
        await client.post(
            BASE + "/identities/link/complete",
            headers={**normal_user_token_headers, "Origin": "http://test"},
            json={"code": code},
        )
    ).status_code == 400
    listing = await client.get(BASE + "/identities", headers=normal_user_token_headers)
    assert listing.status_code == 200
    assert listing.json()["identities"][0]["can_unlink"]
    assert listing.json()["providers"][0]["slug"] == "authentik"
    # The explicitly linked subject can now log in even with auto-provisioning disabled.
    _, params = await begin(client, provider_network)
    assert (
        await exchange(client, handoff(await finish_callback(client, params)))
    ).status_code == 200


async def test_link_cannot_take_identity_from_another_user(
    client, db, provider_network, normal_user_token_headers
):
    another = User(email="owner@example.com")
    db.add(another)
    await db.flush()
    identity = OAuthIdentity(user_id=another.id, issuer=ISSUER, subject="subject-1")
    db.add(identity)
    await db.commit()
    identity_id, owner_id = identity.id, another.id
    params = await begin_link(client, provider_network, normal_user_token_headers)
    response, _ = await finish_link(client, params, normal_user_token_headers)
    assert response.status_code == 409
    assert (await db.get(OAuthIdentity, identity_id)).user_id == owner_id
    assert (
        await client.delete(
            BASE + f"/identities/{identity_id}", headers=normal_user_token_headers
        )
    ).status_code == 404


async def test_link_requires_original_session_and_browser(
    client, db, provider_network, normal_user_token_headers, superuser_token_headers
):
    assert (await client.get(BASE + "/identities")).status_code == 401
    assert (await client.post(BASE + "/authentik/link")).status_code == 401
    params = await begin_link(client, provider_network, normal_user_token_headers)
    callback = await finish_callback(client, params)
    code = parse_qs(urlsplit(callback.headers["location"]).fragment)["oidc_link"][0]
    endpoint = BASE + "/identities/link/complete"
    assert (
        await client.post(
            endpoint,
            headers={**superuser_token_headers, "Origin": "http://test"},
            json={"code": code},
        )
    ).status_code == 400
    assert (
        await client.post(
            endpoint,
            headers={**normal_user_token_headers, "Origin": "https://evil.example"},
            json={"code": code},
        )
    ).status_code == 403
    client.cookies.clear()
    assert (
        await client.post(
            endpoint,
            headers={**normal_user_token_headers, "Origin": "http://test"},
            json={"code": code},
        )
    ).status_code == 400
    assert not (await db.exec(select(OAuthIdentity))).all()


async def test_logout_cancels_linking(
    client, db, provider_network, normal_user_token_headers
):
    params = await begin_link(client, provider_network, normal_user_token_headers)
    assert (
        await client.post("/api/v1/login/logout", headers=normal_user_token_headers)
    ).status_code == 200
    result = await finish_callback(client, params)
    assert "oidc_error=failed" in result.headers["location"]
    assert not (await db.exec(select(OAuthIdentity))).all()


async def test_unlink_revokes_identity_sessions_and_removes_provider_grants(
    client, db, provider, provider_network, normal_user_token_headers
):
    params = await begin_link(client, provider_network, normal_user_token_headers)
    response, _ = await finish_link(client, params, normal_user_token_headers)
    identity = await db.get(
        OAuthIdentity, __import__("uuid").UUID(response.json()["id"])
    )
    user = await db.get(User, identity.user_id)
    identity_id = identity.id
    oidc_token = await flow.create_user_session(db, user, identity=identity)
    role = Role(key="oidc-test", name="OIDC")
    db.add(role)
    await db.flush()
    db.add(OIDCRoleGrant(provider_id=provider.id, user_id=user.id, role_id=role.id))
    db.add(UserRole(user_id=user.id, role_id=role.id))
    await db.commit()
    response = await client.delete(
        BASE + f"/identities/{identity_id}",
        headers={"Authorization": "Bearer " + oidc_token},
    )
    assert response.status_code == 200 and response.json()["current_session_revoked"]
    assert (
        await client.get(
            "/api/v1/users/me", headers={"Authorization": "Bearer " + oidc_token}
        )
    ).status_code == 403
    assert (
        await client.get("/api/v1/users/me", headers=normal_user_token_headers)
    ).status_code == 200
    assert (
        await db.exec(select(OAuthIdentity.id).where(OAuthIdentity.id == identity_id))
    ).first() is None
    assert not (await db.exec(select(OIDCRoleGrant))).all()
    assert await db.get(UserRole, (user.id, role.id)) is not None


async def test_last_usable_login_cannot_be_unlinked(client, db, provider_network):
    _, params = await begin(client, provider_network)
    response = await exchange(client, handoff(await finish_callback(client, params)))
    headers = {"Authorization": "Bearer " + response.json()["access_token"]}
    listing = (await client.get(BASE + "/identities", headers=headers)).json()
    identity = listing["identities"][0]
    assert not identity["can_unlink"]
    assert (
        await client.delete(BASE + f"/identities/{identity['id']}", headers=headers)
    ).status_code == 409
    assert len((await db.exec(select(OAuthIdentity))).all()) == 1


async def test_disabled_password_and_provider_are_not_alternative_login_methods(
    client, db, provider_network, normal_user_token_headers
):
    params = await begin_link(client, provider_network, normal_user_token_headers)
    response, _ = await finish_link(client, params, normal_user_token_headers)
    identity_id = response.json()["id"]
    db.add(AppSettings(password_login_enabled=False))
    await db.commit()
    assert (
        await client.delete(
            BASE + f"/identities/{identity_id}", headers=normal_user_token_headers
        )
    ).status_code == 409
    assert not (
        await client.get(BASE + "/identities", headers=normal_user_token_headers)
    ).json()["identities"][0]["can_unlink"]


async def test_link_completion_expires_and_rejects_changed_provider(
    client, db, provider, provider_network, normal_user_token_headers
):
    params = await begin_link(client, provider_network, normal_user_token_headers)
    callback = await finish_callback(client, params)
    code = parse_qs(urlsplit(callback.headers["location"]).fragment)["oidc_link"][0]
    state = (
        await db.exec(select(OIDCAuthState).where(OIDCAuthState.state == code))
    ).one()
    state.used_at = datetime.now(UTC) - timedelta(minutes=2)
    await db.commit()
    response = await client.post(
        BASE + "/identities/link/complete",
        headers={**normal_user_token_headers, "Origin": "http://test"},
        json={"code": code},
    )
    assert response.status_code == 400
    assert not (await db.exec(select(OAuthIdentity))).all()
    params = await begin_link(client, provider_network, normal_user_token_headers)
    callback = await finish_callback(client, params)
    code = parse_qs(urlsplit(callback.headers["location"]).fragment)["oidc_link"][0]
    provider.client_id = "changed"
    await db.commit()
    response = await client.post(
        BASE + "/identities/link/complete",
        headers={**normal_user_token_headers, "Origin": "http://test"},
        json={"code": code},
    )
    assert response.status_code == 400


async def test_concurrent_unlinks_preserve_one_login_method(
    client, db, provider_network
):
    import asyncio

    _, params = await begin(client, provider_network)
    login = await exchange(client, handoff(await finish_callback(client, params)))
    headers = {"Authorization": "Bearer " + login.json()["access_token"]}
    first = (await db.exec(select(OAuthIdentity))).one()
    second = OAuthIdentity(
        user_id=first.user_id, issuer=ISSUER, subject="second-account"
    )
    db.add(second)
    await db.commit()
    responses = await asyncio.gather(
        *[
            client.delete(BASE + f"/identities/{identity_id}", headers=headers)
            for identity_id in (first.id, second.id)
        ]
    )
    assert sum(response.status_code == 200 for response in responses) == 1
    assert all(response.status_code in (200, 403, 409) for response in responses)
    assert len((await db.exec(select(OAuthIdentity))).all()) == 1
