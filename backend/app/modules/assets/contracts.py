"""Contracts and their lines (as on the invoice).

Costs are the sum of active lines: quantity × unit price, converted to a
month (quarterly ÷ 3, yearly ÷ 12); one-off lines count separately and usage
lines (unknown amount) not at all. Prices are net; taxes and discounts are not
modelled. For auto-renewing contracts the running term is rolled forward from
the stored end date; the notice date is that end minus the notice period.
"""

import calendar
import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.database import commit
from app.core.datetime import get_datetime_utc
from app.core.exceptions import DomainError
from app.modules.assets import attachments
from app.modules.assets.fields import validate_values
from app.modules.assets.models import (
    Asset,
    Company,
    Contract,
    ContractItem,
    Person,
    Service,
    SoftwareLicense,
)
from app.modules.assets.schemas import ContractFields, ContractItemFields
from app.modules.assets.service import field_definitions
from app.modules.audit.service import write_audit_log
from app.modules.users.models import User

PER_MONTH = {"monthly": Decimal(1), "quarterly": Decimal(3), "yearly": Decimal(12)}
MAX_RENEWALS = 600


def add_months(day: date, months: int) -> date:
    month = day.month - 1 + months
    year = day.year + month // 12
    month = month % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def current_end(contract: Contract, today: date) -> date | None:
    """End of the running term; auto-renewal rolls the end date forward."""
    end = contract.end_date
    if end is None:
        return None
    if contract.auto_renew and contract.renewal_months and contract.status == "active":
        for _ in range(MAX_RENEWALS):
            if end >= today:
                break
            end = add_months(end, contract.renewal_months)
    return end


def notice_date(contract: Contract, today: date) -> date | None:
    end = current_end(contract, today)
    if end is None or contract.notice_period_days is None:
        return None
    return date.fromordinal(end.toordinal() - contract.notice_period_days)


def _active(item: ContractItem, today: date) -> bool:
    return (item.start_date is None or item.start_date <= today) and (
        item.end_date is None or item.end_date >= today
    )


def _monthly(item: ContractItem) -> Decimal | None:
    if item.unit_price is None or item.billing_period not in PER_MONTH:
        return None
    return item.quantity * item.unit_price / PER_MONTH[item.billing_period]


async def _items(
    session: AsyncSession, contract_ids: list[uuid.UUID], today: date
) -> dict[uuid.UUID, list[dict[str, Any]]]:
    rows = (
        await session.exec(
            select(ContractItem, Asset.name, SoftwareLicense.name, Service.name)
            .outerjoin(Asset, col(Asset.id) == ContractItem.asset_id)
            .outerjoin(
                SoftwareLicense, col(SoftwareLicense.id) == ContractItem.license_id
            )
            .outerjoin(Service, col(Service.id) == ContractItem.service_id)
            .where(col(ContractItem.contract_id).in_(contract_ids))
            .order_by(col(ContractItem.sort_order), func.lower(ContractItem.name))
        )
    ).all()
    result: dict[uuid.UUID, list[dict[str, Any]]] = {}
    for item, asset, license_name, service_name in rows:
        monthly = _monthly(item)
        result.setdefault(item.contract_id, []).append(
            {
                **item.model_dump(),
                "quantity": float(item.quantity),
                "unit_price": float(item.unit_price)
                if item.unit_price is not None
                else None,
                "capacity": float(item.capacity) if item.capacity is not None else None,
                "asset_name": asset,
                "license_name": license_name,
                "service_name": service_name,
                "active": _active(item, today),
                "monthly_cost": round(float(monthly), 2)
                if monthly is not None
                else None,
                "_one_time": float(item.quantity * item.unit_price)
                if item.billing_period == "once" and item.unit_price is not None
                else 0.0,
            }
        )
    return result


def _public(
    contract: Contract,
    company: str | None,
    items: list[dict[str, Any]],
    today: date,
) -> dict[str, Any]:
    monthly = sum(item["monthly_cost"] or 0 for item in items if item["active"])
    one_time = sum(item.pop("_one_time") for item in items)
    return {
        **contract.model_dump(),
        "company_name": company,
        "current_end_date": current_end(contract, today),
        "notice_date": notice_date(contract, today),
        "monthly_cost": round(monthly, 2),
        "yearly_cost": round(monthly * 12, 2),
        "one_time_cost": round(one_time, 2),
        "items": items,
    }


