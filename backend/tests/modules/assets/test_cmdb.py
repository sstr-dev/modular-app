import pytest

from tests.modules.assets.test_assets import ALL, BASE, create, grant

pytestmark = pytest.mark.anyio


@pytest.fixture
async def headers(db, normal_user_token_headers):
    await grant(db, *ALL)
    return normal_user_token_headers


async def service(client, headers, key, **values):
    return await create(
        client, headers, "/services", {"key": key, "name": key.title(), **values}
    )


def relate(kind, source, target, **values):
    def end(prefix, item):
        kind_ = "service" if "environment" in item else "asset"
        return {f"{prefix}_{kind_}_id": item["id"]}

    return {"kind": kind, **end("source", source), **end("target", target), **values}


async def test_services(client, headers):
    redis = await service(
        client, headers, "redis",
        kind="technical", deployment="container", container_image="redis:7",
        container_name="redis", url="https://redis.example.com",
    )  # fmt: skip
    assert (redis["container_image"], redis["environment"]) == ("redis:7", "prod")
    await create(client, headers, "/services", {"key": "redis", "name": "R"}, 409)
    await service(client, headers, "redis", environment="test")
    other = await service(client, headers, "cache", container_image="redis:7")
    assert other["container_image"] is None  # only for containers
    for body in (
        {"key": "Bad Key", "name": "x"},
        {"key": "x", "name": "x", "url": "ftp://example.com"},
    ):
        await create(client, headers, "/services", body, 422)
    listed = (
        await client.get(
            f"{BASE}/services", headers=headers, params={"environment": "test"}
        )
    ).json()
    assert [item["key"] for item in listed["data"]] == ["redis"]
    response = await client.put(
        f"{BASE}/services/{other['id']}",
        headers=headers,
        json={"key": "redis", "name": "Clash"},
    )
    assert response.status_code == 409


async def stack(client, headers):
    """Unraid host with redis and db containers, NetBox depending on both,
    NetBox part of the business service "Docs", host backed up softly."""
    kind = await create(client, headers, "/types", {"key": "srv", "name": "Server"})
    unraid = await create(
        client, headers, "", {"name": "Unraid", "type_id": kind["id"]}
    )
    lonely = await create(client, headers, "", {"name": "Spare", "type_id": kind["id"]})
    redis = await service(client, headers, "redis", deployment="container")
    db = await service(client, headers, "db", deployment="container")
    netbox = await service(client, headers, "netbox")
    docs = await service(client, headers, "docs", kind="business")
    backup = await service(client, headers, "backup", kind="technical")
    for body in (
        relate("runs_on", redis, unraid),
        relate("runs_on", db, unraid),
        relate("depends_on", netbox, redis),
        relate("depends_on", netbox, db, note="postgres"),
        relate("part_of", netbox, docs),
        relate("backed_up_by", unraid, backup),
    ):
        await create(client, headers, "/relations", body)
    return locals()


async def test_relations_refuse_duplicates_and_cycles(client, headers):
    items = await stack(client, headers)
    unraid, redis, netbox, docs = (
        items["unraid"], items["redis"], items["netbox"], items["docs"],
    )  # fmt: skip
    await create(client, headers, "/relations", relate("runs_on", redis, unraid), 409)
    # unraid -> redis would close redis -> unraid
    response = await create(
        client, headers, "/relations", relate("depends_on", unraid, netbox), 409
    )
    assert "cycle" in response["detail"]
    # part_of points the other way: docs depends on netbox, so netbox must not
    # depend on docs
    await create(client, headers, "/relations", relate("depends_on", netbox, docs), 409)
    await create(client, headers, "/relations", relate("runs_on", redis, redis), 422)
    await create(
        client, headers, "/relations", {"kind": "runs_on",
                                        "source_asset_id": unraid["id"]}, 422,
    )  # fmt: skip

    listed = (
        await client.get(
            f"{BASE}/relations", headers=headers, params={"item_id": netbox["id"]}
        )
    ).json()
    assert listed["count"] == 3
    by_kind = {item["kind"]: item for item in listed["data"]}
    assert by_kind["part_of"]["dependent_id"] == docs["id"]
    assert by_kind["depends_on"]["source"]["name"] == "Netbox"
    soft = (
        await client.get(
            f"{BASE}/relations", headers=headers, params={"item_id": unraid["id"]}
        )
    ).json()
    backup_relation = next(i for i in soft["data"] if i["kind"] == "backed_up_by")
    assert backup_relation["required"] is False  # kind default
    assert backup_relation["source"] == {
        "id": unraid["id"], "type": "asset", "name": "Unraid", "detail": "Server",
        "status": "in_stock",
    }  # fmt: skip

    response = await client.put(
        f"{BASE}/relations/{backup_relation['id']}",
        headers=headers,
        json={"kind": "backed_up_by", "required": True, "note": "nightly"},
    )
    assert (response.json()["required"], response.json()["note"]) == (True, "nightly")
    response = await client.delete(
        f"{BASE}/relations/{backup_relation['id']}", headers=headers
    )
    assert response.status_code == 200


