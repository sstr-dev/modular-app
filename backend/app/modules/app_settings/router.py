from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response

from app.core.database import commit
from app.core.dependencies import SessionDep
from app.core.exceptions import DomainError
from app.modules.app_settings.models import AppSettings
from app.modules.app_settings.schemas import AppSettingsValues
from app.modules.app_settings.service import read_settings
from app.modules.audit.models import AuditLog
from app.modules.auth.dependencies import get_current_active_superuser
from app.modules.users.models import User

router = APIRouter(prefix="/app-settings", tags=["app-settings"])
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
