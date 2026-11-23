from datetime import date, timedelta

import pytest
from sqlmodel import select

from app.core import domain_events
from app.core.datetime import get_datetime_utc
from app.modules.assets import reminders
from app.modules.assets.contracts import add_months
from app.modules.assets.models import ConsumableItem, SoftwareLicense
from app.modules.audit.models import AuditLog
from tests.modules.assets.test_assets import ALL, BASE, create, grant

pytestmark = pytest.mark.anyio


@pytest.fixture
async def headers(db, normal_user_token_headers, encryption_key):  # noqa: ARG001
    await grant(db, *ALL)
    return normal_user_token_headers


@pytest.fixture
def published(monkeypatch):
    events = []

    async def publish(_session, name, data, *_args, **_kwargs):
        events.append((name, data))

    monkeypatch.setattr(domain_events, "publish", publish)
    return events


async def basics(client, headers):
    kind = await create(client, headers, "/types", {"key": "pc", "name": "PC"})
    laptop = await create(
        client, headers, "", {"name": "Laptop", "type_id": kind["id"]}
    )
    alex = await create(client, headers, "/people", {"display_name": "Alex"})
    return laptop, alex


async def test_licenses(client, headers, db):
    laptop, alex = await basics(client, headers)
    product = await create(client, headers, "/products", {"name": "Office"})
    license_ = await create(
        client, headers, "/licenses",
        {"name": "Office 2 seats", "product_id": product["id"], "seats": 2,
         "license_key": "AAAA-BBBB", "cost": "99.90", "currency": "EUR"},
    )  # fmt: skip
    assert (license_["has_key"], license_["product_name"], license_["cost"]) == (
        True, "Office", 99.9,
    )  # fmt: skip
    assert "license_key" not in license_
    stored = await db.get(SoftwareLicense, __import__("uuid").UUID(license_["id"]))
    assert stored.license_key and "AAAA-BBBB" not in stored.license_key  # encrypted

    key = await client.get(f"{BASE}/licenses/{license_['id']}/key", headers=headers)
    assert key.json() == {"license_key": "AAAA-BBBB"}
    logs = (await db.exec(select(AuditLog.action))).all()
    assert "assets.license.key_read" in logs
    assert all(
        "AAAA" not in (entry.message or "")
        for entry in (await db.exec(select(AuditLog))).all()
    )

    seats = f"{BASE}/licenses/{license_['id']}/assignments"
    await create(client, headers, seats.removeprefix(BASE), {"asset_id": laptop["id"]})
    await create(
        client, headers, seats.removeprefix(BASE), {"asset_id": laptop["id"]}, 409
    )
    await create(client, headers, seats.removeprefix(BASE), {"person_id": alex["id"]})
    other = await create(client, headers, "/people", {"display_name": "Bo"})
    response = await create(
        client, headers, seats.removeprefix(BASE), {"person_id": other["id"]}, 409
    )
    assert response["detail"] == "All 2 seats are in use"
    await create(client, headers, seats.removeprefix(BASE), {}, 422)

    mine = (await client.get(f"{BASE}/licenses", headers=headers,
                             params={"asset_id": laptop["id"]})).json()  # fmt: skip
    assert [item["used_seats"] for item in mine["data"]] == [2]

    # Keep the key when omitted, remove it with ""
    body = {"name": "Office 2 seats", "seats": 2}
    response = await client.put(
        f"{BASE}/licenses/{license_['id']}", headers=headers, json=body
    )
    assert response.json()["has_key"] is True
    response = await client.put(
        f"{BASE}/licenses/{license_['id']}",
        headers=headers,
        json={**body, "remove_key": True},
    )
    assert response.json()["has_key"] is False

    response = await client.delete(f"{BASE}/products/{product['id']}", headers=headers)
    assert response.status_code == 200  # license was unlinked by the update above
    # Documents attach to licenses too
    doc = await client.post(
        f"{BASE}/attachments/license/{license_['id']}/documents",
        headers=headers,
        data={"url": "https://example.com/eula", "title": "EULA"},
    )
    assert doc.status_code == 201, doc.text
    # Images only for assets and models
    response = await client.get(
        f"{BASE}/attachments/license/{license_['id']}/images", headers=headers
    )
    assert response.status_code == 422


@pytest.mark.usefixtures("encryption_key")
async def test_key_needs_manage(client, db, normal_user_token_headers):
    headers = normal_user_token_headers
    await grant(db, "assets:read", "assets:write")
    license_ = await create(
        client, headers, "/licenses", {"name": "Tool", "license_key": "SECRET"}
    )
    response = await client.get(
        f"{BASE}/licenses/{license_['id']}/key", headers=headers
    )
    assert response.status_code == 403