async def test_impact_and_graph(client, headers):
    items = await stack(client, headers)

    async def graph(**params):
        response = await client.get(
            f"{BASE}/cmdb/graph", headers=headers, params=params
        )
        assert response.status_code == 200, response.text
        return response.json()

    impact = await graph(focus_id=items["unraid"]["id"], direction="up")
    depth = {node["name"]: node["depth"] for node in impact["nodes"]}
    assert depth == {"Unraid": 0, "Redis": 1, "Db": 1, "Netbox": 2, "Docs": 3}
    assert all(node["hard"] for node in impact["nodes"])
    assert len(impact["relations"]) == 5  # without the backup

    soft = await graph(focus_id=items["backup"]["id"], direction="up")
    hard = {node["name"]: node["hard"] for node in soft["nodes"]}
    assert hard["Backup"] is True and hard["Unraid"] is False and hard["Docs"] is False

    down = await graph(focus_id=items["docs"]["id"], direction="down", depth=2)
    assert {node["name"] for node in down["nodes"]} == {"Docs", "Netbox", "Redis", "Db"}

    both = await graph(focus_id=items["redis"]["id"])
    assert {node["name"] for node in both["nodes"]} == {
        "Redis", "Unraid", "Backup", "Netbox", "Docs",
    }  # fmt: skip

    whole = await graph()
    names = {node["name"] for node in whole["nodes"]}
    assert "Spare" not in names and {"Unraid", "Docs"} <= names
    assert len(whole["relations"]) == 6

    response = await client.get(
        f"{BASE}/cmdb/graph",
        headers=headers,
        params={"focus_id": items["lonely"]["type_id"]},
    )
    assert response.status_code == 404

    # Deleting an asset or a service removes its relations
    await client.delete(f"{BASE}/{items['unraid']['id']}", headers=headers)
    response = await client.delete(
        f"{BASE}/services/{items['netbox']['id']}", headers=headers
    )
    assert response.status_code == 200
    assert len((await graph())["relations"]) == 0


async def test_service_links(client, headers):
    app = await service(client, headers, "paperless")
    contract = await create(client, headers, "/contracts", {"name": "SaaS"})
    result = await create(
        client, headers, f"/contracts/{contract['id']}/items",
        {"name": "Plan", "unit_price": "5", "service_id": app["id"]},
    )  # fmt: skip
    assert result["items"][0]["service_name"] == "Paperless"
    covering = (
        await client.get(
            f"{BASE}/contracts", headers=headers, params={"service_id": app["id"]}
        )
    ).json()
    assert covering["count"] == 1
    doc = await client.post(
        f"{BASE}/attachments/service/{app['id']}/documents",
        headers=headers,
        data={"url": "https://example.com/runbook", "title": "Runbook"},
    )
    assert doc.status_code == 201, doc.text
    response = await client.put(
        f"{BASE}/field-sets/service",
        headers=headers,
        json={"field_definitions": [{"key": "port", "label": "Port",
                                     "type": "number", "default": 8000}]},
    )  # fmt: skip
    assert response.status_code == 200, response.text
    app = (
        await client.put(
            f"{BASE}/services/{app['id']}",
            headers=headers,
            json={"key": "paperless", "name": "Paperless"},
        )
    ).json()
    assert app["extra_fields"] == {"port": 8000}
    await client.delete(f"{BASE}/services/{app['id']}", headers=headers)
    item = (
        await client.get(f"{BASE}/contracts/{contract['id']}", headers=headers)
    ).json()["items"][0]
    assert item["service_id"] is None


async def test_catalog(client, headers, normal_user_token_headers):
    await service(
        client, headers, "mail", catalog_visible=True,
        catalog_category="Communication", description="Mail for everyone",
    )  # fmt: skip
    await service(client, headers, "old", catalog_visible=True, status="retired")
    await service(client, headers, "db")
    catalog = (
        await client.get(f"{BASE}/catalog", headers=normal_user_token_headers)
    ).json()
    assert [item["name"] for item in catalog["data"]] == ["Mail"]
    assert "key" not in catalog["data"][0]
    assert (await client.get(f"{BASE}/catalog")).status_code == 401


async def test_catalog_without_asset_permissions(client, normal_user_token_headers):
    response = await client.get(f"{BASE}/catalog", headers=normal_user_token_headers)
    assert response.status_code == 200
    response = await client.get(f"{BASE}/services", headers=normal_user_token_headers)
    assert response.status_code == 403
