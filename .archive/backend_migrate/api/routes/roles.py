from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.exc import IntegrityError
from sqlmodel import func, select

from app.api.deps import SessionDep, get_current_active_superuser
from app.models import Message, Role, RoleCreate, RolePublic, RolesPublic, RoleUpdate

router = APIRouter(
    prefix="/roles",
    tags=["roles"],
    dependencies=[Depends(get_current_active_superuser)],
)


@router.get("/", response_model=RolesPublic)
async def read_roles(
    session: SessionDep,
    skip: Annotated[int, Query(ge=0, description="Number of records to skip.")] = 0,
    limit: Annotated[int, Query(ge=1, le=200, description="Maximum number of records to return.")] = 100,
) -> RolesPublic:
    """List roles ordered by ID, including the total count before pagination.

    Requires an active superuser.
    """
    count = (await session.exec(select(func.count()).select_from(Role))).one()
    records = (await session.exec(select(Role).order_by(Role.id).offset(skip).limit(limit))).all()
    return RolesPublic(
        data=[RolePublic.model_validate(record) for record in records], count=count
    )


@router.post("/", response_model=RolePublic, status_code=201)
async def create_role(session: SessionDep, body: RoleCreate) -> Role:
    """Create a role. Requires an active superuser.

    Duplicate keys return 409. New records are not system records.
    Supplying is_system or unknown fields returns 422.
    """
    record = Role.model_validate(body)
    session.add(record)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(status_code=409, detail="Role key already exists")
    await session.refresh(record)
    return record


@router.get("/{role_id}", response_model=RolePublic)
async def read_role(session: SessionDep, role_id: int) -> Role:
    """Retrieve a role by ID. Requires an active superuser.

    Returns 404 if the role does not exist.
    """
    record = await session.get(Role, role_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Role not found")
    return record


@router.patch("/{role_id}", response_model=RolePublic)
async def update_role(
    session: SessionDep, role_id: int, body: RoleUpdate
) -> Role:
    """Partially update a role. Requires an active superuser.

    Omitted fields remain unchanged. Description may be cleared with null.
    Key and name cannot be null. Supplying is_system or unknown fields returns 422.
    Returns 404 for an unknown ID or 409 for a duplicate key.
    """
    record = await read_role(session, role_id)
    changes = body.model_dump(exclude_unset=True)
    if any(changes[field] is None for field in ("key", "name") if field in changes):
        raise HTTPException(status_code=422, detail="Required fields cannot be null")
    record.sqlmodel_update(changes)
    session.add(record)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(status_code=409, detail="Role key already exists")
    await session.refresh(record)
    return record


@router.delete("/{role_id}", response_model=Message)
async def delete_role(session: SessionDep, role_id: int) -> Message:
    """Delete a role and its assignments. Requires an active superuser.

    Related users and permissions are preserved. Returns 404 for an unknown ID.
    """
    record = await read_role(session, role_id)
    await session.delete(record)
    await session.commit()
    return Message(message="Role deleted")
