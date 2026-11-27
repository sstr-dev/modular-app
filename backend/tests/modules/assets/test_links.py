import uuid

import pytest
from sqlmodel import select

from app.core.datetime import get_datetime_utc
from app.modules.agents.models import Agent
from app.modules.devices.models import Device
from app.modules.printers.models import Printer, PrintJob
from tests.modules.assets.test_assets import ALL, BASE, create, grant

pytestmark = pytest.mark.anyio
NOW = get_datetime_utc()


async def farm(db):
    printer = Printer(name="Voron", provider="moonraker", detected_model="Voron 2.4")
    other = Printer(name="Ender", provider="octoprint")
    station = Device(name="Scale station", firmware="1.2.0", last_ip="10.0.0.5")
    db.add_all([printer, other, station])
    await db.flush()
    agent = Agent(
        name="Farm Pi",
        agent_version="0.9",
        configuration={"instances": [{
            "id": str(uuid.uuid4()), "plugin": "moonraker",
            "config": {"printer_id": str(printer.id)},
        }]},
    )  # fmt: skip
    db.add(agent)
    db.add(
        PrintJob(
            printer_id=printer.id,
            state="completed",
            print_duration=7200,
            started_at=NOW,
            last_observed_at=NOW,
        )
    )
    db.add(
        PrintJob(
            printer_id=printer.id,
            state="completed",
            print_duration=1800,
            started_at=NOW,
            last_observed_at=NOW,
        )
    )
    await db.commit()
    return printer, other, station, agent


async def test_record_link_and_relate(client, db, superuser_token_headers):
    headers = superuser_token_headers
    printer, other, station, agent = await farm(db)
    kind = await create(client, headers, "/types", {"key": "p3d", "name": "3D printer"})

    found = (await client.get(f"{BASE}/links/candidates", headers=headers)).json()
    assert {(item["object_type"], item["name"]) for item in found["data"]} == {
        ("printer", "Voron"), ("printer", "Ender"), ("device", "Scale station"),
        ("agent", "Farm Pi"),
    }  # fmt: skip

    await create(client, headers, "/links/record",
                 {"object_type": "printer", "external_id": str(printer.id)}, 422)  # fmt: skip
    voron = await create(
        client, headers, "/links/record",
        {"object_type": "printer", "external_id": str(printer.id),
         "type_id": kind["id"]},
    )  # fmt: skip
    assert voron["target_name"] == "Voron" and voron["url"].endswith(str(printer.id))
    assert voron["details"]["print_hours"] == 2.5
    assert voron["details"]["print_jobs"] == 2
    asset = (await client.get(f"{BASE}/{voron['asset_id']}", headers=headers)).json()
    assert asset["status"] == "in_use"

    pi = await create(
        client, headers, "/links/record",
        {"object_type": "agent", "external_id": str(agent.id)},
    )  # fmt: skip
    assert pi["service_id"] and pi["details"]["version"] == "0.9"
    relations = (
        await client.get(
            f"{BASE}/relations", headers=headers, params={"item_id": voron["asset_id"]}
        )
    ).json()["data"]
    assert [(r["kind"], r["target"]["name"], r["required"], r["origin"])
            for r in relations] == [("depends_on", "Farm Pi", False, "internal")]  # fmt: skip

    # Duplicates, wrong targets, lookups
    await create(client, headers, "/links",
                 {"object_type": "printer", "external_id": str(printer.id),
                  "asset_id": voron["asset_id"]}, 409)  # fmt: skip
    await create(client, headers, "/links",
                 {"object_type": "printer", "external_id": str(other.id),
                  "service_id": pi["service_id"]}, 422)  # fmt: skip
    await create(client, headers, "/links",
                 {"object_type": "device", "external_id": str(uuid.uuid4()),
                  "asset_id": voron["asset_id"]}, 404)  # fmt: skip
    station_link = await create(
        client, headers, "/links",
        {"object_type": "device", "external_id": str(station.id),
         "asset_id": voron["asset_id"]},
    )  # fmt: skip
    assert station_link["details"]["address"] == "10.0.0.5"
    found = (
        await client.get(
            f"{BASE}/links/lookup",
            headers=headers,
            params={"object_type": "agent", "external_id": str(agent.id)},
        )
    ).json()
    assert found["service_id"] == pi["service_id"]
    none = await client.get(
        f"{BASE}/links/lookup",
        headers=headers,
        params={"object_type": "printer", "external_id": str(other.id)},
    )
    assert none.status_code == 200 and none.json() is None
    left = (await client.get(f"{BASE}/links/candidates", headers=headers)).json()
    assert [item["name"] for item in left["data"]] == ["Ender"]
    # One request for a whole list
    targets = (await client.get(f"{BASE}/links/targets", headers=headers,
                                params={"object_type": "agent"})).json()  # fmt: skip
    assert targets == [{"external_id": str(agent.id), "asset_id": None,
                        "service_id": pi["service_id"], "target_name": "Farm Pi"}]  # fmt: skip
    stations = (await client.get(f"{BASE}/links/targets", headers=headers,
                                 params={"object_type": "device"})).json()  # fmt: skip
    assert [(item["external_id"], item["target_name"]) for item in stations] == [
        (str(station.id), "Voron"),
    ]  # fmt: skip

    # A deleted printer stays visible with its last state, noted once
    await db.delete(await db.get(Printer, printer.id))
    await db.commit()
    for _ in range(2):
        listed = (
            await client.get(
                f"{BASE}/links", headers=headers,
                params={"asset_id": voron["asset_id"]},
            )
        ).json()  # fmt: skip
    gone = next(item for item in listed["data"] if item["object_type"] == "printer")
    assert gone["missing"] is True and gone["name"] == "Voron"
    events = (
        await client.get(f"{BASE}/{voron['asset_id']}/events", headers=headers)
    ).json()["data"]
    assert [e["note"] for e in events].count("Linked printer Voron was deleted") == 1

    response = await client.delete(f"{BASE}/links/{gone['id']}", headers=headers)
    assert response.status_code == 200


