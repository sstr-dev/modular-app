"""NFC tag UID assignments to spools and profiles (local, Spoolman, FilaMan)."""

import copy

import pytest
from pydantic import SecretStr
from sqlmodel import select

from app.modules.audit.models import AuditLog
from app.modules.printers.inventory import filaman
from app.modules.printers.models import FilamentProfile, TagBinding
from tests.modules.printers.conftest import FakeServer
from tests.modules.printers.inventory_data import FILAMAN_SPOOL
from tests.modules.printers.test_nfc import INSTANCE, reader  # noqa: F401
from tests.modules.printers.test_nfc_agent import UID_MSB, FakeTag

pytestmark = pytest.mark.anyio
URL = "/api/v1/nfc/tags"
UID = "04A1B2C3D4E5F6"


async def _profile(client, headers, name="PLA Basic"):
    response = await client.post(
        "/api/v1/filament-profiles",
        headers=headers,
        json={"name": name, "material": "PLA"},
    )
    return response.json()


async def test_local_profile_assignment(
    client, superuser_token_headers, normal_user_token_headers, db, settings
):
    del settings
    headers = superuser_token_headers
    profile = await _profile(client, headers)
    empty = (await client.get(f"{URL}/04:a1:b2:c3:d4:e5:f6", headers=headers)).json()
    assert empty == {
        "uid": UID,
        "source": None,
        "spool": None,
        "profile_id": None,
        "error": None,
    }
    assigned = await client.put(
        f"{URL}/{UID}", headers=headers, json={"profile_id": profile["id"]}
    )
    assert assigned.status_code == 200, assigned.text
    assert assigned.json()["profile_id"] == profile["id"]
    assert assigned.json()["source"] == "local"
    assert (await db.get(TagBinding, UID)).profile_id is not None
    logs = (await db.exec(select(AuditLog))).all()
    assert logs[-1].action == "nfc.tag_assigned" and UID in logs[-1].message

    # Without FilaMan/Spoolman spools come from the local inventory.
    unknown = await client.put(f"{URL}/{UID}", headers=headers, json={"spool_id": 7})
    assert unknown.status_code == 404
    both = await client.put(
        f"{URL}/{UID}",
        headers=headers,
        json={"spool_id": 7, "profile_id": profile["id"]},
    )
    assert both.status_code == 422
    assert (await client.get(f"{URL}/xyz", headers=headers)).status_code == 422
    denied = await client.put(
        f"{URL}/{UID}",
        headers=normal_user_token_headers,
        json={"profile_id": profile["id"]},
    )
    assert denied.status_code == 403

    released = await client.delete(f"{URL}/{UID}", headers=headers)
    assert released.status_code == 204
    assert (await client.get(f"{URL}/{UID}", headers=headers)).json()["source"] is None


async def _local_profile(db) -> str:
    """Local profile next to an inventory (created directly: the API refuses)."""
    row = FilamentProfile(name="PLA Basic", material="PLA")
    db.add(row)
    await db.commit()
    return str(row.id)


async def test_spoolman_spools_are_assigned_locally(
    client, superuser_token_headers, db, fake
):
    headers = superuser_token_headers
    assigned = (
        await client.put(f"{URL}/{UID}", headers=headers, json={"spool_id": 7})
    ).json()
    assert assigned["source"] == "local" and assigned["spool"]["id"] == 7
    assert assigned["spool"]["vendor"] == "Prusament"
    row = await db.get(TagBinding, UID)
    assert (row.provider, row.spool_id) == ("spoolman", 7)
    missing = await client.put(f"{URL}/{UID}", headers=headers, json={"spool_id": 99})
    assert missing.status_code == 404
    # Moving the tag to a profile replaces the spool assignment.
    profile_id = await _local_profile(db)
    moved = (
        await client.put(
            f"{URL}/{UID}", headers=headers, json={"profile_id": profile_id}
        )
    ).json()
    assert moved["spool"] is None and moved["profile_id"] == profile_id
    await db.refresh(row)
    assert (row.spool_id, row.profile_id is not None) == (None, True)
    # Inventory outages are reported, not raised.
    await client.put(f"{URL}/{UID}", headers=headers, json={"spool_id": 7})
    fake.fail = True
    down = (await client.get(f"{URL}/{UID}", headers=headers)).json()
    assert down["spool"] is None and "unreachable" in down["error"]


