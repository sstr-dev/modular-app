"""Bounded upload, explicit installer actions and static application delivery."""

import asyncio
import tempfile
import zipfile
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, Literal

import httpx2
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.api.fastapi.navigation import check_write_origin
from app.core.lifecycle.container import get_container
from app.modules.webapps.archive import MAX_ZIP_BYTES
from app.modules.webapps.catalog import CatalogEntry, validate_slug
from app.modules.webapps.releases import repository_files
from app.modules.webapps.repository import CatalogConflict
from app.modules.webapps.service import AppManager


def manager(request: Request) -> AppManager:
    container = get_container(request.app)
    return AppManager(container.database, container.settings.webapps_root)


async def operation(function: Callable[..., Awaitable[Any]], *args: Any) -> Any:
    """Keep blocking installation and archive processing outside the event loop."""
    task = asyncio.create_task(function(*args))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        # Finish disk operations before upload temporary directories are removed.
        try:
            await task
        finally:
            raise
    except (CatalogConflict, IntegrityError) as error:
        raise HTTPException(409, "Application changed; reload and retry") from error
    except SQLAlchemyError as error:
        raise HTTPException(503, "Application database unavailable; check migrations") from error
    except (ValueError, zipfile.BadZipFile) as error:
        raise HTTPException(400, str(error)) from error
    except httpx2.HTTPError as error:
        raise HTTPException(502, "Release download failed; check source and rate limits") from error
    except OSError as error:
        raise HTTPException(
            503, "App storage unavailable; check server permissions and disk space"
        ) from error


def create_router() -> APIRouter:
    router = APIRouter(tags=["web-apps"])

    @router.get("/api/v1/webapps")
    async def list_apps(request: Request) -> dict[str, Any]:
        return await operation(manager(request).list)

    @router.get("/api/v1/webapps/repository-files")
    async def list_repository_files(repo: str = Query(min_length=3, max_length=200)) -> Any:
        return await operation(asyncio.to_thread, repository_files, repo)

    @router.put("/api/v1/webapps/{slug}")
    async def save_app(slug: str, payload: CatalogEntry, request: Request) -> dict[str, str]:
        check_write_origin(request)
        await operation(manager(request).save_entry, slug, payload)
        return {"status": "saved"}

    @router.post("/api/v1/webapps/{slug}/actions/{action}")
    async def action_app(
        slug: str,
        action: Literal["install", "check", "rollback"],
        request: Request,
        force: bool = False,
    ) -> dict[str, Any]:
        check_write_origin(request)
        service = manager(request)
        if action == "check":
            return await operation(service.check, slug, force)
        if action == "install":
            return await operation(service.install, slug)
        return await operation(service.rollback, slug)

    @router.post("/api/v1/webapps/{slug}/zip")
    async def upload_zip(
        slug: str,
        request: Request,
        name: str = Query(min_length=1, max_length=100),
    ) -> dict[str, Any]:
        check_write_origin(request)
        try:
            validate_slug(slug)
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        if request.headers.get("content-type", "").split(";")[0] != "application/zip":
            raise HTTPException(415, "Send the ZIP file as application/zip")
        service = manager(request)
        # Raw streaming avoids buffering the entire upload or requiring multipart packages.
        with tempfile.TemporaryDirectory(prefix="webapp-upload-") as directory:
            archive = Path(directory) / "upload.zip"
            count = 0
            with archive.open("wb") as output:
                async for chunk in request.stream():
                    count += len(chunk)
                    if count > MAX_ZIP_BYTES:
                        raise HTTPException(413, "ZIP upload exceeds 100 MiB")
                    await asyncio.to_thread(output.write, chunk)
            return await operation(service.import_zip, slug, name, archive)

    @router.get("/apps/{slug}/{asset_path:path}", include_in_schema=False)
    async def app_asset(slug: str, asset_path: str, request: Request) -> FileResponse:
        try:
            root = await manager(request).active_directory(slug)
            root = root.resolve()
            target = (root / (asset_path or "index.html")).resolve()
            if target.is_dir():
                target = (target / "index.html").resolve()
            if not target.is_relative_to(root) or not target.is_file():
                raise FileNotFoundError
        except (ValueError, OSError) as error:
            raise HTTPException(404, "App or asset not found") from error
        return FileResponse(
            target,
            headers={
                "Cache-Control": "no-cache",
                "X-Content-Type-Options": "nosniff",
            },
        )

    return router
