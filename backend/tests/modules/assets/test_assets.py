import pytest
from sqlmodel import select

from app.core.exceptions import DomainError
from app.modules.assets.fields import validate_values
from app.modules.assets.lifecycle import AssetStatus, allowed
from app.modules.rbac.models import Permission, UserPermission
from app.modules.users.models import User

pytestmark = pytest.mark.anyio
BASE = "/api/v1/assets"
ALL = ("assets:read", "assets:write", "assets:manage")

IOT_FIELDS = [
    {"key": "protocol", "label": "Protocol", "type": "select",
     "options": ["zigbee", "matter", "thread"], "required": True},
    {"key": "ieee", "label": "IEEE address", "type": "text"},
    {"key": "battery", "label": "Battery powered", "type": "bool"},
    {"key": "manual", "label": "Manual", "type": "url"},
]  # fmt: skip


async def grant(db, *keys):
    user = (await db.exec(select(User).where(User.is_superuser == False))).one()  # noqa: E712
    for key in keys:
        permission = Permission(key=key, category="assets")
        db.add(permission)
        await db.flush()
        db.add(UserPermission(user_id=user.id, permission_id=permission.id))
    await db.commit()


@pytest.fixture
async def headers(db, normal_user_token_headers):
    await grant(db, *ALL)
    return normal_user_token_headers


async def create(client, headers, path, body, status=201):
    response = await client.post(f"{BASE}{path}", headers=headers, json=body)
    assert response.status_code == status, response.text
    return response.json()


# Custom fields and lifecycle


def test_validate_values_checks_types_and_required():
    definitions = IOT_FIELDS
    assert validate_values(
        definitions, {"protocol": "zigbee", "ieee": "", "battery": False}
    ) == {"protocol": "zigbee", "battery": False}
    for values, message in (
        ({}, "Protocol: required"),
        ({"protocol": "wifi"}, "Protocol: not one of the options"),
        ({"protocol": "zigbee", "battery": "yes"}, "Battery powered: expected"),
        ({"protocol": "zigbee", "manual": "ftp://x"}, "Manual: expected an http"),
        ({"protocol": "zigbee", "colour": "red"}, "Unknown custom fields: colour"),
    ):
        with pytest.raises(DomainError) as error:
            validate_values(definitions, values)
        assert error.value.detail.startswith(message)


def test_lifecycle_transitions():
    assert allowed(AssetStatus.IN_STOCK, AssetStatus.IN_USE)
    assert allowed(AssetStatus.RETIRED, AssetStatus.DISPOSED)
    assert not allowed(AssetStatus.IN_USE, AssetStatus.DISPOSED)
    assert not allowed(AssetStatus.DISPOSED, AssetStatus.IN_STOCK)


# API


