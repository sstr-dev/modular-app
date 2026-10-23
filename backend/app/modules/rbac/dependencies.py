"""Permission checks for authenticated users, cached per request by FastAPI."""

from collections.abc import Callable, Coroutine
from typing import Annotated, Any

from fastapi import Depends, HTTPException, status

from app.core.dependencies import SessionDep
from app.modules.auth.dependencies import CurrentUser
from app.modules.rbac import service
from app.modules.users import models as users_models


async def get_current_permission_keys(
    current_user: CurrentUser, session: SessionDep
) -> frozenset[str]:
    """Load effective keys once per request; superusers need no assignments."""
    if current_user.is_superuser:
        return frozenset()
    return await service.get_user_permission_keys(
        session=session, user_id=current_user.id
    )


PermissionKeysDep = Annotated[frozenset[str], Depends(get_current_permission_keys)]


def require_permission(
    permission: str,
) -> Callable[..., Coroutine[Any, Any, users_models.User]]:
    """Require a permission key, supporting apps:launch:* for app launch rights.

    Authentication and API-key restrictions run through CurrentUser first.
    Superusers bypass the permission lookup, but not those restrictions.
    Resource ownership must still be checked by the domain service.
    """
    if not permission or permission != permission.strip():
        raise ValueError(
            "A non-empty permission key without surrounding whitespace is required"
        )

    async def check_permission(
        current_user: CurrentUser, permission_keys: PermissionKeysDep
    ) -> users_models.User:
        launch_all = (
            permission.startswith("apps:launch:")
            and len(permission) > len("apps:launch:")
            and "apps:launch:*" in permission_keys
        )
        if (
            not current_user.is_superuser
            and permission not in permission_keys
            and not launch_all
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="The user doesn't have the required permission",
            )
        return current_user

    return check_permission
