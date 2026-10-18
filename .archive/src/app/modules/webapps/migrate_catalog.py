"""One-time import of JSON configuration and release pointers into the application database."""

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.config.settings import Settings
from app.core.database.applications import ApplicationRecord
from app.core.database.menu import MenuLink
from app.core.database.session import Database
from app.modules.webapps.catalog import CatalogEntry, validate_slug
from app.modules.webapps.repository import entry_from_record, entry_values
from app.modules.webapps.storage import Store


async def import_catalog(
    database: Database,
    root: Path,
    catalog: dict[str, Any],
    statuses: dict[str, Any],
) -> dict[str, int]:
    """Preserve edited SQL rows; publish all imported rows and menu references atomically."""
    store = Store(root)
    imported = skipped = linked = 0
    async with database.transaction() as session:
        catalog = dict(catalog)
        for slug in statuses.keys() - catalog.keys():
            row = await session.get(ApplicationRecord, validate_slug(slug))
            if row is None:
                raise ValueError(f"Missing catalog definition for installed app: {slug}")
            catalog[slug] = entry_from_record(row).model_dump()
        for slug, raw in catalog.items():
            validate_slug(slug)
            entry = CatalogEntry.model_validate(raw)
            row = await session.get(ApplicationRecord, slug)
            if row is not None and row.revision > 0:
                skipped += 1
                continue
            status = statuses.get(slug, {})
            for key in ("current", "previous"):
                if (
                    status.get(key)
                    and not (store.generation(slug, status[key]) / "index.html").is_file()
                ):
                    raise ValueError(f"Missing installed files for {slug}: {key}")
            if row is None:
                row = ApplicationRecord(id=slug)
                session.add(row)
            for key, value in entry_values(entry).items():
                setattr(row, key, value)
            row.revision = 1
            row.current_generation = status.get("current")
            row.previous_generation = status.get("previous")
            for key in (
                "version",
                "backup_version",
                "latest_version",
                "last_check",
                "last_update",
                "error",
            ):
                setattr(row, key, status.get(key))
            imported += 1
        await session.flush()
        apps = list(await session.scalars(select(ApplicationRecord)))
        urls: dict[str, list[str]] = {}
        for app in apps:
            url = app.url if app.install_method == "link" else f"/apps/{app.id}/"
            if url:
                urls.setdefault(url, []).append(app.id)
        links = await session.scalars(select(MenuLink).where(MenuLink.application_id.is_(None)))
        for link in links:
            candidates = urls.get(link.url, [])
            if len(candidates) == 1:
                link.application_id = candidates[0]
                link.url = ""
                linked += 1
    return {
        "imported": imported,
        "existing_entries_skipped": skipped,
        "menu_links_connected": linked,
    }


async def migrate(database: Database, root: Path, source: Path | None = None) -> dict[str, int]:
    """The old file remains a backup and is never read by runtime services."""
    source = source or root / "state.json"
    if not source.exists():
        return {"imported": 0, "existing_entries_skipped": 0, "menu_links_connected": 0}
    state = json.loads(source.read_text())
    if not isinstance(state.get("catalog"), dict) or not isinstance(state.get("apps"), dict):
        raise ValueError("Expected a catalog/apps state document")
    async with Store(root).locked():
        return await import_catalog(database, root, state["catalog"], state["apps"])


async def run() -> None:
    settings = Settings()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source", type=Path, help="Previous JSON state file; defaults to WEBAPPS_ROOT/state.json"
    )
    args = parser.parse_args()
    database = Database(settings.database_url)
    try:
        print(json.dumps(await migrate(database, settings.webapps_root, args.source)))
    finally:
        await database.close()


if __name__ == "__main__":
    asyncio.run(run())
