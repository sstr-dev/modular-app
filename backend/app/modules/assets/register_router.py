"""Software products, licenses, consumables and contracts.

Reading needs assets:read, changes assets:write; deleting and reading license
keys need assets:manage. Registered before the main asset router, whose
`/assets/{asset_id}` would otherwise catch `/assets/licenses`.
"""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query

from app.core.dependencies import SessionDep
from app.core.schemas import ErrorResponse, Message
from app.modules.assets import consumables, contracts, licenses
from app.modules.assets.schemas import (
    AssignmentCreate,
    AssignmentPublic,
    AssignmentsPublic,
    ConsumableFields,
    ConsumablePublic,
    ConsumablesPublic,
    ContractFields,
    ContractItemFields,
    ContractPublic,
    ContractsPublic,
    ContractStatus,
    LicenseCreate,
    LicenseKey,
    LicensePublic,
    LicensesPublic,
    LicenseUpdate,
    MovementCreate,
    MovementsPublic,
    SoftwareProductFields,
    SoftwareProductPublic,
    SoftwareProductsPublic,
)
from app.modules.rbac.dependencies import require_permission
from app.modules.users.models import User


def _error(description: str) -> dict[str, Any]:
    return {"model": ErrorResponse, "description": description}


router = APIRouter(
    prefix="/assets",
    tags=["assets"],
    dependencies=[Depends(require_permission("assets:read"))],
    responses={401: _error("Authentication required"), 403: _error("Access denied")},
)
Writer = Annotated[User, Depends(require_permission("assets:write"))]
Manager = Annotated[User, Depends(require_permission("assets:manage"))]
Skip = Annotated[int, Query(ge=0)]
Limit = Annotated[int, Query(ge=1, le=200)]
Search = Annotated[str | None, Query(max_length=128)]
Responses = dict[int | str, dict[str, Any]]
NOT_FOUND: Responses = {404: _error("Not found")}
CHANGE: Responses = {
    404: _error("Not found"),
    409: _error("Conflicting data"),
    422: _error("Invalid reference or value"),
}


# Software products


@router.get("/products", response_model=SoftwareProductsPublic, summary="List products")
async def list_products(
    session: SessionDep, q: Search = None, skip: Skip = 0, limit: Limit = 50
) -> Any:
    """Software titles with their number of licenses."""
    return await licenses.list_products(session, q, skip, limit)


@router.post(
    "/products",
    response_model=SoftwareProductPublic,
    status_code=201,
    summary="Create product",
    responses=CHANGE,
)
async def create_product(
    body: SoftwareProductFields, session: SessionDep, _user: Writer
) -> Any:
    """Create a software title (e.g. "Microsoft 365", "JetBrains IDEs")."""
    return await licenses.save_product(session, None, body)


@router.put(
    "/products/{product_id}",
    response_model=SoftwareProductPublic,
    summary="Update product",
    responses=CHANGE,
)
async def update_product(
    product_id: uuid.UUID,
    body: SoftwareProductFields,
    session: SessionDep,
    _user: Writer,
) -> Any:
    """Replace a software title."""
    return await licenses.save_product(session, product_id, body)


@router.delete(
    "/products/{product_id}",
    response_model=Message,
    summary="Delete product",
    responses=CHANGE,
)
async def delete_product(
    product_id: uuid.UUID, session: SessionDep, _user: Manager
) -> Message:
    """Delete a product no license refers to."""
    await licenses.delete_product(session, product_id)
    return Message(message="Product deleted")


# Licenses


@router.get("/licenses", response_model=LicensesPublic, summary="List licenses")
async def list_licenses(
    session: SessionDep,
    q: Search = None,
    product_id: uuid.UUID | None = None,
    asset_id: uuid.UUID | None = None,
    person_id: uuid.UUID | None = None,
    skip: Skip = 0,
    limit: Limit = 50,
) -> Any:
    """Licenses with used seats; `asset_id`/`person_id` list the licenses
    assigned to that asset or person."""
    return await licenses.list_licenses(
        session,
        q=q,
        product_id=product_id,
        asset_id=asset_id,
        person_id=person_id,
        skip=skip,
        limit=limit,
    )


@router.post(
    "/licenses",
    response_model=LicensePublic,
    status_code=201,
    summary="Create license",
    responses=CHANGE,
)
async def create_license(body: LicenseCreate, session: SessionDep, user: Writer) -> Any:
    """Create a license; the key is stored encrypted."""
    return await licenses.create_license(session, body, user)


@router.get(
    "/licenses/{license_id}",
    response_model=LicensePublic,
    summary="Read license",
    responses=NOT_FOUND,
)
async def get_license(license_id: uuid.UUID, session: SessionDep) -> Any:
    """One license (without its key)."""
    return await licenses.get_license(session, license_id)


