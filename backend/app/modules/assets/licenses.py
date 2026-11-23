"""Software products, licenses and their seat assignments.

License keys are stored encrypted (`DB_ENC_KEY`) and only returned by a
separate endpoint that needs assets:manage; lists show `has_key`.
"""

import uuid
from typing import Any

from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import commit
from app.core.datetime import get_datetime_utc
from app.core.encryption import decrypt_db_secret, encrypt_db_secret
from app.core.exceptions import DomainError
from app.modules.assets import attachments
from app.modules.assets.fields import validate_values
from app.modules.assets.models import (
    Asset,
    Company,
    LicenseAssignment,
    Person,
    SoftwareLicense,
    SoftwareProduct,
)
from app.modules.assets.schemas import (
    AssignmentCreate,
    LicenseCreate,
    LicenseUpdate,
    SoftwareProductFields,
)
from app.modules.assets.service import field_definitions
from app.modules.audit.service import write_audit_log
from app.modules.users.models import User


async def _require(session: AsyncSession, model: Any, item_id: Any, label: str) -> None:
    if item_id is not None and await session.get(model, item_id) is None:
        raise DomainError(status_code=422, detail=f"{label} does not exist")


# Products


async def list_products(
    session: AsyncSession, q: str | None, skip: int, limit: int
) -> dict[str, Any]:
    counts = (
        select(SoftwareLicense.product_id, func.count().label("licenses"))
        .group_by(col(SoftwareLicense.product_id))
        .subquery()
    )
    conditions = []
    if q:
        conditions.append(func.lower(SoftwareProduct.name).like(f"%{q.lower()}%"))
    total = (
        await session.exec(
            select(func.count()).select_from(SoftwareProduct).where(*conditions)
        )
    ).one()
    rows = (
        await session.exec(
            select(SoftwareProduct, Company.name, func.coalesce(counts.c.licenses, 0))
            .outerjoin(Company, col(Company.id) == SoftwareProduct.manufacturer_id)
            .outerjoin(counts, counts.c.product_id == SoftwareProduct.id)
            .where(*conditions)
            .order_by(func.lower(SoftwareProduct.name))
            .offset(skip)
            .limit(limit)
        )
    ).all()
    return {
        "data": [
            {**product.model_dump(), "manufacturer_name": maker, "license_count": n}
            for product, maker, n in rows
        ],
        "count": total,
    }


async def save_product(
    session: AsyncSession, product_id: uuid.UUID | None, body: SoftwareProductFields
) -> dict[str, Any]:
    await _require(session, Company, body.manufacturer_id, "Manufacturer")
    product = await session.get(SoftwareProduct, product_id) if product_id else None
    if product_id and product is None:
        raise DomainError(status_code=404, detail="Product not found")
    if product is None:
        product = SoftwareProduct(name=body.name)
        session.add(product)
    for key, value in body.model_dump().items():
        setattr(product, key, value)
    product.match_patterns = [
        item.strip() for item in body.match_patterns if item.strip()
    ]
    product.updated_at = get_datetime_utc()
    await commit(session)
    maker = (
        await session.get(Company, product.manufacturer_id)
        if product.manufacturer_id
        else None
    )
    count = (
        await session.exec(
            select(func.count())
            .select_from(SoftwareLicense)
            .where(col(SoftwareLicense.product_id) == product.id)
        )
    ).one()
    return {
        **product.model_dump(),
        "manufacturer_name": maker.name if maker else None,
        "license_count": count,
    }


async def delete_product(session: AsyncSession, product_id: uuid.UUID) -> None:
    product = await session.get(SoftwareProduct, product_id)
    if product is None:
        raise DomainError(status_code=404, detail="Product not found")
    used = (
        await session.exec(
            select(func.count())
            .select_from(SoftwareLicense)
            .where(col(SoftwareLicense.product_id) == product_id)
        )
    ).one()
    if used:
        raise DomainError(status_code=409, detail=f"Product is used by {used} licenses")
    await session.delete(product)
    await commit(session)


# Licenses


def _used_seats() -> Any:
    return (
        select(LicenseAssignment.license_id, func.count().label("used"))
        .group_by(col(LicenseAssignment.license_id))
        .subquery()
    )


