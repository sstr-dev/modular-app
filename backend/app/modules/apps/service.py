"""App catalog and durable jobs; no HTTP or Celery resources are owned here."""

import fnmatch
import json
import logging
import re
import shutil
import stat
import time
import uuid
import zipfile
from asyncio import to_thread
from collections.abc import Awaitable, Callable
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO

import httpx2
from pydantic import ValidationError
from sqlalchemy import delete, update
from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core import domain_events
from app.core.database import commit
from app.core.exceptions import DomainError
from app.modules.apps import repository as repository_source
from app.modules.apps import resilience
from app.modules.apps.config import get_settings
from app.modules.apps.models import ApplicationJob, ApplicationRecord
from app.modules.apps.schemas import ApplicationCreate, ApplicationUpdate
from app.modules.audit import models as audit_models
from app.modules.rbac import models as rbac_models
from app.modules.rbac import service as rbac_service
from app.modules.users import models as users_models


def stage_audit(
    session: AsyncSession,
    action: str,
    app_id: str,
    *,
    actor: str = "worker",
    client_ip: str = "",
    job_id: str | None = None,
    severity: str = "INFO",
    fields: list[str] | None = None,
) -> None:
    """Commit audit and domain state together; never log configuration secrets."""
    session.add(
        audit_models.AuditLog(
            username=actor,
            action=action,
            client_ip=client_ip,
            severity=severity,
            message=json.dumps({"app_id": app_id, "job_id": job_id, "fields": fields}),
        )
    )


async def get_application(session: AsyncSession, app_id: str) -> ApplicationRecord:
    record = await session.get(ApplicationRecord, app_id)
    if record is None:
        raise DomainError(status_code=404, detail="Application not found")
    return record


async def list_applications(
    session: AsyncSession, user: users_models.User, skip: int, limit: int
) -> dict[str, Any]:
    keys = await rbac_service.get_user_permission_keys(session=session, user_id=user.id)
    query = select(ApplicationRecord)
    if not user.is_superuser and "apps:manage" not in keys:
        allowed = [
            key.removeprefix("apps:launch:")
            for key in keys
            if key.startswith("apps:launch:")
        ]
        query = query.where(col(ApplicationRecord.is_enabled).is_(True))
        if "apps:launch:*" not in keys:
            query = query.where(col(ApplicationRecord.id).in_(allowed))
    count = (
        await session.exec(select(func.count()).select_from(query.subquery()))
    ).one()
    records = (
        await session.exec(
            query.order_by(col(ApplicationRecord.sort_order), col(ApplicationRecord.id))
            .offset(skip)
            .limit(limit)
        )
    ).all()
    return {"data": list(records), "count": count}


async def create_application(
    session: AsyncSession,
    body: ApplicationCreate,
    *,
    actor: str = "system",
    client_ip: str = "",
) -> ApplicationRecord:
    record = ApplicationRecord.model_validate(body)
    permission_key = f"apps:launch:{record.id}"
    existing = (
        await session.exec(
            select(rbac_models.Permission).where(
                rbac_models.Permission.key == permission_key
            )
        )
    ).first()
    if existing is None:
        session.add(
            rbac_models.Permission(
                key=permission_key,
                description=f"Launch {record.name}",
                category="apps",
                is_system=True,
            )
        )
    session.add(record)
    stage_audit(session, "apps.create", record.id, actor=actor, client_ip=client_ip)
    await commit(session)
    await session.refresh(record)
    await domain_events.publish(
        session, "apps.created", domain_events.ApplicationCreated(app_id=record.id)
    )
    return record


async def update_application(
    session: AsyncSession,
    app_id: str,
    body: ApplicationUpdate,
    *,
    actor: str = "system",
    client_ip: str = "",
) -> ApplicationRecord:
    record = (
        await session.exec(
            select(ApplicationRecord)
            .where(ApplicationRecord.id == app_id)
            .with_for_update()
        )
    ).first()
    if record is None:
        raise DomainError(status_code=404, detail="Application not found")
    await ensure_idle(session, app_id)
    values = {
        **record.model_dump(include=set(ApplicationCreate.model_fields)),
        **body.model_dump(exclude_unset=True),
    }
    try:
        validated = ApplicationCreate.model_validate(values)
    except ValidationError as exc:
        raise DomainError(
            status_code=422, detail="Invalid application configuration"
        ) from exc
    record.sqlmodel_update(validated.model_dump(exclude={"id"}))
    record.revision += 1
    stage_audit(
        session,
        "apps.update",
        app_id,
        actor=actor,
        client_ip=client_ip,
        fields=sorted(body.model_fields_set),
    )
    session.add(record)
    await commit(session)
    return record


