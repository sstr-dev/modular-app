from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response

from app.core.database import commit
from app.core.dependencies import SessionDep
from app.core.schemas import ErrorResponse
from app.core.storage.integrity import StorageIntegrity, inspect_storage
from app.core.storage.status import StorageStatus, storage_status
from app.modules.app_settings import sections
from app.modules.app_settings.models import AppSettings
from app.modules.app_settings.schemas import AppSettingsValues
from app.modules.app_settings.service import read_settings
from app.modules.audit.models import AuditLog
from app.modules.audit.service import write_audit_log
from app.modules.auth.dependencies import get_current_active_superuser
from app.modules.users.models import User

router = APIRouter(prefix="/app-settings", tags=["settings"])
Admin = Annotated[User, Depends(get_current_active_superuser)]


@router.get("/public-info", response_model=AppSettingsValues)
async def public_info(session: SessionDep, response: Response) -> Any:
    response.headers["Cache-Control"] = "no-store"
    return await read_settings(session)


@router.get("", response_model=AppSettingsValues)
async def get_settings(session: SessionDep, _user: Admin) -> Any:
    return await read_settings(session)


@router.put("", response_model=AppSettingsValues)
async def update_settings(
    body: AppSettingsValues, session: SessionDep, user: Admin
) -> Any:
    settings = await session.get(AppSettings, 1) or AppSettings()
    for key, value in body.model_dump(mode="json").items():
        setattr(settings, key, value)
    session.add(settings)
    session.add(
        AuditLog(
            username=user.email,
            action="app_settings.updated",
            message="Application settings updated",
        )
    )
    await commit(session)
    return settings


@router.get("/sections", response_model=list[sections.SettingsSection])
async def list_sections(session: SessionDep, _user: Admin) -> Any:
    """Module settings for the settings page tabs."""
    return [await sections.view(section, session) for section in sections.sections()]


@router.put("/sections/{key}", response_model=sections.SettingsSection)
async def update_section(
    key: str, body: sections.SectionUpdate, session: SessionDep, user: Admin
) -> Any:
    try:
        section = sections.get_section(key)
        changed = await sections.update(session, section, body, user.email)
        session.add(
            AuditLog(
                username=user.email,
                action="module_settings.updated",
                message=f"{section.label} settings updated"
                + (f": {', '.join(changed)}" if changed else ""),
            )
        )
        await commit(session)
    finally:
        sections.invalidate(key)
    return await sections.view(section, session)


@router.post("/sections/{key}/test", response_model=sections.SectionTestResult)
async def test_section(key: str, session: SessionDep, user: Admin) -> Any:
    """Test the saved settings, e.g. the connection to an external service."""
    return await sections.run_test(sections.get_section(key), session, user.email)


@router.get("/storage", response_model=StorageStatus)
async def read_storage(_user: Admin) -> StorageStatus:
    """Storage backend, usage per namespace and free space (read-only)."""
    return await storage_status()


@router.get(
    "/storage/integrity",
    response_model=StorageIntegrity,
    summary="Check storage references and contents",
    responses={403: {"model": ErrorResponse}},
)
async def read_storage_integrity(
    session: SessionDep, _user: Admin, verify_hashes: bool = False
) -> StorageIntegrity:
    """Report missing and orphaned files; optionally verify bounded content hashes."""
    return await inspect_storage(session, verify_hashes=verify_hashes)


@router.post(
    "/storage/integrity/cleanup",
    response_model=StorageIntegrity,
    summary="Remove old unreferenced storage blobs",
    responses={403: {"model": ErrorResponse}},
)
async def cleanup_storage_integrity(
    session: SessionDep, user: Admin
) -> StorageIntegrity:
    """Recheck references and remove orphans older than one hour; audit totals only."""
    username = user.email
    result = await inspect_storage(session, cleanup=True)
    count = sum(item.removed for item in result.namespaces)
    size = sum(item.removed_bytes for item in result.namespaces)
    await write_audit_log(
        session,
        username,
        "storage.orphans_removed",
        message=f"Removed {count} orphaned blobs ({size} bytes)",
    )
    return result