def _public(
    license_: SoftwareLicense, product: str | None, used: int
) -> dict[str, Any]:
    data = license_.model_dump(exclude={"license_key"})
    return {
        **data,
        "cost": float(license_.cost) if license_.cost is not None else None,
        "product_name": product,
        "used_seats": used,
        "has_key": bool(license_.license_key),
    }


async def list_licenses(
    session: AsyncSession,
    *,
    q: str | None = None,
    product_id: uuid.UUID | None = None,
    asset_id: uuid.UUID | None = None,
    person_id: uuid.UUID | None = None,
    skip: int = 0,
    limit: int = 50,
) -> dict[str, Any]:
    used = _used_seats()
    conditions: list[Any] = []
    if q:
        pattern = f"%{q.lower()}%"
        conditions.append(
            func.lower(SoftwareLicense.name).like(pattern)
            | func.lower(func.coalesce(SoftwareProduct.name, "")).like(pattern)
        )
    if product_id:
        conditions.append(col(SoftwareLicense.product_id) == product_id)
    for column, value in (
        (LicenseAssignment.asset_id, asset_id),
        (LicenseAssignment.person_id, person_id),
    ):
        if value:
            conditions.append(
                col(SoftwareLicense.id).in_(
                    select(LicenseAssignment.license_id).where(col(column) == value)
                )
            )
    statement = (
        select(SoftwareLicense, SoftwareProduct.name, func.coalesce(used.c.used, 0))
        .outerjoin(
            SoftwareProduct, col(SoftwareProduct.id) == SoftwareLicense.product_id
        )
        .outerjoin(used, used.c.license_id == SoftwareLicense.id)
        .where(*conditions)
    )
    total = (
        await session.exec(select(func.count()).select_from(statement.subquery()))
    ).one()
    rows = (
        await session.exec(
            statement.order_by(
                func.lower(SoftwareLicense.name), col(SoftwareLicense.id)
            )
            .offset(skip)
            .limit(limit)
        )
    ).all()
    return {"data": [_public(*row) for row in rows], "count": total}


async def get_license(session: AsyncSession, license_id: uuid.UUID) -> dict[str, Any]:
    used = _used_seats()
    row = (
        await session.exec(
            select(SoftwareLicense, SoftwareProduct.name, func.coalesce(used.c.used, 0))
            .outerjoin(
                SoftwareProduct, col(SoftwareProduct.id) == SoftwareLicense.product_id
            )
            .outerjoin(used, used.c.license_id == SoftwareLicense.id)
            .where(col(SoftwareLicense.id) == license_id)
        )
    ).first()
    if row is None:
        raise DomainError(status_code=404, detail="License not found")
    return _public(*row)


async def _values(
    session: AsyncSession, body: LicenseCreate | LicenseUpdate
) -> dict[str, Any]:
    await _require(session, SoftwareProduct, body.product_id, "Product")
    await _require(session, Company, body.supplier_id, "Supplier")
    values = body.model_dump(exclude={"license_key", "remove_key"})
    values["extra_fields"] = validate_values(
        await field_definitions(session, "license"), body.extra_fields
    )
    return values


async def create_license(
    session: AsyncSession, body: LicenseCreate, actor: User
) -> dict[str, Any]:
    license_ = SoftwareLicense(**await _values(session, body))
    if body.license_key:
        license_.license_key = encrypt_db_secret(body.license_key)
    session.add(license_)
    await write_audit_log(
        session, actor.email, "assets.license.create", message=body.name
    )
    await commit(session)
    return await get_license(session, license_.id)


async def update_license(
    session: AsyncSession, license_id: uuid.UUID, body: LicenseUpdate, actor: User
) -> dict[str, Any]:
    license_ = await session.get(SoftwareLicense, license_id)
    if license_ is None:
        raise DomainError(status_code=404, detail="License not found")
    values = await _values(session, body)
    if values["expires_date"] != license_.expires_date:
        license_.expiry_notified_date = None
    for key, value in values.items():
        setattr(license_, key, value)
    if body.license_key or body.remove_key:
        license_.license_key = (
            encrypt_db_secret(body.license_key) if body.license_key else None
        )
        await write_audit_log(
            session, actor.email, "assets.license.key_changed", message=license_.name
        )
    license_.updated_at = get_datetime_utc()
    await commit(session)
    return await get_license(session, license_id)


