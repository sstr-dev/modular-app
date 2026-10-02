"""Application use cases composed from SQL persistence and bounded file operations."""

import asyncio
import tempfile
import time
from pathlib import Path
from typing import Any

from app.core.database.applications import ApplicationRecord
from app.core.database.session import Database
from app.modules.webapps.archive import extract
from app.modules.webapps.catalog import CatalogEntry, Installation, validate_slug
from app.modules.webapps.releases import (
    download,
    download_repository,
    release_info,
    repository_info,
)
from app.modules.webapps.repository import (
    ApplicationRepository,
    entry_from_record,
    entry_values,
    status_from_record,
)
from app.modules.webapps.storage import Store


class AppManager:
    """Use the application-owned database, with no independent JSON catalog."""

    def __init__(self, database: Database, root: Path) -> None:
        self.database = database
        self.store = Store(root)

    async def get(self, slug: str) -> ApplicationRecord:
        async with self.database.transaction() as session:
            record = await ApplicationRepository(session).get(validate_slug(slug))
            if record is None:
                raise ValueError("Unknown app")
            return record

    async def list(self) -> dict[str, Any]:
        async with self.database.transaction() as session:
            rows = await ApplicationRepository(session).list()
        return {
            row.id: {
                **entry_from_record(row).model_dump(),
                **status_from_record(row),
                "installed": row.current_generation is not None,
                "open_url": row.url if row.install_method == "link" else f"/apps/{row.id}/",
                "can_rollback": row.previous_generation is not None,
            }
            for row in rows
        }

    async def save_entry(self, slug: str, entry: CatalogEntry) -> None:
        async with self.database.transaction() as session:
            await ApplicationRepository(session).save(validate_slug(slug), entry)

    async def active_directory(self, slug: str) -> Path:
        record = await self.get(slug)
        if record.current_generation is None:
            raise FileNotFoundError("App is not installed")
        return self.store.generation(slug, record.current_generation)

    async def activate(
        self,
        slug: str,
        previous: ApplicationRecord | None,
        entry: CatalogEntry,
        source: Path,
        version: str,
    ) -> None:
        """Publish the prepared generation in the same SQL transaction as its metadata."""
        generation = await asyncio.to_thread(self.store.stage, slug, source)
        values = {
            "current_generation": generation,
            "version": version,
            "last_update": time.time(),
            "latest_version": version,
            "last_check": time.time(),
            "previous_generation": previous.current_generation if previous else None,
            "backup_version": previous.version if previous else None,
            "error": None,
        }
        try:
            async with self.database.transaction() as session:
                if previous is None:
                    session.add(ApplicationRecord(id=slug, **entry_values(entry), **values))
                else:
                    await ApplicationRepository(session).change(previous, **values)
        except BaseException:
            await asyncio.to_thread(self.store.discard, slug, generation)
            raise
        if previous and previous.previous_generation:
            await asyncio.to_thread(self.store.discard, slug, previous.previous_generation)

    async def install(self, slug: str) -> dict[str, Any]:
        async with self.store.locked():
            row = await self.get(slug)
            entry = entry_from_record(row)
            resolver = (
                repository_info if entry.install.type == "github-repo-files" else release_info
            )
            version, asset = await asyncio.to_thread(resolver, entry)
            if row.current_generation and row.version == version:
                return {"changed": False, "version": version}
            with tempfile.TemporaryDirectory(dir=self.store.root, prefix="install-") as directory:
                temporary = Path(directory)
                if entry.install.type == "github-repo-files":
                    source = await asyncio.to_thread(
                        download_repository, entry, asset, temporary / "files"
                    )
                else:
                    archive = temporary / "release.zip"
                    await asyncio.to_thread(download, asset, archive)
                    source = await asyncio.to_thread(
                        extract, archive, temporary / "extracted", entry.install
                    )
                await self.activate(slug, row, entry, source, version)
            return {"changed": True, "version": version}

    async def import_zip(self, slug: str, name: str, archive: Path) -> dict[str, Any]:
        validate_slug(slug)
        async with self.store.locked():
            async with self.database.transaction() as session:
                row = await ApplicationRepository(session).get(slug)
            if row and row.install_method != "zip":
                raise ValueError("This ID is reserved for a release app or service")
            entry = (
                entry_from_record(row)
                if row
                else CatalogEntry(
                    name=name, category="Custom apps", install=Installation(type="zip")
                )
            )
            with tempfile.TemporaryDirectory(dir=self.store.root, prefix="extract-") as directory:
                source = await asyncio.to_thread(extract, archive, Path(directory), entry.install)
                version = time.strftime("ZIP %Y-%m-%d %H:%M:%S", time.gmtime())
                await self.activate(slug, row, entry, source, version)
            return {"version": version}

    async def rollback(self, slug: str) -> dict[str, Any]:
        async with self.store.locked():
            row = await self.get(slug)
            if not row.previous_generation:
                raise ValueError("No previous version is available")
            previous = self.store.generation(slug, row.previous_generation) / "index.html"
            if not await asyncio.to_thread(previous.is_file):
                raise ValueError("Previous version files are unavailable")
            async with self.database.transaction() as session:
                await ApplicationRepository(session).change(
                    row,
                    current_generation=row.previous_generation,
                    previous_generation=row.current_generation,
                    version=row.backup_version,
                    backup_version=row.version,
                    last_update=time.time(),
                )
            return {"version": row.backup_version}

    async def check(self, slug: str, force: bool = False) -> dict[str, Any]:
        async with self.store.locked():
            row = await self.get(slug)
            entry = entry_from_record(row)
            if entry.install.type not in ("github-release-zip", "github-repo-files"):
                raise ValueError("This app has no release updates")
            if not force and time.time() - (row.last_check or 0) < entry.update.interval:
                return status_from_record(row)
            try:
                resolver = (repository_info if entry.install.type == "github-repo-files"
                            else release_info)
                version, _ = await asyncio.to_thread(resolver, entry)
            except Exception as error:
                async with self.database.transaction() as session:
                    await ApplicationRepository(session).change(
                        row, last_check=time.time(), error=str(error)[:2000]
                    )
                raise
            async with self.database.transaction() as session:
                await ApplicationRepository(session).change(
                    row, latest_version=version, last_check=time.time(), error=None
                )
            return status_from_record(await self.get(slug))
