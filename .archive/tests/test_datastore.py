"""DataStore persistence, HTTP contracts and frontend integration."""

import asyncio
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app.api.fastapi.factory import create_app
from app.config.settings import Settings
from app.core.database.datastore import DataStore
from app.core.database.session import Database
from app.modules.registry import registered_metadata


async def test_helpers(database: Database) -> None:
    store = DataStore(database)
    await store.register_namespace("empty")
    await store.register_namespace("empty")
    await store.set_item("core", "settings", {"nested": [1, True, None, "ä"]})
    await store.set_item("module", "settings", False)
    assert await store.get_item("core", "settings") == {"nested": [1, True, None, "ä"]}
    await store.set_item("core", "settings", None)
    assert await DataStore(database).get_item("core", "settings") is None
    assert await store.list_namespaces() == ["core", "empty", "module"]
    assert await store.get_namespace("empty") == {}
    with pytest.raises(KeyError):
        await store.get_item("empty", "missing")
    assert await store.delete_item("core", "missing") == 0
    assert await store.delete_item("core") == 1
    assert await store.get_item("module", "settings") is False
    assert await store.delete_namespace("module")
    assert not await store.delete_namespace("module")
    assert await store.get_namespace("module") == {}
    assert await store.list_namespaces() == ["core", "empty"]
    with pytest.raises(ValueError):
        await store.set_item("bad", "number", float("nan"))
    with pytest.raises(ValueError):
        await store.set_item("bad", " ", 1)
    assert "bad" not in await store.list_namespaces()


async def test_concurrent_upserts(database: Database) -> None:
    store = DataStore(database)
    await asyncio.gather(*(store.set_item("shared", "key", i) for i in range(10)))
    assert await store.list_namespaces() == ["shared"]
    assert len(await store.get_namespace("shared")) == 1


def test_api_and_frontend(tmp_path: Path) -> None:
    path = tmp_path / "store.db"
    settings = Settings(
        _env_file=None, database_url=f"sqlite+aiosqlite:///{path}",
        modules=(), events_enabled=False, worker_registry_enabled=False, mount_flask=False,
    )
    engine = create_engine(f"sqlite:///{path}")
    registered_metadata(settings).create_all(engine)
    engine.dispose()
    with TestClient(create_app(settings)) as client:
        base = "/api/v1/datastore"
        assert client.get(base + "/list").json() == {"namespaces": []}
        params = {"namespace": "sample", "key": "item"}
        for value in [{"list": [1, True]}, None, "hello", 42, False]:
            response = client.post(base + "/item", json={**params, "value": value})
            assert response.status_code == 200
            assert client.get(base + "/item", params=params).json()["value"] == value
        assert client.get(base + "/list").json() == {"namespaces": ["sample"]}
        assert client.get(base + "/item", params={"namespace": "sample"}).json()["value"] == {
            "item": False
        }
        assert client.post(base + "/item", json=params).status_code == 422
        assert client.get(base + "/item", params={"namespace": " "}).status_code == 422
        assert client.get(base + "/item", params={**params, "key": ""}).status_code == 422
        assert client.post(base + "/item", json={**params, "value": 1},
                           headers={"origin": "https://foreign.example"}).status_code == 403
        assert client.delete(base + "/item", params=params,
                             headers={"sec-fetch-site": "cross-site"}).status_code == 403
        assert client.delete(base + "/item", params=params).json() == {"count": 1}
        assert client.get(base + "/item", params=params).status_code == 404
        for key in ["a", "b"]:
            assert client.post(base + "/item", json={
                "namespace": "sample", "key": key, "value": key
            }).status_code == 200
        assert client.delete(base + "/item", params={"namespace": "sample"}).json() == {"count": 2}
        assert client.get(base + "/list").json() == {"namespaces": ["sample"]}
        page = client.get("/tools/datastore")
        assert page.status_code == 200
        assert 'id="datastore-edit"' in page.text
        assert "/tools/datastore" in client.get("/").text
        assert client.get("/static/js/datastore.js").status_code == 200