async def ensure_idle(session: AsyncSession, app_id: str) -> None:
    active = (
        await session.exec(
            select(ApplicationJob.id).where(
                ApplicationJob.active_application_id == app_id
            )
        )
    ).first()
    if active:
        raise DomainError(
            status_code=409, detail="An application job is already queued or running"
        )


async def create_job(
    session: AsyncSession,
    app_id: str,
    operation: str,
    archive_name: str | None = None,
    *,
    actor: str = "system",
    client_ip: str = "",
) -> ApplicationJob:
    app = (
        await session.exec(
            select(ApplicationRecord)
            .where(ApplicationRecord.id == app_id)
            .with_for_update()
        )
    ).first()
    if app is None:
        raise DomainError(status_code=404, detail="Application not found")
    await ensure_idle(session, app_id)
    if app.install_method == "external":
        raise DomainError(
            status_code=422, detail="External apps have no local release jobs"
        )
    if operation == "rollback" and not app.previous_generation:
        raise DomainError(status_code=409, detail="No previous generation available")
    if operation == "check" and app.install_method not in {
        "github_release",
        "github_repo_files",
    }:
        raise DomainError(
            status_code=422, detail="Version checks require a GitHub source"
        )
    if (
        operation in {"install", "update"}
        and app.install_method == "upload"
        and not archive_name
    ):
        raise DomainError(
            status_code=422, detail="Upload a ZIP archive for this installation"
        )
    if archive_name and app.install_method != "upload":
        raise DomainError(
            status_code=422, detail="Archive uploads require install_method=upload"
        )
    if archive_name and app.current_generation:
        operation = "update"
    job_id = uuid.uuid4().hex
    job = ApplicationJob(
        id=job_id,
        task_id=job_id,
        application_id=app_id,
        active_application_id=app_id,
        application_revision=app.revision,
        operation=operation,
        archive_name=archive_name,
        created_at=time.time(),
    )
    session.add(job)
    stage_audit(
        session,
        f"apps.{operation}.queued",
        app_id,
        actor=actor,
        client_ip=client_ip,
        job_id=job.id,
    )
    await commit(session)
    return job


async def get_job(session: AsyncSession, app_id: str, job_id: str) -> ApplicationJob:
    job = await session.get(ApplicationJob, job_id)
    if job is None or job.application_id != app_id:
        raise DomainError(status_code=404, detail="Application job not found")
    return job


async def list_jobs(
    session: AsyncSession, app_id: str, skip: int, limit: int
) -> dict[str, Any]:
    await get_application(session, app_id)
    query = select(ApplicationJob).where(ApplicationJob.application_id == app_id)
    count = (
        await session.exec(select(func.count()).select_from(query.subquery()))
    ).one()
    rows = (
        await session.exec(
            query.order_by(col(ApplicationJob.created_at).desc())
            .offset(skip)
            .limit(limit)
        )
    ).all()
    return {"data": list(rows), "count": count}


def archive_path(name: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{32}\.zip", name):
        raise ValueError("Invalid archive identifier")
    return get_settings().WEBAPPS_ROOT.resolve() / "incoming" / name


def stage_upload(source: BinaryIO) -> str:
    """Copy an upload into private staging; never trust a client filename."""
    name = f"{uuid.uuid4().hex}.zip"
    destination = archive_path(name)
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        with destination.open("xb") as target:
            size = 0
            while chunk := source.read(1024 * 1024):
                size += len(chunk)
                if size > get_settings().MAX_ARCHIVE_BYTES:
                    raise DomainError(status_code=413, detail="Archive is too large")
                target.write(chunk)
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    return name


def release_path(app_id: str, generation: str) -> Path:
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", app_id) or not re.fullmatch(
        r"[0-9a-f]{32}", generation
    ):
        raise ValueError("Invalid release identifier")
    return get_settings().WEBAPPS_ROOT.resolve() / "releases" / app_id / generation