async def list_contracts(
    session: AsyncSession,
    *,
    q: str | None = None,
    status: str | None = None,
    company_id: uuid.UUID | None = None,
    asset_id: uuid.UUID | None = None,
    license_id: uuid.UUID | None = None,
    service_id: uuid.UUID | None = None,
    skip: int = 0,
    limit: int = 50,
) -> dict[str, Any]:
    today = get_datetime_utc().date()
    conditions: list[Any] = []
    if q:
        pattern = f"%{q.lower()}%"
        conditions.append(
            func.lower(Contract.name).like(pattern)
            | func.lower(func.coalesce(Contract.contract_number, "")).like(pattern)
        )
    if status:
        conditions.append(col(Contract.status) == status)
    if company_id:
        conditions.append(col(Contract.company_id) == company_id)
    for column, value in (
        (ContractItem.asset_id, asset_id),
        (ContractItem.license_id, license_id),
        (ContractItem.service_id, service_id),
    ):
        if value:
            conditions.append(
                col(Contract.id).in_(
                    select(ContractItem.contract_id).where(col(column) == value)
                )
            )
    total = (
        await session.exec(
            select(func.count()).select_from(Contract).where(*conditions)
        )
    ).one()
    rows = (
        await session.exec(
            select(Contract, Company.name)
            .outerjoin(Company, col(Company.id) == Contract.company_id)
            .where(*conditions)
            .order_by(func.lower(Contract.name), col(Contract.id))
            .offset(skip)
            .limit(limit)
        )
    ).all()
    items = await _items(session, [contract.id for contract, _ in rows], today)
    return {
        "data": [
            _public(contract, company, items.get(contract.id, []), today)
            for contract, company in rows
        ],
        "count": total,
    }


async def get_contract(session: AsyncSession, contract_id: uuid.UUID) -> dict[str, Any]:
    contract = await session.get(Contract, contract_id)
    if contract is None:
        raise DomainError(status_code=404, detail="Contract not found")
    company = (
        await session.get(Company, contract.company_id) if contract.company_id else None
    )
    today = get_datetime_utc().date()
    items = await _items(session, [contract_id], today)
    return _public(
        contract, company.name if company else None, items.get(contract_id, []), today
    )


async def _require(session: AsyncSession, model: Any, item_id: Any, label: str) -> None:
    if item_id is not None and await session.get(model, item_id) is None:
        raise DomainError(status_code=422, detail=f"{label} does not exist")


async def save_contract(
    session: AsyncSession,
    contract_id: uuid.UUID | None,
    body: ContractFields,
    actor: User,
) -> dict[str, Any]:
    await _require(session, Company, body.company_id, "Company")
    await _require(session, Person, body.contact_person_id, "Contact")
    await _require(session, Person, body.owner_person_id, "Owner")
    if body.start_date and body.end_date and body.end_date < body.start_date:
        raise DomainError(status_code=422, detail="The end is before the start")
    contract = await session.get(Contract, contract_id) if contract_id else None
    if contract_id and contract is None:
        raise DomainError(status_code=404, detail="Contract not found")
    values = body.model_dump()
    values["extra_fields"] = validate_values(
        await field_definitions(session, "contract"), body.extra_fields
    )
    if contract is None:
        contract = Contract(**values)
        session.add(contract)
        await write_audit_log(
            session, actor.email, "assets.contract.create", message=body.name
        )
    else:
        if (values["end_date"], values["notice_period_days"]) != (
            contract.end_date,
            contract.notice_period_days,
        ):
            contract.notice_notified_date = None
            contract.end_notified_date = None
        for key, value in values.items():
            setattr(contract, key, value)
        contract.updated_at = get_datetime_utc()
    await commit(session)
    return await get_contract(session, contract.id)


async def delete_contract(
    session: AsyncSession, contract_id: uuid.UUID, actor: User
) -> None:
    contract = await session.get(Contract, contract_id)
    if contract is None:
        raise DomainError(status_code=404, detail="Contract not found")
    orphans = await attachments.collect_orphans(session, "contract", contract_id)
    await session.delete(contract)
    await write_audit_log(
        session, actor.email, "assets.contract.delete", message=contract.name
    )
    await commit(session)
    await attachments.purge_orphans(session, orphans)


async def save_item(
    session: AsyncSession,
    contract_id: uuid.UUID,
    item_id: uuid.UUID | None,
    body: ContractItemFields,
) -> dict[str, Any]:
    if await session.get(Contract, contract_id) is None:
        raise DomainError(status_code=404, detail="Contract not found")
    await _require(session, Asset, body.asset_id, "Asset")
    await _require(session, SoftwareLicense, body.license_id, "License")
    await _require(session, Service, body.service_id, "Service")
    item = await session.get(ContractItem, item_id) if item_id else None
    if item_id and (item is None or item.contract_id != contract_id):
        raise DomainError(status_code=404, detail="Contract line not found")
    if item is None:
        item = ContractItem(contract_id=contract_id, **body.model_dump())
        session.add(item)
    else:
        for key, value in body.model_dump().items():
            setattr(item, key, value)
    await commit(session)
    return await get_contract(session, contract_id)


async def delete_item(
    session: AsyncSession, contract_id: uuid.UUID, item_id: uuid.UUID
) -> dict[str, Any]:
    item = await session.get(ContractItem, item_id)
    if item is None or item.contract_id != contract_id:
        raise DomainError(status_code=404, detail="Contract line not found")
    await session.delete(item)
    await commit(session)
    return await get_contract(session, contract_id)