async def test_asset_flow_with_master_data(client, headers):
    iot = await create(
        client,
        headers,
        "/types",
        {"key": "iot", "name": "IoT device", "category": "iot",
         "field_definitions": IOT_FIELDS},
    )  # fmt: skip
    vendor = await create(
        client, headers, "/companies",
        {"name": "Acme", "roles": ["manufacturer", "supplier"],
         "support_email": "support@example.com"},
    )  # fmt: skip
    model = await create(
        client, headers, "/models",
        {"name": "Sensor 1", "type_id": iot["id"], "manufacturer_id": vendor["id"],
         "default_extra_fields": {"protocol": "zigbee"}},
    )  # fmt: skip
    assert model["manufacturer_name"] == "Acme"
    house = await create(
        client, headers, "/locations", {"name": "House", "kind": "building"}
    )
    room = await create(
        client, headers, "/locations",
        {"name": "Office", "kind": "room", "parent_id": house["id"]},
    )  # fmt: skip
    person = await create(client, headers, "/people", {"display_name": "Alex"})

    sensor = await create(
        client, headers, "",
        {"name": "Office sensor", "type_id": iot["id"], "model_id": model["id"],
         "asset_tag": "INV-1", "location_id": room["id"], "person_id": person["id"],
         "purchase_price": "19.99", "currency": "EUR",
         "extra_fields": {"protocol": "zigbee", "ieee": "00:11"}},
    )  # fmt: skip
    assert sensor["status"] == "in_stock"
    assert sensor["purchase_price"] == 19.99
    assert (sensor["type_name"], sensor["model_name"], sensor["manufacturer_name"]) == (
        "IoT device", "Sensor 1", "Acme",
    )  # fmt: skip
    assert (sensor["location_name"], sensor["person_name"]) == ("Office", "Alex")

    # Duplicate tag, wrong custom field, model of another type
    await create(
        client, headers, "",
        {"name": "Copy", "type_id": iot["id"], "asset_tag": "INV-1",
         "extra_fields": {"protocol": "matter"}}, 409,
    )  # fmt: skip
    error = await create(
        client, headers, "",
        {"name": "Bad", "type_id": iot["id"], "extra_fields": {"protocol": "wifi"}}, 422,
    )  # fmt: skip
    assert error["detail"] == "Protocol: not one of the options"
    other = await create(
        client, headers, "/types", {"key": "monitor", "name": "Monitor"}
    )
    await create(
        client, headers, "",
        {"name": "Screen", "type_id": other["id"], "model_id": model["id"]}, 422,
    )  # fmt: skip

    # Search and filters
    listing = (await client.get(BASE, headers=headers, params={"q": "inv-1"})).json()
    assert [item["id"] for item in listing["data"]] == [sensor["id"]]
    by_room = await client.get(
        BASE, headers=headers, params={"location_id": room["id"], "status": "in_stock"}
    )
    assert by_room.json()["count"] == 1

    # Update writes a history entry with old and new values
    update = {**{k: sensor[k] for k in ("name", "type_id", "model_id", "asset_tag",
              "location_id", "person_id", "currency", "extra_fields")},
              "purchase_price": "19.99", "location_id": house["id"]}  # fmt: skip
    response = await client.put(f"{BASE}/{sensor['id']}", headers=headers, json=update)
    assert response.status_code == 200, response.text
    assert response.json()["location_name"] == "House"

    # Lifecycle
    status = f"{BASE}/{sensor['id']}/status"
    response = await client.post(status, headers=headers, json={"status": "disposed"})
    assert response.status_code == 409
    response = await client.post(
        status, headers=headers, json={"status": "in_use", "note": "Installed"}
    )
    assert response.json()["status"] == "in_use"
    assert response.json()["in_service_date"] is not None
    await create(
        client, headers, f"/{sensor['id']}/events", {"note": "Battery changed"}
    )

    events = (await client.get(f"{BASE}/{sensor['id']}/events", headers=headers)).json()
    assert [event["kind"] for event in events["data"]] == [
        "note", "status", "updated", "created",
    ]  # fmt: skip
    assert events["data"][2]["changes"] == {"location_id": [room["id"], house["id"]]}
    assert events["data"][1]["note"] == "Installed"
    assert events["data"][0]["actor_name"]

    # Master data still in use cannot be deleted
    for path in (f"/types/{iot['id']}", f"/locations/{house['id']}",
                 f"/companies/{vendor['id']}", f"/people/{person['id']}"):  # fmt: skip
        response = await client.delete(f"{BASE}{path}", headers=headers)
        assert response.status_code == 409, path

    response = await client.delete(f"{BASE}/{sensor['id']}", headers=headers)
    assert response.status_code == 200
    response = await client.delete(f"{BASE}/people/{person['id']}", headers=headers)
    assert response.status_code == 200


async def test_trees_reject_cycles(client, headers):
    top = await create(client, headers, "/locations", {"name": "Site"})
    child = await create(
        client, headers, "/locations", {"name": "Rack", "parent_id": top["id"]}
    )
    response = await client.put(
        f"{BASE}/locations/{top['id']}",
        headers=headers,
        json={"name": "Site", "parent_id": child["id"]},
    )
    assert response.status_code == 422
    await create(
        client, headers, "/locations", {"name": "rack", "parent_id": top["id"]}, 409
    )

    kind = await create(client, headers, "/types", {"key": "server", "name": "Server"})
    rack = await create(client, headers, "", {"name": "Rack 1", "type_id": kind["id"]})
    host = await create(
        client,
        headers,
        "",
        {"name": "Host", "type_id": kind["id"], "parent_id": rack["id"]},
    )
    response = await client.put(
        f"{BASE}/{rack['id']}",
        headers=headers,
        json={"name": "Rack 1", "type_id": kind["id"], "parent_id": host["id"]},
    )
    assert response.status_code == 422
    children = (
        await client.get(BASE, headers=headers, params={"parent_id": rack["id"]})
    ).json()
    assert children["data"][0]["parent_name"] == "Rack 1"


