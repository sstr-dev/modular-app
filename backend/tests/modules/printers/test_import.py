import pytest
from sqlmodel import select

from app.modules.printers.models import Printer
from app.modules.rbac.models import Permission, UserPermission
from app.modules.users.models import User

pytestmark = pytest.mark.anyio

CSV = """name;type;ip;api_key;group;model;notes;tools
MK4S_01;prusalink;192.168.1.100;key1;Prusa Farm;MK4S;bay 1;8
K1C-01;;http://10.0.0.5:7125;;Creality;K1C;;
Existing;moonraker;10.0.0.9;;;;;
;moonraker;10.0.0.10;;;;;
Bad;Not A Provider;10.0.0.11;;;;;
MK4S_01;prusalink;192.168.1.101;;;;;

"""


async def upload(client, headers, content, **params):
    return await client.post(
        "/api/v1/printers/import",
        headers=headers,
        params=params,
        files={"file": ("printers.csv", content.encode(), "text/csv")},
    )


async def test_csv_import_dry_run_and_create(
    client, superuser_token_headers, normal_user_token_headers, db
):
    db.add(Printer(name="existing", provider="moonraker"))
    await db.commit()
    assert (await upload(client, normal_user_token_headers, CSV)).status_code == 403

    preview = await upload(client, superuser_token_headers, CSV)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["dry_run"] is True and body["created"] == 0
    statuses = [(row["row"], row["name"], row["status"]) for row in body["rows"]]
    assert statuses == [
        (2, "MK4S_01", "ready"),
        (3, "K1C-01", "ready"),
        (4, "Existing", "exists"),
        (5, None, "invalid"),
        (6, "Bad", "invalid"),
        (7, "MK4S_01", "exists"),
    ]
    assert "provider" in body["rows"][4]["error"]
    assert (await db.exec(select(Printer))).all()[0].name == "existing"

    created = await upload(client, superuser_token_headers, CSV, dry_run=False)
    assert created.json()["created"] == 2
    db.expire_all()
    printers = {p.name: p for p in (await db.exec(select(Printer))).all()}
    prusa = printers["MK4S_01"]
    assert prusa.provider == "prusalink" and prusa.group == "Prusa Farm"
    assert prusa.provider_parms == {"url": "http://192.168.1.100", "api_key": "key1"}
    assert prusa.notes == "bay 1" and prusa.provider_variant is None
    assert prusa.tool_count == 8
    k1c = printers["K1C-01"]
    assert k1c.provider == "moonraker" and k1c.provider_variant == "default"
    assert k1c.provider_parms == {"url": "http://10.0.0.5:7125"}
    assert k1c.tool_count == 1

    # Re-import is idempotent: everything exists now.
    again = (await upload(client, superuser_token_headers, CSV, dry_run=False)).json()
    assert again["created"] == 0

    for content, message in (
        ("model,group\nx,y\n", "name"),
        ("", "header"),
    ):
        response = await upload(client, superuser_token_headers, content)
        assert response.status_code == 422 and message in response.json()["detail"]
    latin = await client.post(
        "/api/v1/printers/import",
        headers=superuser_token_headers,
        files={"file": ("p.csv", "name\nDrücker\n".encode("latin-1"), "text/csv")},
    )
    assert latin.status_code == 422


async def test_groups(client, normal_user_token_headers, db):
    user = (await db.exec(select(User).where(User.is_superuser == False))).one()  # noqa: E712
    permission = Permission(key="printers:read", category="printers")
    db.add(permission)
    await db.flush()
    db.add(UserPermission(user_id=user.id, permission_id=permission.id))
    db.add_all(
        [
            Printer(name="a", provider="moonraker", group="Lab"),
            Printer(name="b", provider="moonraker", group="Lab", is_active=False),
            Printer(name="c", provider="moonraker", group="Farm"),
            Printer(name="d", provider="moonraker"),
        ]
    )
    await db.commit()
    response = await client.get(
        "/api/v1/printer-dashboard/groups", headers=normal_user_token_headers
    )
    assert response.json() == [
        {"name": "Farm", "printers": 1, "active": 1},
        {"name": "Lab", "printers": 2, "active": 1},
    ]