def github_release(repository: str) -> dict[str, Any]:
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        raise ValueError("Repository must use owner/repository notation")
    with httpx2.Client(timeout=30) as client:
        with resilience.request(
            client,
            f"https://api.github.com/repos/{repository}/releases/latest",
            headers={"Accept": "application/vnd.github+json"},
        ) as response:
            response.raise_for_status()
            response.read()
            release: dict[str, Any] = response.json()
            return release


def download_asset(url: str, destination: Path) -> None:
    # Only GitHub's release-download infrastructure is accepted, including redirects.
    allowed_hosts = {
        "github.com",
        "release-assets.githubusercontent.com",
        "objects.githubusercontent.com",
    }
    destination.parent.mkdir(parents=True, exist_ok=True)
    with httpx2.Client(timeout=60, follow_redirects=False) as client:
        for _ in range(6):
            parsed = httpx2.URL(url)
            if (
                parsed.scheme != "https"
                or parsed.host not in allowed_hosts
                or parsed.port not in (None, 443)
            ):
                raise ValueError("Unsupported release asset URL")
            with resilience.request(client, url) as response:
                if response.is_redirect:
                    url = str(response.url.join(response.headers["location"]))
                    continue
                response.raise_for_status()
                size = 0
                with destination.open("xb") as target:
                    for chunk in response.iter_bytes():
                        size += len(chunk)
                        if size > get_settings().MAX_ARCHIVE_BYTES:
                            raise ValueError("Archive exceeds the download size limit")
                        target.write(chunk)
                return
        raise ValueError("Too many download redirects")


def extract_release(archive: Path, target: Path, app: ApplicationRecord) -> None:
    """Extract regular ZIP files only, with traversal and resource limits."""
    settings = get_settings()
    target.mkdir(parents=True, exist_ok=False)
    with zipfile.ZipFile(archive) as source:
        members = source.infolist()
        if (
            len(members) > settings.MAX_ARCHIVE_FILES
            or sum(item.file_size for item in members) > settings.MAX_EXTRACTED_BYTES
        ):
            raise ValueError("Archive exceeds extraction limits")
        written = 0
        for member in members:
            raw = member.filename.rstrip("/")
            parts = PurePosixPath(raw).parts
            if (
                not raw
                or raw.startswith("/")
                or "\\" in raw
                or ":" in raw
                or ".." in parts
            ):
                raise ValueError("Unsafe archive path")
            mode = member.external_attr >> 16
            if stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR):
                raise ValueError("Archive links and special files are not supported")
            relative = PurePosixPath(raw)
            if app.strip_directory:
                try:
                    relative = relative.relative_to(app.strip_directory)
                except ValueError:
                    continue
            if str(relative) == ".":
                continue
            destination = target.joinpath(*relative.parts)
            if member.is_dir():
                destination.mkdir(parents=True, exist_ok=True)
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            with (
                source.open(member) as input_file,
                destination.open("xb") as output_file,
            ):
                while chunk := input_file.read(1024 * 1024):
                    written += len(chunk)
                    if written > settings.MAX_EXTRACTED_BYTES:
                        raise ValueError("Archive exceeds extraction limits")
                    output_file.write(chunk)
    if app.entry_pattern:
        matches = sorted(
            path
            for path in target.rglob("*")
            if path.is_file()
            and fnmatch.fnmatch(path.relative_to(target).as_posix(), app.entry_pattern)
        )
        if len(matches) != 1:
            raise ValueError("Entry pattern must match exactly one file")
        app.entrypoint = matches[0].relative_to(target).as_posix()
    if not (target / app.entrypoint).is_file():
        raise ValueError("Application entrypoint is missing")


class AppJobCancelled(RuntimeError):
    """Cooperative cancellation at a safe filesystem/transaction boundary."""


