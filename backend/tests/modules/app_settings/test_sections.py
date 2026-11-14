import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr
from sqlmodel import select

from app.core import encryption
from app.core.config import EncryptionSettings
from app.modules.app_settings import sections
from app.modules.app_settings.models import ModuleSetting
from app.modules.audit.models import AuditLog
from app.modules.notifications import config as notification_config
from app.modules.printers.config import get_settings as printer_settings
from app.modules.printers.power import home_assistant
from app.modules.printers.settings import home_assistant_config

URL = "/api/v1/app-settings/sections"


@pytest.fixture
def encryption_key(monkeypatch):
    settings = EncryptionSettings(
        _env_file=None, DB_ENC_KEY=Fernet.generate_key().decode("ascii")
    )
    monkeypatch.setattr(encryption, "get_encryption_settings", lambda: settings)
    monkeypatch.setattr(sections, "get_encryption_settings", lambda: settings)


@pytest.fixture
def no_encryption_key(monkeypatch):
    settings = EncryptionSettings(_env_file=None, DB_ENC_KEY=None)
    monkeypatch.setattr(encryption, "get_encryption_settings", lambda: settings)
    monkeypatch.setattr(sections, "get_encryption_settings", lambda: settings)


@pytest.fixture
def no_ha_env(monkeypatch):
    """Ignore integrations configured in a local .env."""
    current = printer_settings()
    for name in (
        "HOMEASSISTANT_URL",
        "HOMEASSISTANT_TOKEN",
        "SPOOLMAN_URL",
        "FILAMAN_URL",
        "FILAMAN_API_KEY",
        "SPOOL_INVENTORY",
    ):
        monkeypatch.setattr(current, name, None)
    return current


def by_key(body):
    return {section["key"]: section for section in body}


def fields(section):
    return {field["name"]: field for field in section["fields"]}


@pytest.mark.usefixtures("encryption_key", "no_ha_env")
async def test_sections_store_values_and_encrypted_secrets(
    client, superuser_token_headers, normal_user_token_headers, db
):
    assert (await client.get(URL, headers=normal_user_token_headers)).status_code == 403
    response = await client.get(URL, headers=superuser_token_headers)
    assert response.status_code == 200
    listed = by_key(response.json())
    assert list(listed) == ["notifications", "inventory", "homeassistant"]
    ha = fields(listed["homeassistant"])
    assert ha["url"] == {
        "name": "url",
        "label": "URL",
        "kind": "url",
        "description": "e.g. http://homeassistant:8123",
        "nullable": True,
        "options": None,
        "minimum": None,
        "maximum": None,
        "value": None,
        "is_set": False,
        "source": "default",
        "env_name": "HOMEASSISTANT_URL",
        "group": None,
        "suggestions": None,
    }
    assert ha["token"]["kind"] == "secret"
    assert ha["timeout_seconds"]["maximum"] == 120
    assert listed["homeassistant"]["encryption_available"] is True
    assert listed["homeassistant"]["testable"] is True
    inventory = fields(listed["inventory"])
    assert [inventory[name]["group"] for name in ("provider", "spoolman_url")] == [
        "General",
        "Spoolman",
    ]
    provider = inventory["provider"]
    assert provider["kind"] == "select"
    assert provider["options"] == [
        {"value": "spoolman", "label": "Spoolman"},
        {"value": "filaman", "label": "FilaMan"},
    ]

    # A URL without a token is rejected, as in the environment.
    missing = await client.put(
        f"{URL}/homeassistant",
        headers=superuser_token_headers,
        json={"values": {"url": "http://ha:8123/"}},
    )
    assert missing.status_code == 422
    assert "access token" in missing.json()["detail"]
    invalid = await client.put(
        f"{URL}/homeassistant",
        headers=superuser_token_headers,
        json={"values": {"url": "ha:8123", "timeout_seconds": 500}},
    )
    assert invalid.status_code == 422
    assert "url" in invalid.json()["detail"]
    assert "timeout_seconds" in invalid.json()["detail"]

    saved = await client.put(
        f"{URL}/homeassistant",
        headers=superuser_token_headers,
        json={
            "values": {"url": "http://ha:8123/", "timeout_seconds": 5},
            "secrets": {"token": "long-lived"},
        },
    )
    assert saved.status_code == 200
    ha = fields(saved.json())
    assert ha["url"]["value"] == "http://ha:8123"
    assert ha["url"]["source"] == "db"
    assert ha["token"] == {**ha["token"], "value": None, "is_set": True, "source": "db"}
    assert saved.json()["updated_by"] is not None
    assert "long-lived" not in saved.text

    row = await db.get(ModuleSetting, "homeassistant")
    assert row.values == {"url": "http://ha:8123", "timeout_seconds": 5.0}
    assert row.secrets["token"] != "long-lived"
    assert encryption.decrypt_db_secret(row.secrets["token"]) == "long-lived"
    log = (
        await db.exec(
            select(AuditLog).where(AuditLog.action == "module_settings.updated")
        )
    ).one()
    assert log.message == "Home Assistant settings updated: timeout_seconds, token, url"

    # Consumers see the saved values; omitting a secret keeps it.
    config = await home_assistant_config()
    assert config.url == "http://ha:8123"
    assert config.token == SecretStr("long-lived")
    ha_client = await home_assistant.client()
    assert ha_client.base == "http://ha:8123"
    assert ha_client.timeout == 5
    kept = await client.put(
        f"{URL}/homeassistant",
        headers=superuser_token_headers,
        json={"values": {"url": "http://ha2:8123"}},
    )
    assert fields(kept.json())["token"]["is_set"] is True
    assert fields(kept.json())["timeout_seconds"]["source"] == "default"

    # Clearing the secret while the URL stays set violates the check.
    cleared = await client.put(
        f"{URL}/homeassistant",
        headers=superuser_token_headers,
        json={"values": {"url": "http://ha2:8123"}, "secrets": {"token": None}},
    )
    assert cleared.status_code == 422
    cleared = await client.put(
        f"{URL}/homeassistant",
        headers=superuser_token_headers,
        json={"values": {}, "secrets": {"token": ""}},
    )
    assert cleared.status_code == 200
    assert fields(cleared.json())["token"]["is_set"] is False
    assert await home_assistant.client() is None

    unknown = await client.put(
        f"{URL}/homeassistant",
        headers=superuser_token_headers,
        json={"values": {"nope": 1}},
    )
    assert unknown.status_code == 422
    secret_as_value = await client.put(
        f"{URL}/homeassistant",
        headers=superuser_token_headers,
        json={"values": {"token": "x"}},
    )
    assert secret_as_value.status_code == 422
    assert (
        await client.put(
            f"{URL}/missing", headers=superuser_token_headers, json={"values": {}}
        )
    ).status_code == 404