@router.put(
    "/licenses/{license_id}",
    response_model=LicensePublic,
    summary="Update license",
    responses=CHANGE,
)
async def update_license(
    license_id: uuid.UUID, body: LicenseUpdate, session: SessionDep, user: Writer
) -> Any:
    """Replace a license. An omitted `license_key` keeps the stored one;
    `remove_key` deletes it."""
    return await licenses.update_license(session, license_id, body, user)


@router.get(
    "/licenses/{license_id}/key",
    response_model=LicenseKey,
    summary="Reveal license key",
    responses=NOT_FOUND,
)
async def get_license_key(
    license_id: uuid.UUID, session: SessionDep, user: Manager
) -> Any:
    """The decrypted key (assets:manage; each reveal is written to the audit log)."""
    return await licenses.license_key(session, license_id, user)


@router.delete(
    "/licenses/{license_id}",
    response_model=Message,
    summary="Delete license",
    responses=NOT_FOUND,
)
async def delete_license(
    license_id: uuid.UUID, session: SessionDep, user: Manager
) -> Message:
    """Delete a license with its assignments and documents attached only to it."""
    await licenses.delete_license(session, license_id, user)
    return Message(message="License deleted")


@router.get(
    "/license-assignments",
    response_model=AssignmentsPublic,
    summary="List license assignments",
)
async def list_assignments(
    session: SessionDep,
    license_id: uuid.UUID | None = None,
    asset_id: uuid.UUID | None = None,
    person_id: uuid.UUID | None = None,
) -> Any:
    """Seats in use, filtered by license, asset or person."""
    return await licenses.list_assignments(
        session, license_id=license_id, asset_id=asset_id, person_id=person_id
    )


@router.post(
    "/licenses/{license_id}/assignments",
    response_model=AssignmentPublic,
    status_code=201,
    summary="Assign license",
    responses={**CHANGE, 409: _error("No free seat or already assigned")},
)
async def assign_license(
    license_id: uuid.UUID, body: AssignmentCreate, session: SessionDep, user: Writer
) -> Any:
    """Use one seat for an asset or a person."""
    return await licenses.assign(session, license_id, body, user)


@router.delete(
    "/license-assignments/{assignment_id}",
    response_model=Message,
    summary="Remove license assignment",
    responses=NOT_FOUND,
)
async def remove_assignment(
    assignment_id: uuid.UUID, session: SessionDep, _user: Writer
) -> Message:
    """Free the seat."""
    await licenses.unassign(session, assignment_id)
    return Message(message="Assignment removed")


# Consumables


@router.get(
    "/consumables", response_model=ConsumablesPublic, summary="List consumables"
)
async def list_consumables(
    session: SessionDep,
    q: Search = None,
    category: Annotated[str | None, Query(max_length=64)] = None,
    location_id: uuid.UUID | None = None,
    low: bool = False,
    skip: Skip = 0,
    limit: Limit = 50,
) -> Any:
    """Articles with stock per location; `low` lists those below minimum."""
    return await consumables.list_items(
        session,
        q=q,
        category=category,
        location_id=location_id,
        low=low,
        skip=skip,
        limit=limit,
    )


@router.get(
    "/consumables/categories", response_model=list[str], summary="Consumable categories"
)
async def consumable_categories(session: SessionDep) -> Any:
    """Categories in use (suggestions for the form)."""
    return await consumables.categories(session)


@router.post(
    "/consumables",
    response_model=ConsumablePublic,
    status_code=201,
    summary="Create consumable",
    responses=CHANGE,
)
async def create_consumable(
    body: ConsumableFields, session: SessionDep, _user: Writer
) -> Any:
    """Create an article; stock is added with a receipt."""
    return await consumables.save_item(session, None, body)


@router.get(
    "/consumables/{item_id}",
    response_model=ConsumablePublic,
    summary="Read consumable",
    responses=NOT_FOUND,
)
async def get_consumable(item_id: uuid.UUID, session: SessionDep) -> Any:
    """One article with its stock."""
    return await consumables.get_item(session, item_id)


@router.put(
    "/consumables/{item_id}",
    response_model=ConsumablePublic,
    summary="Update consumable",
    responses=CHANGE,
)
async def update_consumable(
    item_id: uuid.UUID, body: ConsumableFields, session: SessionDep, _user: Writer
) -> Any:
    """Replace an article's data (not its stock)."""
    return await consumables.save_item(session, item_id, body)


