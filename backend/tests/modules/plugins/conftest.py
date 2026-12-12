import pytest
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel.ext.asyncio.session import AsyncSession

from app.main import app
from app.modules.plugins.base import Plugin, PluginConfig
from app.modules.plugins.router import get_manager
from app.modules.plugins.schemas import PluginManifest
from app.modules.plugins.service import PluginManager


@pytest.fixture
def plugin_type():
    class Config(PluginConfig):
        message: str = Field(default="hello", min_length=1)

    class Example(Plugin):
        manifest = PluginManifest(id="example", name="Example", version="1.0.0")
        config_model = Config
        starts = 0
        stops = 0
        fail_start = False
        fail_stop = False

        async def start(self, context, config: BaseModel):
            type(self).starts += 1
            await context.datastore.set_item(
                context.namespace, "message", config.message
            )
            if self.fail_start:
                raise RuntimeError("private diagnostic")

        async def stop(self):
            type(self).stops += 1
            if self.fail_stop:
                raise RuntimeError("private diagnostic")

    return Example


@pytest.fixture
async def manager(db_engine, plugin_type):
    sessions = async_sessionmaker(
        db_engine, class_=AsyncSession, expire_on_commit=False
    )
    manager = PluginManager(sessions, (plugin_type,))
    try:
        yield manager
    finally:
        plugin_type.fail_stop = False
        await manager.close()


@pytest.fixture
async def plugin_client(client, manager):
    app.dependency_overrides[get_manager] = lambda: manager
    try:
        yield client
    finally:
        app.dependency_overrides.pop(get_manager, None)
