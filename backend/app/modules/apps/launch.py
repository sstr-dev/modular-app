"""App-scoped launch capabilities; local HTML is always served sandboxed."""

from asyncio import to_thread
from pathlib import Path
from typing import Any
from urllib.parse import quote

from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import get_app_settings
from app.core.exceptions import DomainError
from app.modules.apps import service, sessions
from app.modules.apps.config import get_settings
from app.modules.apps.models import ApplicationRecord
from app.modules.apps.schemas import (
    ApplicationLaunch,
    ApplicationMenuItem,
    ApplicationPublic,
)
from app.modules.rbac import service as rbac_service
from app.modules.users.models import User


def menu_item(app: ApplicationRecord) -> ApplicationMenuItem:
    return ApplicationMenuItem.model_validate(
        {
            **app.model_dump(),
            "ready": bool(
                app.url if app.install_method == "external" else app.current_generation
            ),
        }
    )


async def menu(
    session: AsyncSession, user: User, skip: int, limit: int
) -> dict[str, Any]:
    keys = await rbac_service.get_user_permission_keys(session=session, user_id=user.id)
    query = select(ApplicationRecord).where(col(ApplicationRecord.is_enabled).is_(True))
    if not user.is_superuser and "apps:launch:*" not in keys:
        allowed = [
            key.removeprefix("apps:launch:")
            for key in keys
            if key.startswith("apps:launch:")
        ]
        query = query.where(
            col(ApplicationRecord.public_access).is_(True)
            | col(ApplicationRecord.id).in_(allowed)
        )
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
    return {"data": [menu_item(app) for app in records], "count": count}


async def authorized_app(
    session: AsyncSession, user: User, app_id: str
) -> ApplicationRecord:
    if not user.is_active:
        raise DomainError(status_code=403, detail="Inactive user")
    app = await service.get_application(session, app_id)
    if not user.is_superuser and not app.public_access:
        keys = await rbac_service.get_user_permission_keys(
            session=session, user_id=user.id
        )
        if "apps:read" not in keys or not (
            {f"apps:launch:{app_id}", "apps:launch:*"} & keys
        ):
            raise DomainError(
                status_code=403, detail="Application launch permission required"
            )
    if not app.is_enabled:
        raise DomainError(status_code=404, detail="Application is disabled")
    return app


async def issue(session: AsyncSession, user: User, app_id: str) -> ApplicationLaunch:
    app = await authorized_app(session, user, app_id)
    if not menu_item(app).ready:
        raise DomainError(
            status_code=409, detail="Application has no installed release"
        )
    if app.install_method == "external":
        return ApplicationLaunch(**menu_item(app).model_dump(), url=app.url)
    if app.public_access:
        url = ApplicationPublic.model_validate(app).public_url
        assert url is not None
        return ApplicationLaunch(**menu_item(app).model_dump(), url=url)
    ticket, expires = await sessions.create(
        sessions.AppSession(
            user_id=user.id,
            app_id=app.id,
            generation=app.current_generation or "",
            revision=app.revision,
        )
    )
    prefix = get_app_settings().API_V1_STR
    url = f"{prefix}/apps/{app.id}/content/{ticket}/{quote(app.entrypoint, safe='/')}"
    return ApplicationLaunch(
        **menu_item(app).model_dump(), url=url, expires_at=expires, session_token=ticket
    )


def resolve_asset(app: ApplicationRecord, asset_path: str) -> Path:
    if (
        not asset_path
        or "\\" in asset_path
        or any(part in {"", ".", "..", ".entrypoint"} for part in asset_path.split("/"))
    ):
        raise DomainError(status_code=404, detail="Application file not found")
    if any(ord(char) < 32 for char in asset_path):
        raise DomainError(status_code=404, detail="Application file not found")
    root = service.release_path(app.id, app.current_generation or "").resolve()
    if not root.is_relative_to(get_settings().WEBAPPS_ROOT.resolve() / "releases"):
        raise DomainError(status_code=404, detail="Application file not found")
    path = (root / asset_path).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise DomainError(status_code=404, detail="Application file not found")
    return path


async def session_app(
    session: AsyncSession, app_id: str, ticket: str, owner: User | None = None
) -> ApplicationRecord:
    record = await sessions.read(ticket)
    if record.app_id != app_id or (owner is not None and record.user_id != owner.id):
        raise DomainError(status_code=403, detail="Application session does not match")
    user = owner if owner is not None else await session.get(User, record.user_id)
    if user is None:
        raise DomainError(status_code=403, detail="Application access revoked")
    app = await authorized_app(session, user, app_id)
    if (
        app.install_method == "external"
        or app.current_generation != record.generation
        or app.revision != record.revision
    ):
        raise DomainError(
            status_code=403, detail="Application release changed; reopen the app"
        )
    return app


async def renew(session: AsyncSession, user: User, app_id: str, ticket: str) -> int:
    await session_app(session, app_id, ticket, owner=user)
    return await sessions.extend(ticket)


async def asset(
    session: AsyncSession, app_id: str, ticket: str, asset_path: str
) -> tuple[Path, bool]:
    app = await session_app(session, app_id, ticket)
    return await to_thread(resolve_asset, app, asset_path), app.trusted_content


async def public_asset(
    session: AsyncSession, app_id: str, asset_path: str
) -> tuple[Path, bool]:
    app = await service.get_application(session, app_id)
    if (
        not app.public_access
        or not app.is_enabled
        or app.install_method == "external"
        or not app.current_generation
    ):
        raise DomainError(status_code=404, detail="Public application not found")
    return await to_thread(resolve_asset, app, asset_path), app.trusted_content
