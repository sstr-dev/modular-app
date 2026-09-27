"""Copy a previous manager's installed files and import its catalog into SQL."""

import argparse
import asyncio
import json
import shutil
from pathlib import Path

from sqlalchemy import select

from app.config.settings import Settings
from app.core.database.applications import ApplicationRecord
from app.core.database.session import Database
from app.modules.webapps.archive import MAX_EXTRACTED_BYTES, MAX_FILES
from app.modules.webapps.catalog import CatalogEntry, validate_slug
from app.modules.webapps.migrate_catalog import import_catalog
from app.modules.webapps.storage import Store


def validate_tree(source: Path) -> None:
    """Reject symlinks and special files before copying a trusted local application."""
    total = 0
    if source.is_symlink() or not (source / "index.html").is_file():
        raise ValueError("Legacy app must contain index.html and cannot be a symlink")
    for count, path in enumerate(source.rglob("*"), 1):
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise ValueError("Legacy app contains symlinks or special files")
        if path.is_file():
            total += path.stat().st_size
        if total > MAX_EXTRACTED_BYTES or count > MAX_FILES:
            raise ValueError("Legacy app exceeds archive import limits")


async def migrate(
    database: Database, source: Path, catalog_file: Path, destination: Path
) -> dict[str, int]:
    store = Store(destination)
    source = await asyncio.to_thread(source.resolve)
    if source == store.root or store.root.is_relative_to(source):
        raise ValueError("Destination must be separate from the previous data directory")
    catalog = json.loads(await asyncio.to_thread(catalog_file.read_text))
    custom = source / "catalog.json"
    if custom.exists():
        for slug, entry in json.loads(custom.read_text()).items():
            catalog[slug] = {**catalog.get(slug, {}), **entry}
    catalog = {
        validate_slug(slug): CatalogEntry.model_validate(entry).model_dump()
        for slug, entry in catalog.items()
    }
    old_state = (
        json.loads((source / "state.json").read_text())
        if (source / "state.json").exists()
        else {"apps": {}}
    )
    staged: list[Path] = []
    statuses = {}
    async with store.locked():
        async with database.transaction() as session:
            existing = set(
                await session.scalars(
                    select(ApplicationRecord.id).where(ApplicationRecord.revision > 0)
                )
            )
        try:
            for slug in catalog:
                if slug in existing:
                    continue
                current = source / "apps" / slug
                if not current.exists():
                    continue
                await asyncio.to_thread(validate_tree, current)
                generation = await asyncio.to_thread(store.stage, slug, current)
                staged.append(store.generation(slug, generation))
                previous = old_state.get("apps", {}).get(slug, {})
                status = {
                    key: previous[key]
                    for key in (
                        "version",
                        "backup_version",
                        "last_update",
                        "last_check",
                        "latest_version",
                    )
                    if key in previous
                }
                status.update(current=generation, version=previous.get("version", "Imported"))
                backup = source / f".{slug}.backup"
                if backup.exists():
                    await asyncio.to_thread(validate_tree, backup)
                    backup_generation = await asyncio.to_thread(store.stage, slug, backup)
                    staged.append(store.generation(slug, backup_generation))
                    status.update(
                        previous=backup_generation,
                        backup_version=previous.get("backup_version", "Imported backup"),
                    )
                statuses[slug] = status
            result = await import_catalog(database, store.root, catalog, statuses)
        except BaseException:
            for path in staged:
                await asyncio.to_thread(shutil.rmtree, path, ignore_errors=True)
            raise
    return {**result, "installed_apps_copied": len(statuses), "catalog_entries": len(catalog)}


async def run() -> None:
    settings = Settings()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--source-root", type=Path, default=Path.home() / ".local/share/webapps")
    parser.add_argument("--destination", type=Path, default=settings.webapps_root)
    args = parser.parse_args()
    database = Database(settings.database_url)
    try:
        print(json.dumps(await migrate(database, args.source_root, args.catalog, args.destination)))
    finally:
        await database.close()


if __name__ == "__main__":
    asyncio.run(run())
