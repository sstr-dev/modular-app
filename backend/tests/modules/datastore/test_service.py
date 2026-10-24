import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel.ext.asyncio.session import AsyncSession

from app.modules.datastore.service import DataStore

pytestmark = pytest.mark.anyio


async def test_manager(db_engine):
    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    store, other = DataStore(factory), DataStore(factory)
    await store.register_namespace("empty")
    await store.register_namespace("empty")
    await store.set_item("module", "key", None)
    assert await other.get_item("module", "key") is None
    await other.set_item("module", "key", {"nested": [True, 42, "value"]})
    assert await store.get_namespace("module") == {
        "key": {"nested": [True, 42, "value"]}
    }
    await store.set_item("plugin", "key", False)
    assert await store.list_namespaces() == ["empty", "module", "plugin"]
    assert await store.delete_item("module") == 1
    assert "module" in await store.list_namespaces()
    with pytest.raises(KeyError):
        await store.get_item("module", "key")
    await store.set_item("module", "key", 1)
    assert await store.delete_namespace("module") is True
    assert await store.get_namespace("module") == {}
    assert await store.delete_namespace("module") is False
    assert await other.get_item("plugin", "key") is False
    for name in ("", "  ", "x" * 256, "a\x00"):
        with pytest.raises(ValueError):
            await store.set_item(name, "key", 1)
    with pytest.raises(ValueError):
        await store.set_item("invalid", "key", float("nan"))
    assert "invalid" not in await store.list_namespaces()
