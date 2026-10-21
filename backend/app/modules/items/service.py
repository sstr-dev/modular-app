import uuid
from typing import Any

from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import commit
from app.modules.items.exceptions import DomainError
from app.modules.items.models import Item
from app.modules.items.schemas import ItemCreate, ItemUpdate
from app.modules.users import models as users_models


async def create_item(
    *, session: AsyncSession, item_in: ItemCreate, owner_id: uuid.UUID
) -> Item:
    db_item = Item.model_validate(item_in, update={"owner_id": owner_id})
    session.add(db_item)
    await commit(session)
    await session.refresh(db_item)
    return db_item


async def handle_read_items(
    *, session: AsyncSession, current_user: users_models.User, skip: int, limit: int
) -> Any:
    """
    Retrieve items.
    """
    if current_user.is_superuser:
        count_statement = select(func.count()).select_from(Item)
        count = (await session.exec(count_statement)).one()
        statement = (
            select(Item).order_by(col(Item.created_at).desc()).offset(skip).limit(limit)
        )
        items = (await session.exec(statement)).all()
    else:
        count_statement = (
            select(func.count())
            .select_from(Item)
            .where(Item.owner_id == current_user.id)
        )
        count = (await session.exec(count_statement)).one()
        statement = (
            select(Item)
            .where(Item.owner_id == current_user.id)
            .order_by(col(Item.created_at).desc())
            .offset(skip)
            .limit(limit)
        )
        items = (await session.exec(statement)).all()
    items_public = list(items)
    return {"data": items_public, "count": count}


async def handle_read_item(
    *, session: AsyncSession, current_user: users_models.User, id: uuid.UUID
) -> Any:
    """
    Get item by ID.
    """
    item = await session.get(Item, id)
    if not item:
        raise DomainError(status_code=404, detail="Item not found")
    if not current_user.is_superuser and item.owner_id != current_user.id:
        raise DomainError(status_code=403, detail="Not enough permissions")
    return item


async def handle_create_item(
    *, session: AsyncSession, current_user: users_models.User, item_in: ItemCreate
) -> Any:
    """
    Create new item.
    """
    item = Item.model_validate(item_in, update={"owner_id": current_user.id})
    session.add(item)
    await commit(session)
    await session.refresh(item)
    return item


async def handle_update_item(
    *,
    session: AsyncSession,
    current_user: users_models.User,
    id: uuid.UUID,
    item_in: ItemUpdate,
) -> Any:
    """
    Update an item.
    """
    item = await handle_read_item(session=session, current_user=current_user, id=id)
    update_dict = item_in.model_dump(exclude_unset=True)
    item.sqlmodel_update(update_dict)
    session.add(item)
    await commit(session)
    await session.refresh(item)
    return item


async def handle_delete_item(
    *, session: AsyncSession, current_user: users_models.User, id: uuid.UUID
) -> dict[str, Any]:
    """
    Delete an item.
    """
    item = await handle_read_item(session=session, current_user=current_user, id=id)
    await session.delete(item)
    await commit(session)
    return {"message": "Item deleted successfully"}
