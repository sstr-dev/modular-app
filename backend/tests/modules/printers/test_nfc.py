"""NFC API: readers on agents, reading tags, writing profiles (agent simulated)."""

import uuid
from contextlib import asynccontextmanager

import pytest
from sqlmodel import select

from agent.modules.nfc import TagIO, parse_write, write_blocks
from app.core.datetime import get_datetime_utc
from app.modules.agents.models import Agent
from app.modules.audit.models import AuditLog
from app.modules.printers.nfc import openprinttag as opt
from app.modules.printers.nfc import readers as nfc
from tests.modules.printers.test_nfc_agent import UID_MSB, FakeTag

pytestmark = pytest.mark.anyio
INSTANCE = uuid.UUID("11111111-2222-3333-4444-555555555555")


class FakeAgent:
    def __init__(self):
        self.tag: FakeTag | None = FakeTag()
        self.atr: str | None = None
        self.calls: list[str] = []

    async def __call__(self, agent, device_id, topic, payload, *args, **kwargs):
        assert device_id == INSTANCE
        self.calls.append(topic)
        if self.tag is None:
            return {"error": "No tag on the reader"}
        io = TagIO(self.tag.transmit, 4)
        if topic == "nfc.read":
            memory = io.read(256).hex()
            return {"uid": io.uid(), "memory": memory, "reader": "CL", "atr": self.atr}
        data, start, expect = parse_write(payload, 4)
        return write_blocks(io, data, start, expect)


@pytest.fixture
async def reader(db, monkeypatch, settings):
    del settings
    agent = Agent(
        name="Workstation",
        session_id=uuid.uuid4(),
        config_revision=2,
        applied_revision=2,
        configuration={
            "instances": [
                {
                    "id": str(INSTANCE),
                    "name": "Omnikey",
                    "plugin": "nfc",
                    "allowed_actions": ["nfc.read", "nfc.write"],
                }
            ]
        },
        capabilities={"nfc": ["nfc.info", "nfc.read", "nfc.write"]},
    )
    db.add(agent)
    await db.commit()
    session_id = str(agent.session_id)

    class Store:
        async def presence(self, ids):
            return [
                {"at": get_datetime_utc().isoformat(), "session_id": session_id}
            ] * len(ids)

    @asynccontextmanager
    async def store():
        yield Store()

    fake = FakeAgent()
    monkeypatch.setattr(nfc, "communication_store", store)
    monkeypatch.setattr(nfc, "agent_call", fake)
    return fake


async def test_readers_read_and_write(client, superuser_token_headers, db, reader):
    headers = superuser_token_headers
    [listed] = (await client.get("/api/v1/nfc/readers", headers=headers)).json()
    assert listed["instance_id"] == str(INSTANCE) and listed["online"]
    assert listed["can_read"] and listed["can_write"] and listed["problem"] is None

    blank = (await client.post(f"/api/v1/nfc/{INSTANCE}/read", headers=headers)).json()
    assert blank["blank"] and blank["uid"] == UID_MSB
    assert (blank["memory_bytes"], blank["capacity"]) == (320, 312)

    profile = (
        await client.post(
            "/api/v1/filament-profiles",
            headers=headers,
            json={
                "name": "PLA Prusa Galaxy Black",
                "manufacturer": "Prusament",
                "material": "PLA",
            },
        )
    ).json()
    body = {"profile_id": profile["id"], "expect_uid": UID_MSB}
    written = await client.post(
        f"/api/v1/nfc/{INSTANCE}/write", headers=headers, json=body
    )
    assert written.status_code == 200, written.text
    result = written.json()
    assert result["reading"]["profile_id"] == profile["id"]
    assert result["reading"]["main"]["brand_name"] == "Prusament"
    # 312-byte image = 78 blocks; zero blocks already matched.
    assert 0 < len(result["written_blocks"]) <= 78
    assert opt.decode(bytes(reader.tag.memory)).main.values["material_type"] == "PLA"
    assert (await db.exec(select(AuditLog))).all()[-1].action == ("nfc.tag_written")

    # Existing data needs confirmation; a different tag is refused.
    again = await client.post(
        f"/api/v1/nfc/{INSTANCE}/write", headers=headers, json=body
    )
    assert again.status_code == 409 and "overwrite" in again.json()["detail"]
    other = await client.post(
        f"/api/v1/nfc/{INSTANCE}/write",
        headers=headers,
        json={**body, "expect_uid": "E004010800000000", "overwrite": True},
    )
    assert other.status_code == 409 and "different tag" in other.json()["detail"]
    rewrite = await client.post(
        f"/api/v1/nfc/{INSTANCE}/write",
        headers=headers,
        json={**body, "overwrite": True},
    )
    assert rewrite.json()["written_blocks"] == []  # unchanged content

    reader.tag = None
    missing = await client.post(f"/api/v1/nfc/{INSTANCE}/read", headers=headers)
    assert (
        missing.status_code == 409
        and missing.json()["detail"] == "No tag on the reader"
    )


async def test_small_tags_and_permissions(
    client, superuser_token_headers, normal_user_token_headers, reader
):
    reader.tag = FakeTag(blocks=8)  # ICODE SLIX-L: 32 bytes
    profile = (
        await client.post(
            "/api/v1/filament-profiles",
            headers=superuser_token_headers,
            json={"name": "x", "material": "PLA"},
        )
    ).json()
    small = await client.post(
        f"/api/v1/nfc/{INSTANCE}/write",
        headers=superuser_token_headers,
        json={"profile_id": profile["id"]},
    )
    assert small.status_code == 422 and "SLIX2" in small.json()["detail"]
    reader.tag.memory[:4] = b"\x03\x00\xfe\x00"  # foreign data
    foreign = (
        await client.post(
            f"/api/v1/nfc/{INSTANCE}/read", headers=superuser_token_headers
        )
    ).json()
    assert not foreign["blank"] and foreign["format_error"]
    denied = await client.post(
        f"/api/v1/nfc/{INSTANCE}/write",
        headers=normal_user_token_headers,
        json={"profile_id": profile["id"]},
    )
    assert denied.status_code == 403
    unknown = await client.post(
        f"/api/v1/nfc/{uuid.uuid4()}/read", headers=superuser_token_headers
    )
    assert unknown.status_code == 404


async def test_reader_problems(client, superuser_token_headers, db, reader):
    del reader
    agent = (await db.exec(select(Agent))).one()
    agent.capabilities = {}
    db.add(agent)
    await db.commit()
    [listed] = (
        await client.get("/api/v1/nfc/readers", headers=superuser_token_headers)
    ).json()
    assert not listed["can_read"] and "Update the agent" in listed["problem"]
    blocked = await client.post(
        f"/api/v1/nfc/{INSTANCE}/read", headers=superuser_token_headers
    )
    assert blocked.status_code == 409
