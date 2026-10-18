"""The example module persists multiple independent notes through DataStore."""

from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app.api.fastapi.factory import create_app
from app.config.settings import Settings
from app.core.database.datastore import DataStore
from app.core.database.session import Database
from app.modules.notes.module import create_module
from app.modules.notes.service import NoteInput, NoteService
from app.modules.registry import registered_metadata


async def test_service_uses_shared_datastore(database: Database) -> None:
    store = DataStore(database)
    service = NoteService(store)
    first = await service.create(NoteInput(title=" First ", tags=["work", "work", " "]))
    second = await service.create(NoteInput(title="Second", text="Keep this"))
    assert first.id != second.id
    assert first.title == "First"
    assert first.tags == ["work"]
    assert len(await store.get_namespace("notes")) == 2
    assert (await NoteService(DataStore(database)).get(first.id)) == first
    updated = await service.update(first.id, NoteInput(title="Edited", text="New text"))
    assert updated.updated_at >= first.updated_at
    assert (await service.list_notes())[0].id == first.id
    await service.delete(first.id)
    assert await service.list_notes() == [second]
    with pytest.raises(KeyError):
        await service.update(first.id, NoteInput(title="Missing"))
    with pytest.raises(KeyError):
        await service.delete(first.id)


@pytest.fixture
def notes_client(tmp_path: Path) -> Iterator[TestClient]:
    path = tmp_path / "notes.db"
    settings = Settings(
        _env_file=None, database_url=f"sqlite+aiosqlite:///{path}",
        modules=("app.modules.notes.module",), events_enabled=False,
        worker_registry_enabled=False, mount_flask=False,
    )
    engine = create_engine(f"sqlite:///{path}")
    registered_metadata(settings).create_all(engine)
    engine.dispose()
    with TestClient(create_app(settings)) as client:
        yield client


def test_api_crud_and_frontend(notes_client: TestClient) -> None:
    client = notes_client
    base = "/api/v1/notes"
    assert client.get(base).json() == []
    response = client.post(base, json={"title": "One", "text": "<script>alert(1)</script>"})
    assert response.status_code == 201
    first = response.json()
    second = client.post(base, json={"title": "Two", "tags": ["home"]}).json()
    assert len(client.get(base).json()) == 2
    item = f"{base}/{first['id']}"
    assert client.get(item).json() == first
    assert client.put(item, json={"title": "Updated", "text": "Saved"}).status_code == 200
    stored = client.get("/api/v1/datastore/item", params={
        "namespace": "notes", "key": first["id"]
    }).json()["value"]
    assert stored["title"] == "Updated"
    assert client.delete(item).status_code == 204
    assert client.get(item).status_code == 404
    assert client.put(item, json={"title": "Missing"}).status_code == 404
    assert client.delete(item).status_code == 404
    assert client.get(base).json() == [second]
    page = client.get("/notes")
    assert page.status_code == 200
    assert 'id="notes-form"' in page.text
    assert 'href="/notes"' in client.get("/").text


def test_validation_and_write_origin(notes_client: TestClient) -> None:
    client = notes_client
    base = "/api/v1/notes"
    for data in [{"title": " "}, {"title": "x" * 201}, {"title": "x", "tags": ["y" * 51]}]:
        assert client.post(base, json=data).status_code == 422
    assert client.get(base + "/invalid").status_code == 422
    assert client.get(base + "/" + str(uuid4())).status_code == 404
    assert client.post(base, json={"title": "x"}, headers={
        "origin": "https://foreign.example"
    }).status_code == 403
    note = client.post(base, json={"title": "Protected"}).json()
    item = base + "/" + note["id"]
    assert client.put(item, json={"title": "Changed"}, headers={
        "sec-fetch-site": "cross-site"
    }).status_code == 403
    assert client.delete(item, headers={"origin": "https://foreign.example"}).status_code == 403
    assert client.get(item).json()["title"] == "Protected"


def test_module_has_no_schema_and_can_be_disabled() -> None:
    assert create_module("metadata").models == ()
    assert create_module("worker").router is None
    settings = Settings(_env_file=None, modules=(), events_enabled=False)
    application = create_app(settings)
    assert "/api/v1/notes" not in application.openapi()["paths"]
    assert "/notes" not in {getattr(route, "path", "") for route in application.routes}
