"""App files only: SQL owns the catalog and active/previous release pointers."""

import asyncio
import re
import shutil
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

from app.modules.webapps.catalog import validate_slug


class Store:
    """Keep immutable application generations on shared local storage."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    @asynccontextmanager
    async def locked(self) -> AsyncIterator[None]:
        """Serialize installers without blocking the API event loop while waiting."""
        import fcntl

        self.root.mkdir(parents=True, exist_ok=True)
        with (self.root / ".lock").open("a+b") as handle:
            try:
                while True:
                    try:
                        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        await asyncio.sleep(0.1)
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def generation(self, slug: str, generation: str) -> Path:
        validate_slug(slug)
        if re.fullmatch(r"[a-f0-9]{32}", generation) is None:
            raise ValueError("Invalid release generation")
        return self.root / "releases" / slug / generation

    def stage(self, slug: str, source: Path) -> str:
        generation = uuid4().hex
        destination = self.generation(slug, generation)
        destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copytree(source, destination)
        except BaseException:
            shutil.rmtree(destination, ignore_errors=True)
            raise
        return generation

    def discard(self, slug: str, generation: str) -> None:
        shutil.rmtree(self.generation(slug, generation), ignore_errors=True)