async def run_job(
    session: AsyncSession,
    job_id: str,
    progress: Callable[[int], Awaitable[bool]] | None = None,
    *,
    retry_attempt: int | None = None,
) -> None:
    """Claim once; prepare files outside DB transactions; activate with a revision guard.

    No automatic retries. Duplicate delivery is harmless. A killed worker can leave
    a running job requiring operator reconciliation; it must not be unlocked blindly.
    """
    claimed = await session.exec(
        update(ApplicationJob)
        .where(col(ApplicationJob.id) == job_id, col(ApplicationJob.status) == "queued")
        .values(status="running", started_at=time.time())
    )
    await session.commit()
    if not claimed.rowcount:
        return
    job = await session.get(ApplicationJob, job_id)
    if job is None:
        return
    app = await get_application(session, job.application_id)
    # Detach before filesystem/network work so no transaction spans the download.
    session.expunge(app)
    await session.commit()

    async def checkpoint(percent: int) -> None:
        if progress is not None and not await progress(percent):
            raise AppJobCancelled("Cancelled by administrator")

    prepared: list[Path] = []
    temporary_archive = archive_path(job.archive_name) if job.archive_name else None
    try:
        await checkpoint(5)
        values: dict[str, Any] = {"error": None}
        if job.operation == "rollback":
            if not app.previous_generation:
                raise ValueError("No rollback generation")
            target = release_path(app.id, app.previous_generation)
            # Entrypoint is stored per generation to support releases with different paths.
            entrypoint = (await to_thread((target / ".entrypoint").read_text)).strip()
            if not (await to_thread((target / entrypoint).is_file)):
                raise ValueError("Rollback entrypoint is missing")
            values.update(
                current_generation=app.previous_generation,
                previous_generation=app.current_generation,
                version=app.backup_version,
                backup_version=app.version,
                entrypoint=entrypoint,
                last_update=time.time(),
            )
        else:
            release = (
                await to_thread(github_release, app.repository)
                if app.install_method == "github_release"
                else await to_thread(repository_source.snapshot, app)
                if app.install_method == "github_repo_files"
                else None
            )
            if release is not None:
                version = release.get("tag_name")
                if not isinstance(version, str) or len(version) > 255:
                    raise ValueError("Invalid release version")
                values.update(latest_version=version, last_check=time.time())
            else:
                version = job.id
            if job.operation != "check":
                temporary_archive = archive_path(job.archive_name or f"{job.id}.zip")
                if release is not None and app.install_method == "github_repo_files":
                    await to_thread(
                        repository_source.download, app, release, temporary_archive
                    )
                elif release is not None:
                    assets = [
                        asset
                        for asset in release.get("assets", [])
                        if fnmatch.fnmatch(
                            asset.get("name", ""), app.asset_pattern or "*.zip"
                        )
                    ]
                    if len(assets) != 1:
                        raise ValueError(
                            "Asset pattern must match exactly one ZIP asset"
                        )
                    await to_thread(
                        download_asset,
                        assets[0]["browser_download_url"],
                        temporary_archive,
                    )
                await checkpoint(50)
                target = release_path(app.id, job.id)
                prepared.append(target)
                await to_thread(extract_release, temporary_archive, target, app)
                await to_thread((target / ".entrypoint").write_text, app.entrypoint)
                values.update(
                    current_generation=job.id,
                    previous_generation=app.current_generation,
                    version=version,
                    backup_version=app.version,
                    entrypoint=app.entrypoint,
                    last_update=time.time(),
                )
        await checkpoint(90)
        result = await session.exec(
            update(ApplicationRecord)
            .where(
                col(ApplicationRecord.id) == app.id,
                col(ApplicationRecord.revision) == job.application_revision,
            )
            .values(**values, revision=job.application_revision + 1)
        )
        if result.rowcount != 1:
            raise ValueError("Application configuration changed during the job")
        job.status = "succeeded"
        job.error = None
        job.finished_at = time.time()
        job.active_application_id = None
        session.add(job)
        stage_audit(
            session,
            f"apps.{job.operation}.succeeded",
            job.application_id,
            job_id=job.id,
        )
        # A connection failure during commit can have an ambiguous outcome.
        # Keep prepared files rather than risk deleting an activated release.
        prepared.clear()
        await session.commit()
    except Exception as exc:
        await session.rollback()
        # Reload after rollback; never dereference expired async ORM attributes.
        job = await session.get(ApplicationJob, job_id)
        if job is not None:
            if (
                job.operation == "check"
                and retry_attempt is not None
                and retry_attempt < resilience.get_settings().APP_CHECK_MAX_RETRIES
                and resilience.transient(exc)
            ):
                # Retain the unique active slot while the broker schedules a retry.
                job.status = "queued"
                job.error = resilience.reason(exc)
                session.add(job)
                await session.commit()
                raise resilience.RetryableCheck(exc, retry_attempt) from exc
            message = f"{type(exc).__name__}: {exc}"[:2000]
            job.status = "failed"
            outcome = "cancelled" if isinstance(exc, AppJobCancelled) else "failed"
            stage_audit(
                session,
                f"apps.{job.operation}.{outcome}",
                job.application_id,
                job_id=job.id,
                severity="WARNING" if outcome == "cancelled" else "ERROR",
            )
            job.error = message
            job.finished_at = time.time()
            job.active_application_id = None
            session.add(job)
            await session.exec(
                update(ApplicationRecord)
                .where(col(ApplicationRecord.id) == job.application_id)
                .values(error=message)
            )
            await session.commit()
        raise
    finally:
        if temporary_archive:
            try:
                await to_thread(temporary_archive.unlink, missing_ok=True)
            except OSError:
                logging.getLogger(__name__).warning(
                    "Application archive cleanup failed"
                )
        for directory in prepared:
            await to_thread(shutil.rmtree, directory, True)


