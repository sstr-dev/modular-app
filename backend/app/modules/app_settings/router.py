from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response

from app.core.database import commit
from app.core.dependencies import SessionDep
from app.core.exceptions import DomainError
from app.core.storage.status import StorageStatus, storage_status
from app.modules.app_settings import sections
from app.modules.app_settings.models import AppSettings
from app.modules.app_settings.schemas import AppSettingsValues
from app.modules.app_settings.service import read_settings
from app.modules.audit.models import AuditLog
from app.modules.auth.dependencies import get_current_active_superuser
from app.modules.users.models import User

router = APIRouter(prefix="/app-settings", tags=["settings"])
Admin = Annotated[User, Depends(get_current_active_superuser)]


@router.get("/public-info", response_model=AppSettingsValues)
async def public_info(session: SessionDep, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await read_settings(session)


@router.get("", response_model=AppSettingsValues)
async def get_settings(session: SessionDep, _user: Admin):
    return await read_settings(session)


@router.put("", response_model=AppSettingsValues)
async def update_settings(body: AppSettingsValues, session: SessionDep, user: Admin):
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
    try:
        await commit(session)
    except DomainError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc
    return settings


@router.get("/sections", response_model=list[sections.SettingsSection])
async def list_sections(session: SessionDep, _user: Admin):
    """Module settings for the settings page tabs."""
    return [await sections.view(section, session) for section in sections.sections()]


@router.put("/sections/{key}", response_model=sections.SettingsSection)
async def update_section(
    key: str, body: sections.SectionUpdate, session: SessionDep, user: Admin
):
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
    except DomainError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc
    finally:
        sections.invalidate(key)
    return await sections.view(section, session)


@router.post("/sections/{key}/test", response_model=sections.SectionTestResult)
async def test_section(key: str, session: SessionDep, user: Admin):
    """Test the saved settings, e.g. the connection to an external service."""
    try:
        return await sections.run_test(sections.get_section(key), session, user.email)
    except DomainError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc


@router.get("/storage", response_model=StorageStatus)
async def read_storage(_user: Admin) -> StorageStatus:
    """Storage backend, usage per namespace and free space (read-only)."""
    return await storage_status()