class StatefulFilaman(FakeServer):
    """FilaMan spool 21 whose RFID slots change with PATCH."""

    def __init__(self, base: FakeServer):
        super().__init__(base.routes, "FilaMan")
        self.spool = copy.deepcopy(FILAMAN_SPOOL)
        self.spool.update(rfid_uid="E0:04:01:08:66:2F:6F:BC", rfid_uid_2=None)

    async def __call__(self, method, path, **kwargs):
        if method == "PATCH" and path == "/spools/21":
            self.calls.append((method, path, kwargs))
            self.spool.update(kwargs["json"])
            if not self.spool.get("rfid_uid") and self.spool.get("rfid_uid_2"):
                self.spool["rfid_uid"], self.spool["rfid_uid_2"] = (
                    self.spool["rfid_uid_2"],
                    None,
                )
            return self.spool
        if method == "GET" and path == "/spools/21":
            return self.spool
        if method == "GET" and path == "/spools":
            return {"page": 1, "page_size": 200, "total": 1, "items": [self.spool]}
        return await super().__call__(method, path, **kwargs)


async def test_filaman_spools_use_its_rfid_fields(
    client, superuser_token_headers, db, monkeypatch, fake_filaman, settings
):
    monkeypatch.setattr(settings, "FILAMAN_API_KEY", SecretStr("secret"))
    headers = superuser_token_headers
    server = StatefulFilaman(fake_filaman)
    monkeypatch.setattr(filaman, "request", server)
    # A FilaMan station stored the ISO 15693 UID with colons.
    station = (await client.get(f"{URL}/{UID_MSB}", headers=headers)).json()
    assert station["source"] == "inventory" and station["spool"]["id"] == 21
    assert station["spool"]["tag_uids"] == [UID_MSB]

    assigned = await client.put(f"{URL}/{UID}", headers=headers, json={"spool_id": 21})
    assert assigned.status_code == 200, assigned.text
    patch = [call for call in server.calls if call[0] == "PATCH"][-1]
    assert patch[2]["json"] == {"rfid_uid_2": UID}
    assert assigned.json()["source"] == "inventory"
    assert await db.get(TagBinding, UID) is None  # nothing stored locally
    full = await client.put(
        f"{URL}/04000000000001", headers=headers, json={"spool_id": 21}
    )
    assert full.status_code == 409 and "two tags" in full.json()["detail"]

    # Assigning the tag to a profile removes it from the FilaMan spool.
    profile_id = await _local_profile(db)
    moved = (
        await client.put(
            f"{URL}/{UID}", headers=headers, json={"profile_id": profile_id}
        )
    ).json()
    assert moved["source"] == "local" and moved["profile_id"] == profile_id
    assert UID not in filaman.to_spool(server.spool).tag_uids
    await client.delete(f"{URL}/{UID_MSB}", headers=headers)
    assert filaman.to_spool(server.spool).tag_uids == []


async def test_reader_shows_owner_of_id_tags(
    client,
    superuser_token_headers,
    reader,  # noqa: F811
    settings,
):
    del settings
    headers = superuser_token_headers
    profile = await _profile(client, headers)
    reader.tag = FakeTag(blocks=0)  # memory not readable: ID tag only
    reader.atr = "3B8F8001804F0CA000000306030001000000006A"
    await client.put(
        f"{URL}/{UID_MSB}", headers=headers, json={"profile_id": profile["id"]}
    )
    tag = (await client.post(f"/api/v1/nfc/{INSTANCE}/read", headers=headers)).json()
    assert tag["uid"] == UID_MSB and tag["memory_bytes"] == 0
    assert tag["owner"]["profile_id"] == profile["id"]