@pytest.mark.usefixtures("encryption_key", "no_ha_env")
async def test_environment_takes_precedence(
    client, superuser_token_headers, monkeypatch
):
    env = printer_settings()
    monkeypatch.setattr(env, "HOMEASSISTANT_URL", "http://env-ha:8123")
    monkeypatch.setattr(env, "HOMEASSISTANT_TOKEN", SecretStr("env-token"))
    listed = by_key((await client.get(URL, headers=superuser_token_headers)).json())
    ha = fields(listed["homeassistant"])
    assert ha["url"]["source"] == "env"
    assert ha["url"]["value"] == "http://env-ha:8123"
    assert ha["token"]["source"] == "env"
    assert ha["token"]["is_set"] is True
    assert ha["timeout_seconds"]["source"] == "default"

    locked = await client.put(
        f"{URL}/homeassistant",
        headers=superuser_token_headers,
        json={"values": {"url": "http://db:8123"}},
    )
    assert locked.status_code == 422
    assert "HOMEASSISTANT_URL" in locked.json()["detail"]
    # Other fields stay editable.
    saved = await client.put(
        f"{URL}/homeassistant",
        headers=superuser_token_headers,
        json={"values": {"timeout_seconds": 3}},
    )
    assert saved.status_code == 200
    config = await home_assistant_config()
    assert (config.url, config.timeout_seconds) == ("http://env-ha:8123", 3)
    assert config.token == SecretStr("env-token")

    mail = fields(listed["notifications"])
    # conftest sets the sender in the environment.
    assert mail["from_email"]["source"] == "env"
    assert mail["smtp_password"]["kind"] == "secret"