@router.delete(
    "/consumables/{item_id}",
    response_model=Message,
    summary="Delete consumable",
    responses=NOT_FOUND,
)
async def delete_consumable(
    item_id: uuid.UUID, session: SessionDep, user: Manager
) -> Message:
    """Delete an article with its stock and history."""
    await consumables.delete_item(session, item_id, user)
    return Message(message="Consumable deleted")


@router.post(
    "/consumables/{item_id}/movements",
    response_model=ConsumablePublic,
    status_code=201,
    summary="Book stock movement",
    responses={**CHANGE, 409: _error("Not enough stock")},
)
async def book_movement(
    item_id: uuid.UUID, body: MovementCreate, session: SessionDep, user: Writer
) -> Any:
    """Receipt, issue (to a person or asset), count correction (`adjust`: the
    counted quantity) or transfer to another location."""
    return await consumables.move(session, item_id, body, user)


@router.get(
    "/consumables/{item_id}/movements",
    response_model=MovementsPublic,
    summary="List stock movements",
    responses=NOT_FOUND,
)
async def list_movements(
    item_id: uuid.UUID, session: SessionDep, skip: Skip = 0, limit: Limit = 50
) -> Any:
    """History of an article, newest first."""
    return await consumables.list_movements(session, item_id, skip, limit)


# Contracts


@router.get("/contracts", response_model=ContractsPublic, summary="List contracts")
async def list_contracts(
    session: SessionDep,
    q: Search = None,
    status: ContractStatus | None = None,
    company_id: uuid.UUID | None = None,
    asset_id: uuid.UUID | None = None,
    license_id: uuid.UUID | None = None,
    service_id: uuid.UUID | None = None,
    skip: Skip = 0,
    limit: Limit = 50,
) -> Any:
    """Contracts with lines, costs, running term and notice date;
    `asset_id`/`license_id`/`service_id` list contracts with a line covering
    it."""
    return await contracts.list_contracts(
        session,
        q=q,
        status=status,
        company_id=company_id,
        asset_id=asset_id,
        license_id=license_id,
        service_id=service_id,
        skip=skip,
        limit=limit,
    )


@router.post(
    "/contracts",
    response_model=ContractPublic,
    status_code=201,
    summary="Create contract",
    responses=CHANGE,
)
async def create_contract(
    body: ContractFields, session: SessionDep, user: Writer
) -> Any:
    """Create a contract; add its lines afterwards."""
    return await contracts.save_contract(session, None, body, user)


@router.get(
    "/contracts/{contract_id}",
    response_model=ContractPublic,
    summary="Read contract",
    responses=NOT_FOUND,
)
async def get_contract(contract_id: uuid.UUID, session: SessionDep) -> Any:
    """One contract with its lines."""
    return await contracts.get_contract(session, contract_id)


@router.put(
    "/contracts/{contract_id}",
    response_model=ContractPublic,
    summary="Update contract",
    responses=CHANGE,
)
async def update_contract(
    contract_id: uuid.UUID, body: ContractFields, session: SessionDep, user: Writer
) -> Any:
    """Replace a contract's data (lines are edited separately)."""
    return await contracts.save_contract(session, contract_id, body, user)


@router.delete(
    "/contracts/{contract_id}",
    response_model=Message,
    summary="Delete contract",
    responses=NOT_FOUND,
)
async def delete_contract(
    contract_id: uuid.UUID, session: SessionDep, user: Manager
) -> Message:
    """Delete a contract with its lines and documents attached only to it."""
    await contracts.delete_contract(session, contract_id, user)
    return Message(message="Contract deleted")


@router.post(
    "/contracts/{contract_id}/items",
    response_model=ContractPublic,
    status_code=201,
    summary="Add contract line",
    responses=CHANGE,
)
async def create_contract_item(
    contract_id: uuid.UUID, body: ContractItemFields, session: SessionDep, _user: Writer
) -> Any:
    """Add a line (e.g. base price, additional IPs, backup space)."""
    return await contracts.save_item(session, contract_id, None, body)


@router.put(
    "/contracts/{contract_id}/items/{item_id}",
    response_model=ContractPublic,
    summary="Update contract line",
    responses=CHANGE,
)
async def update_contract_item(
    contract_id: uuid.UUID,
    item_id: uuid.UUID,
    body: ContractItemFields,
    session: SessionDep,
    _user: Writer,
) -> Any:
    """Replace a line."""
    return await contracts.save_item(session, contract_id, item_id, body)


@router.delete(
    "/contracts/{contract_id}/items/{item_id}",
    response_model=ContractPublic,
    summary="Delete contract line",
    responses=NOT_FOUND,
)
async def delete_contract_item(
    contract_id: uuid.UUID, item_id: uuid.UUID, session: SessionDep, _user: Writer
) -> Any:
    """Remove a line."""
    return await contracts.delete_item(session, contract_id, item_id)
