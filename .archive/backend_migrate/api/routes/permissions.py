from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.exc import IntegrityError
from sqlmodel import func, select

from app.api.deps import SessionDep, get_current_active_superuser
from app.models import (
    Message,
    Permission,
    PermissionCreate,
    PermissionPublic,
    PermissionsPublic,
    PermissionUpdate,
)

router = APIRouter(
    prefix="/permissions",
    tags=["permissions"],
    dependencies=[Depends(get_current_active_superuser)],
)


@router.get("/", response_model=PermissionsPublic)
async def read_permissions(
    session: SessionDep,
    skip: Annotated[int, Query(ge=0, description="Number of records to skip.")] = 0,
    limit: Annotated[int, Query(ge=1, le=200, description="Maximum number of records to return.")] = 100,
) -> PermissionsPublic:
    """List permissions ordered by ID, including the total count before pagination.

    Requires an active superuser.
    """
    count = (await session.exec(select(func.count()).select_from(Permission))).one()
    records = (await session.exec(select(Permission).order_by(Permission.id).offset(skip).limit(limit))).all()
    return PermissionsPublic(
        data=[PermissionPublic.model_validate(record) for record in records], count=count
    )


@router.post("/", response_model=PermissionPublic, status_code=201)
async def create_permission(session: SessionDep, body: PermissionCreate) -> Permission:
    """Create a permission. Requires an active superuser.

    Duplicate keys return 409. New records are not system records.
    Supplying is_system or unknown fields returns 422.
    """
    record = Permission.model_validate(body)
    session.add(record)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(status_code=409, detail="Permission key already exists")
    await session.refresh(record)
    return record


@router.get("/{permission_id}", response_model=PermissionPublic)
async def read_permission(session: SessionDep, permission_id: int) -> Permission:
    """Retrieve a permission by ID. Requires an active superuser.

    Returns 404 if the permission does not exist.
    """
    record = await session.get(Permission, permission_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Permission not found")
    return record


@router.patch("/{permission_id}", response_model=PermissionPublic)
async def update_permission(
    session: SessionDep, permission_id: int, body: PermissionUpdate
) -> Permission:
    """Partially update a permission. Requires an active superuser.

    Omitted fields remain unchanged. Description and category may be cleared with null.
    Key cannot be null. Supplying is_system or unknown fields returns 422.
    Returns 404 for an unknown ID or 409 for a duplicate key.
    """
    record = await read_permission(session, permission_id)
    changes = body.model_dump(exclude_unset=True)
    if "key" in changes and changes["key"] is None:
        raise HTTPException(status_code=422, detail="Required fields cannot be null")
    record.sqlmodel_update(changes)
    session.add(record)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(status_code=409, detail="Permission key already exists")
    await session.refresh(record)
    return record


@router.delete("/{permission_id}", response_model=Message)
async def delete_permission(session: SessionDep, permission_id: int) -> Message:
    """Delete a permission and its assignments. Requires an active superuser.

    Related users and roles are preserved. Returns 404 for an unknown ID.
    """
    record = await read_permission(session, permission_id)
    await session.delete(record)
    await session.commit()
    return Message(message="Permission deleted")