@pytest.mark.usefixtures("no_encryption_key", "no_ha_env")
async def test_secrets_need_the_encryption_key(client, superuser_token_headers):
    listed = by_key((await client.get(URL, headers=superuser_token_headers)).json())
    assert listed["homeassistant"]["encryption_available"] is False
    response = await client.put(
        f"{URL}/homeassistant",
        headers=superuser_token_headers,
        json={"values": {"url": "http://ha:8123"}, "secrets": {"token": "t"}},
    )
    assert response.status_code == 409
    assert "DB_ENC_KEY" in response.json()["detail"]
    # Plain values still save.
    saved = await client.put(
        f"{URL}/inventory",
        headers=superuser_token_headers,
        json={"values": {"spoolman_url": "http://spoolman:7912"}},
    )
    assert saved.status_code == 200


@pytest.mark.usefixtures("encryption_key", "no_ha_env")
async def test_connection_test(client, superuser_token_headers, monkeypatch):
    response = await client.post(
        f"{URL}/homeassistant/test", headers=superuser_token_headers
    )
    assert response.json() == {
        "ok": False,
        "message": "Home Assistant is not configured",
    }
    await client.put(
        f"{URL}/homeassistant",
        headers=superuser_token_headers,
        json={"values": {"url": "http://ha:8123"}, "secrets": {"token": "t"}},
    )
    seen = []

    async def fake_request(_label, _method, url, **kwargs):
        seen.append((url, kwargs["headers"]))
        return {"version": "2026.11.1"}

    monkeypatch.setattr(home_assistant, "request_json", fake_request)
    response = await client.post(
        f"{URL}/homeassistant/test", headers=superuser_token_headers
    )
    assert response.json() == {
        "ok": True,
        "message": "Connected to Home Assistant 2026.11.1",
    }
    assert seen == [("http://ha:8123/api/config", {"Authorization": "Bearer t"})]

    mail = await client.post(
        f"{URL}/notifications/test", headers=superuser_token_headers
    )
    assert mail.json() == {
        "ok": False,
        "message": "Select a channel or configure email delivery",
    }


@pytest.mark.usefixtures("encryption_key")
async def test_mail_settings_from_the_database(
    client, superuser_token_headers, monkeypatch
):
    from app.modules.notifications import service
    from app.modules.notifications.settings import mail_config

    env = notification_config.get_settings()
    monkeypatch.setattr(env, "EMAILS_FROM_EMAIL", None)
    both = await client.put(
        f"{URL}/notifications",
        headers=superuser_token_headers,
        json={"values": {"smtp_host": "smtp", "smtp_tls": True, "smtp_ssl": True}},
    )
    assert both.status_code == 422
    saved = await client.put(
        f"{URL}/notifications",
        headers=superuser_token_headers,
        json={
            "values": {"smtp_host": "smtp.example.com", "from_email": "farm@x.org"},
            "secrets": {"smtp_password": "pw"},
        },
    )
    assert saved.status_code == 200
    config = await mail_config()
    assert config.enabled
    assert config.smtp_password == SecretStr("pw")

    sent = []
    monkeypatch.setattr(service, "send_email", lambda **kwargs: sent.append(kwargs))
    response = await client.post(
        f"{URL}/notifications/test", headers=superuser_token_headers
    )
    assert response.json()["ok"] is True
    assert sent[0]["config"].smtp_host == "smtp.example.com"


@pytest.mark.usefixtures("encryption_key", "no_ha_env")
async def test_home_assistant_notify_suggestions(
    client, superuser_token_headers, monkeypatch
):
    async def targets():
        body = (await client.get(URL, headers=superuser_token_headers)).json()
        return fields(by_key(body)["notifications"])["homeassistant_targets"]

    # Without Home Assistant there is nothing to pick from.
    assert (await targets())["suggestions"] is None
    await client.put(
        f"{URL}/homeassistant",
        headers=superuser_token_headers,
        json={"values": {"url": "http://ha:8123"}, "secrets": {"token": "t"}},
    )

    async def fake_request(_label, _method, url, **_kwargs):
        assert url == "http://ha:8123/api/services"
        return [
            {"domain": "light", "services": {"turn_on": {}}},
            {
                "domain": "notify",
                "services": {
                    "mobile_app_pixel": {},
                    "notify": {},
                    "send_message": {},
                    "alexa_media": {},
                },
            },
        ]

    monkeypatch.setattr(home_assistant, "request_json", fake_request)
    assert [item["value"] for item in (await targets())["suggestions"]] == [
        "alexa_media",
        "mobile_app_pixel",
    ]

    async def unreachable(*_args, **_kwargs):
        raise OSError("down")

    monkeypatch.setattr(home_assistant, "request_json", unreachable)
    assert (await targets())["suggestions"] is None
