"""Translate app contracts into normalized SQL rows and guard concurrent edits."""

from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database.applications import ApplicationRecord
from app.modules.webapps.catalog import CatalogEntry


class CatalogConflict(ValueError):
    """The app changed while an operation was preparing a release."""


def entry_values(entry: CatalogEntry) -> dict[str, Any]:
    return {
        "name": entry.name,
        "description": entry.description,
        "category": entry.category,
        "url": entry.url,
        "homepage": entry.homepage,
        "embedded": entry.iframe,
        "install_method": entry.install.type,
        "repository": entry.source.repo,
        "asset_pattern": entry.install.asset,
        "strip_directory": entry.install.strip_dir,
        "entry_pattern": entry.install.entry,
        "check_interval": entry.update.interval,
    }


def entry_from_record(row: ApplicationRecord) -> CatalogEntry:
    return CatalogEntry.model_validate(
        {
            "name": row.name,
            "description": row.description,
            "category": row.category,
            "url": row.url,
            "homepage": row.homepage,
            "iframe": row.embedded,
            "install": {
                "type": row.install_method,
                "asset": row.asset_pattern,
                "strip_dir": row.strip_directory,
                "entry": row.entry_pattern,
            },
            "source": {"repo": row.repository},
            "update": {"interval": row.check_interval},
        }
    )


def status_from_record(row: ApplicationRecord) -> dict[str, Any]:
    return {
        "current": row.current_generation,
        "previous": row.previous_generation,
        "version": row.version,
        "backup_version": row.backup_version,
        "latest_version": row.latest_version,
        "last_check": row.last_check,
        "last_update": row.last_update,
        "error": row.error,
    }


class ApplicationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list(self) -> list[ApplicationRecord]:
        return list(
            await self.session.scalars(select(ApplicationRecord).order_by(ApplicationRecord.name))
        )

    async def get(self, slug: str) -> ApplicationRecord | None:
        return await self.session.get(ApplicationRecord, slug)

    async def save(self, slug: str, entry: CatalogEntry) -> None:
        row = await self.get(slug)
        if row is None:
            self.session.add(ApplicationRecord(id=slug, **entry_values(entry)))
        else:
            if row.install_method != entry.install.type:
                raise ValueError("Existing app IDs cannot change installation type")
            await self.change(row, **entry_values(entry))
        await self.session.flush()

    async def change(self, expected: ApplicationRecord, **values: Any) -> None:
        """A failed comparison rolls back without changing installed-file pointers."""
        result = await self.session.execute(
            update(ApplicationRecord)
            .where(
                ApplicationRecord.id == expected.id, ApplicationRecord.revision == expected.revision
            )
            .values(**values, revision=ApplicationRecord.revision + 1)
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != 1:
            raise CatalogConflict("Application changed during this operation; reload and retry")