async def test_details_need_source_permission(
    client, db, normal_user_token_headers, superuser_token_headers
):
    printer, _, station, _ = await farm(db)
    await grant(db, *ALL)
    headers = normal_user_token_headers
    # Without printers:read nothing of the farm is offered
    found = (await client.get(f"{BASE}/links/candidates", headers=headers)).json()
    assert found["count"] == 0
    kind = await create(client, headers, "/types", {"key": "p3d", "name": "3D"})
    await create(
        client, headers, "/links/record",
        {"object_type": "printer", "external_id": str(printer.id),
         "type_id": kind["id"]}, 403,
    )  # fmt: skip
    # Linked by an admin: the asset user sees the link, not the details
    asset = await create(client, headers, "", {"name": "Voron", "type_id": kind["id"]})
    await create(
        client, superuser_token_headers, "/links",
        {"object_type": "device", "external_id": str(station.id),
         "asset_id": asset["id"]},
    )  # fmt: skip
    listed = (
        await client.get(f"{BASE}/links", headers=headers,
                         params={"asset_id": asset["id"]})
    ).json()  # fmt: skip
    assert listed["data"][0]["name"] == "Scale station"
    assert listed["data"][0]["details"] is None
    await grant_printers(db)
    found = (await client.get(f"{BASE}/links/candidates", headers=headers)).json()
    assert [item["object_type"] for item in found["data"]] == ["printer", "printer"]


async def grant_printers(db):
    from app.modules.rbac.models import Permission, UserPermission
    from app.modules.users.models import User

    user = (await db.exec(select(User).where(User.is_superuser == False))).one()  # noqa: E712
    permission = (
        await db.exec(select(Permission).where(Permission.key == "printers:read"))
    ).first()
    if permission is None:
        permission = Permission(key="printers:read", category="printers")
        db.add(permission)
        await db.flush()
    db.add(UserPermission(user_id=user.id, permission_id=permission.id))
    await db.commit()
