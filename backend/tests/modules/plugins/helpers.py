import io
import json
import zipfile


def package(version="1"):
    manifest = {"id": "dynamic", "name": "Dynamic", "version": version}
    source = f'''
from fastapi import APIRouter
from app.modules.plugins.base import Plugin as Base
from app.modules.plugins.schemas import PluginManifest
router = APIRouter()
@router.get("/hello")
async def hello():
    return {{"version": "{version}"}}
class Plugin(Base):
    manifest = PluginManifest(**{manifest!r})
    router = router
    async def start(self, context, config): pass
    async def stop(self): pass
'''
    return {"plugin.json": json.dumps(manifest), "__init__.py": source}


def archive(files):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as output:
        for name, content in files.items():
            output.writestr(name, content)
    return data.getvalue()