async def test_consumables(client, headers, db, published):
    laptop, alex = await basics(client, headers)
    store = await create(client, headers, "/locations", {"name": "Store"})
    office = await create(client, headers, "/locations", {"name": "Office"})
    toner = await create(
        client, headers, "/consumables",
        {"name": "Toner 59A", "category": "toner", "min_stock": 5, "unit": "pcs"},
    )  # fmt: skip
    moves = f"/consumables/{toner['id']}/movements"
    item = await create(
        client,
        headers,
        moves,
        {"kind": "receipt", "location_id": store["id"], "quantity": 10},
    )
    assert (item["total"], item["low"]) == (10, False)
    item = await create(
        client, headers, moves,
        {"kind": "transfer", "location_id": store["id"], "to_location_id": office["id"],
         "quantity": 3},
    )  # fmt: skip
    assert {s["location_name"]: s["quantity"] for s in item["stock"]} == {
        "Office": 3, "Store": 7,
    }  # fmt: skip
    response = await create(
        client, headers, moves,
        {"kind": "issue", "location_id": office["id"], "quantity": 4}, 409,
    )  # fmt: skip
    assert response["detail"] == "Only 3 pcs in stock at this location"
    item = await create(
        client, headers, moves,
        {"kind": "issue", "location_id": store["id"], "quantity": 6,
         "person_id": alex["id"], "asset_id": laptop["id"]},
    )  # fmt: skip
    assert (item["total"], item["low"]) == (4, True)
    assert [name for name, _ in published] == ["assets.consumable_low"]
    assert published[0][1].detail == "4 pcs left (minimum 5)"
    # Only once while low; reset after recovery
    await create(
        client,
        headers,
        moves,
        {"kind": "issue", "location_id": store["id"], "quantity": 1},
    )
    assert len(published) == 1
    item = await create(
        client,
        headers,
        moves,
        {"kind": "adjust", "location_id": store["id"], "quantity": 20},
    )
    assert item["total"] == 23
    row = await db.get(ConsumableItem, __import__("uuid").UUID(toner["id"]))
    await db.refresh(row)
    assert row.low_notified is False

    low = (
        await client.get(f"{BASE}/consumables", headers=headers, params={"low": True})
    ).json()
    assert low["count"] == 0
    history = (await client.get(f"{BASE}{moves}", headers=headers)).json()
    assert [entry["kind"] for entry in history["data"]] == [
        "adjust", "issue", "issue", "transfer", "receipt",
    ]  # fmt: skip
    assert history["data"][2]["person_name"] == "Alex"
    categories = (
        await client.get(f"{BASE}/consumables/categories", headers=headers)
    ).json()
    assert categories == ["toner"]
    response = await client.delete(f"{BASE}/locations/{store['id']}", headers=headers)
    assert response.status_code == 409


async def test_contracts(client, headers):
    laptop, _ = await basics(client, headers)
    host = await create(client, headers, "/companies", {"name": "Host"})
    today = get_datetime_utc().date()
    contract = await create(
        client, headers, "/contracts",
        {"name": "Root server", "kind": "hosting", "company_id": host["id"],
         "start_date": (today - timedelta(days=400)).isoformat(),
         "end_date": (today - timedelta(days=40)).isoformat(),
         "notice_period_days": 30, "auto_renew": True, "renewal_months": 1},
    )  # fmt: skip
    current = date.fromisoformat(contract["current_end_date"])
    assert today <= current <= add_months(today, 1)
    assert contract["notice_date"] == (current - timedelta(days=30)).isoformat()

    items = f"/contracts/{contract['id']}/items"
    await create(client, headers, items,
                 {"name": "Server", "unit_price": "49", "asset_id": laptop["id"]})  # fmt: skip
    await create(client, headers, items,
                 {"name": "IPv4", "kind": "ip", "quantity": "3", "unit_price": "1.7"})  # fmt: skip
    await create(client, headers, items,
                 {"name": "Backup", "billing_period": "yearly", "unit_price": "120"})  # fmt: skip
    await create(client, headers, items,
                 {"name": "Setup", "billing_period": "once", "unit_price": "39"})  # fmt: skip
    result = await create(
        client, headers, items,
        {"name": "Old option", "unit_price": "10",
         "end_date": (today - timedelta(days=1)).isoformat()},
    )  # fmt: skip
    assert result["monthly_cost"] == 49 + 5.1 + 10
    assert result["yearly_cost"] == round((49 + 5.1 + 10) * 12, 2)
    assert result["one_time_cost"] == 39
    active = {item["name"]: item["active"] for item in result["items"]}
    assert active["Old option"] is False and active["Server"] is True

    covering = (await client.get(f"{BASE}/contracts", headers=headers,
                                 params={"asset_id": laptop["id"]})).json()  # fmt: skip
    assert covering["count"] == 1
    response = await client.delete(f"{BASE}/companies/{host['id']}", headers=headers)
    assert response.status_code == 409


async def test_reminders(client, headers, db, published):
    kind = await create(client, headers, "/types", {"key": "pc", "name": "PC"})
    today = get_datetime_utc().date()
    soon = (today + timedelta(days=10)).isoformat()
    await create(client, headers, "", {"name": "Old PC", "type_id": kind["id"],
                                       "warranty_end_date": soon})  # fmt: skip
    await create(client, headers, "/licenses", {"name": "IDE", "expires_date": soon})
    await create(
        client, headers, "/contracts",
        {"name": "Support", "end_date": (today + timedelta(days=40)).isoformat(),
         "notice_period_days": 30},
    )  # fmt: skip
    await create(
        client, headers, "/licenses",
        {"name": "Later", "expires_date": (today + timedelta(days=90)).isoformat()},
    )  # fmt: skip
    assert await reminders.sweep(db, today) == 3
    assert sorted(name for name, _ in published) == [
        "assets.contract_notice_due", "assets.license_expiring", "assets.warranty_ending",
    ]  # fmt: skip
    assert await reminders.sweep(db, today) == 0  # once per deadline
    # The contract ends inside the window later
    assert await reminders.sweep(db, today + timedelta(days=15)) == 1
    assert published[-1][0] == "assets.contract_ending"