def deletion_paths(app_id: str, archives: list[str]) -> list[Path]:
    """Capture immutable generation paths before deleting the catalog record."""
    root = get_settings().WEBAPPS_ROOT.resolve()
    releases = root / "releases" / app_id
    paths = []
    if releases.exists() and releases.resolve().is_relative_to(root / "releases"):
        for path in releases.iterdir():
            if re.fullmatch(r"[0-9a-f]{32}", path.name) and not path.is_symlink():
                paths.append(path)
    paths.extend(archive_path(name) for name in archives)
    return paths


def remove_deleted_files(paths: list[Path]) -> bool:
    failed = False
    for path in paths:
        try:
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)
        except FileNotFoundError:
            pass
        except OSError:
            failed = True
    return not failed


async def delete_application(
    session: AsyncSession,
    app_id: str,
    *,
    actor: str,
    client_ip: str,
) -> bool:
    app = (
        await session.exec(
            select(ApplicationRecord)
            .where(ApplicationRecord.id == app_id)
            .with_for_update()
        )
    ).first()
    if app is None:
        raise DomainError(status_code=404, detail="Application not found")
    await ensure_idle(session, app_id)
    jobs = (
        await session.exec(
            select(ApplicationJob).where(ApplicationJob.application_id == app_id)
        )
    ).all()
    paths = await to_thread(
        deletion_paths, app_id, [job.archive_name for job in jobs if job.archive_name]
    )
    permission_ids = select(rbac_models.Permission.id).where(
        col(rbac_models.Permission.key) == f"apps:launch:{app_id}"
    )
    await session.exec(
        delete(rbac_models.RolePermission).where(
            col(rbac_models.RolePermission.permission_id).in_(permission_ids)
        )
    )
    await session.exec(
        delete(rbac_models.UserPermission).where(
            col(rbac_models.UserPermission.permission_id).in_(permission_ids)
        )
    )
    await session.exec(
        delete(rbac_models.Permission).where(
            col(rbac_models.Permission.key) == f"apps:launch:{app_id}"
        )
    )
    await session.exec(
        delete(ApplicationJob).where(col(ApplicationJob.application_id) == app_id)
    )
    await session.delete(app)
    stage_audit(session, "apps.delete", app_id, actor=actor, client_ip=client_ip)
    await commit(session)
    # New apps can reuse a slug after commit. Only remove captured UUID generations,
    # never the entire slug directory, which may now contain a new installation.
    cleaned = await to_thread(remove_deleted_files, paths)
    if not cleaned:
        stage_audit(
            session,
            "apps.delete.cleanup_failed",
            app_id,
            actor=actor,
            client_ip=client_ip,
            severity="WARNING",
        )
        await commit(session)
    return cleaned