async def test_field_sets_apply_to_companies(client, headers):
    response = await client.put(
        f"{BASE}/field-sets/company",
        headers=headers,
        json={"field_definitions": [{"key": "vat_id", "label": "VAT ID"}]},
    )
    assert response.status_code == 200, response.text
    await create(
        client,
        headers,
        "/companies",
        {"name": "Host", "extra_fields": {"iban": "x"}},
        422,
    )
    company = await create(
        client,
        headers,
        "/companies",
        {"name": "Host", "extra_fields": {"vat_id": "DE1"}},
    )
    assert company["extra_fields"] == {"vat_id": "DE1"}
    duplicate_keys = [{"key": "a", "label": "A"}, {"key": "a", "label": "B"}]
    response = await client.put(
        f"{BASE}/types/x", headers=headers, json={"key": "x", "name": "X"}
    )
    assert response.status_code == 422  # not a UUID
    await create(
        client, headers, "/types",
        {"key": "dup", "name": "Dup", "field_definitions": duplicate_keys}, 422,
    )  # fmt: skip


async def test_anonymous_access_is_rejected(client):
    for path in ("", "/locations", "/companies", "/people", "/types", "/models",
                 "/field-sets/company"):  # fmt: skip
        assert (await client.get(f"{BASE}{path}")).status_code == 401, path


async def test_permissions(client, db, normal_user_token_headers):
    headers = normal_user_token_headers
    assert (await client.get(BASE, headers=headers)).status_code == 403
    await grant(db, "assets:read", "assets:write")
    assert (await client.get(BASE, headers=headers)).status_code == 200
    # Types and deletions need assets:manage
    await create(client, headers, "/types", {"key": "pc", "name": "PC"}, 403)
    location = await create(client, headers, "/locations", {"name": "Lab"})
    response = await client.delete(
        f"{BASE}/locations/{location['id']}", headers=headers
    )
    assert response.status_code == 403


# Defaults


def test_field_defaults_are_checked_and_fill_empty_values():
    definitions = [
        {"key": "protocol", "label": "Protocol", "type": "select",
         "options": ["zigbee", "matter"], "required": True, "default": "zigbee"},
        {"key": "watts", "label": "Watts", "type": "number", "default": 5},
        {"key": "note", "label": "Note", "default": ""},
    ]  # fmt: skip
    # Required field with default: no error, default fills it
    assert validate_values(definitions, {}) == {"protocol": "zigbee", "watts": 5}
    # Given values win; fallback (model) wins over the field default
    assert validate_values(
        definitions, {"watts": 7}, {"protocol": "matter", "watts": 9}
    ) == {"protocol": "matter", "watts": 7}
    # An outdated fallback value is skipped instead of failing the save
    assert validate_values(definitions, {}, {"protocol": "thread"}) == {
        "protocol": "zigbee", "watts": 5,
    }  # fmt: skip


async def test_defaults_through_the_api(client, headers):
    bad = {"key": "x", "label": "X", "type": "select", "options": ["a"], "default": "b"}
    response = await client.post(
        f"{BASE}/types",
        headers=headers,
        json={"key": "bad", "name": "Bad", "field_definitions": [bad]},
    )
    assert response.status_code == 422
    assert "Default of X: not one of the options" in response.text

    kind = await create(
        client, headers, "/types",
        {"key": "sensor", "name": "Sensor", "field_definitions": [
            {"key": "protocol", "label": "Protocol", "type": "select",
             "options": ["zigbee", "matter"], "required": True, "default": "zigbee"},
            {"key": "battery", "label": "Battery", "type": "bool", "default": True},
        ]},
    )  # fmt: skip
    assert kind["field_definitions"][1]["default"] is True
    model = await create(
        client, headers, "/models",
        {"name": "M1", "type_id": kind["id"],
         "default_extra_fields": {"protocol": "matter"}},
    )  # fmt: skip
    # Model defaults are stored as given, without field defaults mixed in
    assert model["default_extra_fields"] == {"protocol": "matter"}

    plain = await create(client, headers, "", {"name": "A", "type_id": kind["id"]})
    assert plain["extra_fields"] == {"protocol": "zigbee", "battery": True}
    with_model = await create(
        client,
        headers,
        "",
        {"name": "B", "type_id": kind["id"], "model_id": model["id"]},
    )
    assert with_model["extra_fields"] == {"protocol": "matter", "battery": True}
    explicit = await create(
        client, headers, "",
        {"name": "C", "type_id": kind["id"], "model_id": model["id"],
         "extra_fields": {"protocol": "zigbee", "battery": False}},
    )  # fmt: skip
    assert explicit["extra_fields"] == {"protocol": "zigbee", "battery": False}

    # Field sets: defaults apply to companies too
    await client.put(
        f"{BASE}/field-sets/company",
        headers=headers,
        json={"field_definitions": [{"key": "tier", "label": "Tier", "default": "B"}]},
    )
    company = await create(client, headers, "/companies", {"name": "Default Corp"})
    assert company["extra_fields"] == {"tier": "B"}