async def license_key(
    session: AsyncSession, license_id: uuid.UUID, actor: User
) -> dict[str, Any]:
    license_ = await session.get(SoftwareLicense, license_id)
    if license_ is None:
        raise DomainError(status_code=404, detail="License not found")
    # Reading a key is recorded; the key itself never goes to the log.
    await write_audit_log(
        session, actor.email, "assets.license.key_read", message=license_.name
    )
    await commit(session)
    return {
        "license_key": decrypt_db_secret(license_.license_key)
        if license_.license_key
        else None
    }


async def delete_license(
    session: AsyncSession, license_id: uuid.UUID, actor: User
) -> None:
    license_ = await session.get(SoftwareLicense, license_id)
    if license_ is None:
        raise DomainError(status_code=404, detail="License not found")
    orphans = await attachments.collect_orphans(session, "license", license_id)
    await session.delete(license_)
    await write_audit_log(
        session, actor.email, "assets.license.delete", message=license_.name
    )
    await commit(session)
    await attachments.purge_orphans(session, orphans)


# Assignments


async def list_assignments(
    session: AsyncSession,
    *,
    license_id: uuid.UUID | None = None,
    asset_id: uuid.UUID | None = None,
    person_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    conditions = []
    for column, value in (
        (LicenseAssignment.license_id, license_id),
        (LicenseAssignment.asset_id, asset_id),
        (LicenseAssignment.person_id, person_id),
    ):
        if value:
            conditions.append(col(column) == value)
    rows = (
        await session.exec(
            select(
                LicenseAssignment, SoftwareLicense.name, Asset.name, Person.display_name
            )
            .join(
                SoftwareLicense, col(SoftwareLicense.id) == LicenseAssignment.license_id
            )
            .outerjoin(Asset, col(Asset.id) == LicenseAssignment.asset_id)
            .outerjoin(Person, col(Person.id) == LicenseAssignment.person_id)
            .where(*conditions)
            .order_by(col(LicenseAssignment.assigned_at))
        )
    ).all()
    return {
        "data": [
            {
                **assignment.model_dump(),
                "license_name": license_name,
                "asset_name": asset_name,
                "person_name": person_name,
            }
            for assignment, license_name, asset_name, person_name in rows
        ]
    }


async def assign(
    session: AsyncSession, license_id: uuid.UUID, body: AssignmentCreate, actor: User
) -> dict[str, Any]:
    license_ = await session.get(SoftwareLicense, license_id)
    if license_ is None:
        raise DomainError(status_code=404, detail="License not found")
    await _require(session, Asset, body.asset_id, "Asset")
    await _require(session, Person, body.person_id, "Person")
    column = (
        LicenseAssignment.asset_id if body.asset_id else LicenseAssignment.person_id
    )
    duplicate = (
        await session.exec(
            select(LicenseAssignment.id).where(
                col(LicenseAssignment.license_id) == license_id,
                col(column) == (body.asset_id or body.person_id),
            )
        )
    ).first()
    if duplicate:
        raise DomainError(status_code=409, detail="Already assigned")
    used = (
        await session.exec(
            select(func.count())
            .select_from(LicenseAssignment)
            .where(col(LicenseAssignment.license_id) == license_id)
        )
    ).one()
    if license_.seats is not None and used >= license_.seats:
        raise DomainError(
            status_code=409, detail=f"All {license_.seats} seats are in use"
        )
    assignment = LicenseAssignment(
        license_id=license_id,
        asset_id=body.asset_id,
        person_id=body.person_id,
        note=body.note,
        assigned_by_id=actor.id,
    )
    session.add(assignment)
    await commit(session)
    data = await list_assignments(session, license_id=license_id)
    return next(item for item in data["data"] if item["id"] == assignment.id)


async def unassign(session: AsyncSession, assignment_id: uuid.UUID) -> None:
    assignment = await session.get(LicenseAssignment, assignment_id)
    if assignment is None:
        raise DomainError(status_code=404, detail="Assignment not found")
    await session.delete(assignment)
    await commit(session)