async def test_manufacturer_own_or_from_model(client, headers):
    kind = await create(client, headers, "/types", {"key": "screen", "name": "Screen"})
    acme = await create(client, headers, "/companies", {"name": "Acme"})
    other = await create(client, headers, "/companies", {"name": "Other"})
    model = await create(
        client, headers, "/models",
        {"name": "S1", "type_id": kind["id"], "manufacturer_id": acme["id"]},
    )  # fmt: skip
    from_model = await create(
        client,
        headers,
        "",
        {"name": "A", "type_id": kind["id"], "model_id": model["id"]},
    )
    assert (from_model["manufacturer_id"], from_model["manufacturer_name"]) == (
        None, "Acme",
    )  # fmt: skip
    own = await create(
        client, headers, "",
        {"name": "B", "type_id": kind["id"], "manufacturer_id": other["id"]},
    )  # fmt: skip
    assert own["manufacturer_name"] == "Other"
    override = await create(
        client, headers, "",
        {"name": "C", "type_id": kind["id"], "model_id": model["id"],
         "manufacturer_id": other["id"]},
    )  # fmt: skip
    assert override["manufacturer_name"] == "Other"

    listing = await client.get(
        BASE, headers=headers, params={"manufacturer_id": acme["id"]}
    )
    assert [item["name"] for item in listing.json()["data"]] == ["A"]
    assert listing.json()["count"] == 1
    response = await client.delete(f"{BASE}/companies/{other['id']}", headers=headers)
    assert response.status_code == 409


async def test_linking_people_to_users_needs_manage(
    client, db, normal_user_token_headers
):
    headers = normal_user_token_headers
    await grant(db, "assets:read", "assets:write")
    me = (await client.get("/api/v1/users/me", headers=headers)).json()
    person = await create(client, headers, "/people", {"display_name": "Me"})
    response = await client.put(
        f"{BASE}/people/{person['id']}",
        headers=headers,
        json={"display_name": "Me", "user_id": me["id"]},
    )
    assert response.status_code == 403
    response = await client.get(f"{BASE}/people/user-candidates", headers=headers)
    assert response.status_code == 403

    await grant(db, "assets:manage")
    candidates = await client.get(
        f"{BASE}/people/user-candidates", headers=headers, params={"q": me["email"]}
    )
    assert [item["id"] for item in candidates.json()["data"]] == [me["id"]]
    everyone = await client.get(f"{BASE}/people/user-candidates", headers=headers)
    assert not any(
        item["email"].startswith("apikey-") for item in everyone.json()["data"]
    )
    assert candidates.json()["data"][0]["person_id"] is None
    response = await client.put(
        f"{BASE}/people/{person['id']}",
        headers=headers,
        json={"display_name": "Me", "user_id": me["id"]},
    )
    assert response.status_code == 200
    candidates = await client.get(
        f"{BASE}/people/user-candidates", headers=headers, params={"q": me["email"]}
    )
    assert candidates.json()["data"][0]["person_id"] == person["id"]
    await create(
        client, headers, "/people", {"display_name": "Twin", "user_id": me["id"]}, 409
    )


async def test_people_by_company(client, headers):
    acme = await create(client, headers, "/companies", {"name": "Acme"})
    await create(
        client, headers, "/people", {"display_name": "Ann", "company_id": acme["id"]}
    )
    await create(client, headers, "/people", {"display_name": "Bob"})
    listed = (
        await client.get(
            f"{BASE}/people", headers=headers, params={"company_id": acme["id"]}
        )
    ).json()
    assert [item["display_name"] for item in listed["data"]] == ["Ann"]
