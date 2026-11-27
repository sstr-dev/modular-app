"""Asset management API.

Reading needs assets:read, changes to assets and master data assets:write;
asset types, custom field sets and deletions need assets:manage.
"""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query

from app.core.dependencies import SessionDep
from app.core.schemas import ErrorResponse, Message
from app.modules.assets import service
from app.modules.assets.lifecycle import AssetStatus
from app.modules.assets.schemas import (
    AssetCreate,
    AssetEventPublic,
    AssetEventsPublic,
    AssetModelFields,
    AssetModelPublic,
    AssetModelsPublic,
    AssetPublic,
    AssetSort,
    AssetsPublic,
    AssetTree,
    AssetTypeFields,
    AssetTypePublic,
    AssetTypesPublic,
    AssetUpdate,
    CompaniesPublic,
    CompanyFields,
    CompanyPublic,
    CompanyRole,
    FieldSetEntity,
    FieldSetPublic,
    FieldSetUpdate,
    LocationFields,
    LocationPublic,
    LocationsPublic,
    NoteCreate,
    PeoplePublic,
    PersonFields,
    PersonPublic,
    StatusChange,
    UserCandidatesPublic,
)
from app.modules.rbac.dependencies import PermissionKeysDep, require_permission
from app.modules.users.models import User

router = APIRouter(
    prefix="/assets",
    tags=["assets"],
    dependencies=[Depends(require_permission("assets:read"))],
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Access denied"},
    },
)
Writer = Annotated[User, Depends(require_permission("assets:write"))]
Manager = Annotated[User, Depends(require_permission("assets:manage"))]
Skip = Annotated[int, Query(ge=0)]
Limit = Annotated[int, Query(ge=1, le=200)]
Search = Annotated[str | None, Query(max_length=128)]


def _may_link(user: User, keys: frozenset[str]) -> bool:
    return user.is_superuser or "assets:manage" in keys


Responses = dict[int | str, dict[str, Any]]


def _error(description: str) -> dict[str, Any]:
    return {"model": ErrorResponse, "description": description}


NOT_FOUND: Responses = {404: _error("Not found")}
INVALID: Responses = {422: _error("Invalid reference or value")}
CONFLICT: Responses = {409: _error("Conflicting data")}
IN_USE: Responses = {409: _error("Still in use")}


# Locations


@router.get("/locations", response_model=LocationsPublic, summary="List locations")
async def list_locations(session: SessionDep) -> Any:
    """All locations (tree through `parent_id`) with their direct asset counts."""
    return await service.list_locations(session)


@router.post(
    "/locations",
    response_model=LocationPublic,
    status_code=201,
    summary="Create location",
    responses={**INVALID, **CONFLICT},
)
async def create_location(
    body: LocationFields, session: SessionDep, _user: Writer
) -> Any:
    """Create a location; names are unique below the same parent."""
    return await service.create_location(session, body)


@router.put(
    "/locations/{location_id}",
    response_model=LocationPublic,
    summary="Update location",
    responses={**NOT_FOUND, **INVALID, **CONFLICT},
)
async def update_location(
    location_id: uuid.UUID, body: LocationFields, session: SessionDep, _user: Writer
) -> Any:
    """Replace a location; moving it below itself or a descendant is rejected."""
    return await service.update_location(session, location_id, body)


@router.delete(
    "/locations/{location_id}",
    response_model=Message,
    summary="Delete location",
    responses={**NOT_FOUND, **IN_USE},
)
async def delete_location(
    location_id: uuid.UUID, session: SessionDep, user: Manager
) -> Message:
    """Delete an empty location (no sub-locations, no assets)."""
    await service.delete_location(session, location_id, user)
    return Message(message="Location deleted")


# Companies


@router.get("/companies", response_model=CompaniesPublic, summary="List companies")
async def list_companies(
    session: SessionDep,
    q: Search = None,
    role: CompanyRole | None = None,
    skip: Skip = 0,
    limit: Limit = 50,
) -> Any:
    """Companies by name, optionally filtered by role or a search term."""
    return await service.list_companies(session, q, role, skip, limit)


@router.get(
    "/companies/{company_id}",
    response_model=CompanyPublic,
    summary="Read company",
    responses=NOT_FOUND,
)
async def get_company(company_id: uuid.UUID, session: SessionDep) -> Any:
    """One company."""
    return await service.get_company(session, company_id)


@router.post(
    "/companies",
    response_model=CompanyPublic,
    status_code=201,
    summary="Create company",
    responses={**INVALID, **CONFLICT},
)
async def create_company(
    body: CompanyFields, session: SessionDep, _user: Writer
) -> Any:
    """Create a manufacturer, supplier or service provider."""
    return await service.create_company(session, body)


@router.put(
    "/companies/{company_id}",
    response_model=CompanyPublic,
    summary="Update company",
    responses={**NOT_FOUND, **INVALID, **CONFLICT},
)
async def update_company(
    company_id: uuid.UUID, body: CompanyFields, session: SessionDep, _user: Writer
) -> Any:
    """Replace a company's data."""
    return await service.update_company(session, company_id, body)


@router.delete(
    "/companies/{company_id}",
    response_model=Message,
    summary="Delete company",
    responses={**NOT_FOUND, **IN_USE},
)
async def delete_company(
    company_id: uuid.UUID, session: SessionDep, user: Manager
) -> Message:
    """Delete a company nothing refers to."""
    await service.delete_company(session, company_id, user)
    return Message(message="Company deleted")


# People


@router.get("/people", response_model=PeoplePublic, summary="List people")
async def list_people(
    session: SessionDep,
    q: Search = None,
    active: bool | None = None,
    company_id: uuid.UUID | None = None,
    skip: Skip = 0,
    limit: Limit = 50,
) -> Any:
    """People assets can be assigned to, with or without an app login;
    `company_id` lists a company's contacts."""
    return await service.list_people(session, q, active, skip, limit, company_id)


@router.post(
    "/people",
    response_model=PersonPublic,
    status_code=201,
    summary="Create person",
    responses={**INVALID, **CONFLICT},
)
async def create_person(
    body: PersonFields, session: SessionDep, user: Writer, keys: PermissionKeysDep
) -> Any:
    """Create a person; `user_id` links an app user (at most one person each,
    needs assets:manage)."""
    return await service.create_person(session, body, _may_link(user, keys))


@router.put(
    "/people/{person_id}",
    response_model=PersonPublic,
    summary="Update person",
    responses={**NOT_FOUND, **INVALID, **CONFLICT},
)
async def update_person(
    person_id: uuid.UUID,
    body: PersonFields,
    session: SessionDep,
    user: Writer,
    keys: PermissionKeysDep,
) -> Any:
    """Replace a person's data; changing the app-user link needs assets:manage."""
    return await service.update_person(session, person_id, body, _may_link(user, keys))


@router.get(
    "/people/user-candidates",
    response_model=UserCandidatesPublic,
    summary="List app users for linking",
)
async def list_user_candidates(
    session: SessionDep,
    _user: Manager,
    q: Search = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> Any:
    """App users (name and email only) to link to people. Needs assets:manage."""
    return await service.list_user_candidates(session, q, limit)


@router.delete(
    "/people/{person_id}",
    response_model=Message,
    summary="Delete person",
    responses={**NOT_FOUND, **IN_USE},
)
async def delete_person(
    person_id: uuid.UUID, session: SessionDep, user: Manager
) -> Message:
    """Delete a person without assigned assets (otherwise set them inactive)."""
    await service.delete_person(session, person_id, user)
    return Message(message="Person deleted")


# Custom field sets


@router.get(
    "/field-sets/{entity}", response_model=FieldSetPublic, summary="Read field set"
)
async def get_field_set(entity: FieldSetEntity, session: SessionDep) -> Any:
    """Custom field definitions of companies, people or locations."""
    return {
        "entity": entity,
        "field_definitions": await service.field_definitions(session, entity),
    }


@router.put(
    "/field-sets/{entity}",
    response_model=FieldSetPublic,
    summary="Update field set",
    responses={422: {"model": ErrorResponse, "description": "Invalid definitions"}},
)
async def update_field_set(
    entity: FieldSetEntity, body: FieldSetUpdate, session: SessionDep, user: Manager
) -> Any:
    """Replace the custom field definitions of an entity."""
    return await service.update_field_set(session, entity, body, user)


# Asset types


@router.get("/types", response_model=AssetTypesPublic, summary="List asset types")
async def list_types(session: SessionDep) -> Any:
    """All asset types with field definitions and asset counts."""
    return await service.list_types(session)


@router.post(
    "/types",
    response_model=AssetTypePublic,
    status_code=201,
    summary="Create asset type",
    responses={**INVALID, **CONFLICT},
)
async def create_type(body: AssetTypeFields, session: SessionDep, user: Manager) -> Any:
    """Create an asset type with its custom field definitions."""
    return await service.create_type(session, body, user)


@router.put(
    "/types/{type_id}",
    response_model=AssetTypePublic,
    summary="Update asset type",
    responses={**NOT_FOUND, **INVALID, **CONFLICT},
)
async def update_type(
    type_id: uuid.UUID, body: AssetTypeFields, session: SessionDep, user: Manager
) -> Any:
    """Replace an asset type. Values of removed fields are dropped when an asset
    is saved next; new required fields must be filled then."""
    return await service.update_type(session, type_id, body, user)


@router.delete(
    "/types/{type_id}",
    response_model=Message,
    summary="Delete asset type",
    responses={**NOT_FOUND, **IN_USE},
)
async def delete_type(
    type_id: uuid.UUID, session: SessionDep, user: Manager
) -> Message:
    """Delete an asset type without assets and models."""
    await service.delete_type(session, type_id, user)
    return Message(message="Asset type deleted")


# Asset models


@router.get("/models", response_model=AssetModelsPublic, summary="List models")
async def list_models(
    session: SessionDep,
    type_id: uuid.UUID | None = None,
    q: Search = None,
    skip: Skip = 0,
    limit: Limit = 50,
) -> Any:
    """Manufacturer models, optionally of one asset type."""
    return await service.list_models(session, type_id, q, skip, limit)


@router.post(
    "/models",
    response_model=AssetModelPublic,
    status_code=201,
    summary="Create model",
    responses={**INVALID, **CONFLICT},
)
async def create_model(
    body: AssetModelFields, session: SessionDep, _user: Writer
) -> Any:
    """Create a model; `default_extra_fields` prefill new assets of this model."""
    return await service.create_model(session, body)


@router.put(
    "/models/{model_id}",
    response_model=AssetModelPublic,
    summary="Update model",
    responses={**NOT_FOUND, **INVALID, **CONFLICT},
)
async def update_model(
    model_id: uuid.UUID, body: AssetModelFields, session: SessionDep, _user: Writer
) -> Any:
    """Replace a model; its type can only change while no asset uses it."""
    return await service.update_model(session, model_id, body)


@router.delete(
    "/models/{model_id}",
    response_model=Message,
    summary="Delete model",
    responses={**NOT_FOUND, **IN_USE},
)
async def delete_model(
    model_id: uuid.UUID, session: SessionDep, user: Manager
) -> Message:
    """Delete a model no asset uses."""
    await service.delete_model(session, model_id, user)
    return Message(message="Model deleted")


# Assets (dynamic paths last, so the fixed paths above win)


@router.get("/tree", response_model=AssetTree, summary="Asset tree")
async def asset_tree(session: SessionDep) -> Any:
    """Id, name, status, type, location and container of every asset (up to
    5000), for location and installation graphs."""
    return await service.asset_tree(session)


@router.get("", response_model=AssetsPublic, summary="List assets")
async def list_assets(
    session: SessionDep,
    q: Search = None,
    type_id: uuid.UUID | None = None,
    status: AssetStatus | None = None,
    location_id: uuid.UUID | None = None,
    person_id: uuid.UUID | None = None,
    parent_id: uuid.UUID | None = None,
    manufacturer_id: uuid.UUID | None = None,
    sort: AssetSort = "name",
    skip: Skip = 0,
    limit: Limit = 50,
) -> Any:
    """Assets with type, model, location and person names. `q` searches name,
    asset tag, serial number and hostname; `manufacturer_id` matches the
    asset's own manufacturer or, without one, its model's."""
    return await service.list_assets(
        session,
        q=q,
        type_id=type_id,
        status=status,
        location_id=location_id,
        person_id=person_id,
        parent_id=parent_id,
        manufacturer_id=manufacturer_id,
        sort=sort,
        skip=skip,
        limit=limit,
    )


@router.post(
    "",
    response_model=AssetPublic,
    status_code=201,
    summary="Create asset",
    responses={**INVALID, **CONFLICT},
)
async def create_asset(body: AssetCreate, session: SessionDep, user: Writer) -> Any:
    """Create an asset; `extra_fields` are checked against its type."""
    return await service.create_asset(session, body, user)


@router.get(
    "/{asset_id}", response_model=AssetPublic, summary="Read asset", responses=NOT_FOUND
)
async def get_asset(asset_id: uuid.UUID, session: SessionDep) -> Any:
    """One asset."""
    return await service.get_asset(session, asset_id)


@router.put(
    "/{asset_id}",
    response_model=AssetPublic,
    summary="Update asset",
    responses={**NOT_FOUND, **INVALID, **CONFLICT},
)
async def update_asset(
    asset_id: uuid.UUID, body: AssetUpdate, session: SessionDep, user: Writer
) -> Any:
    """Replace an asset's data (not its status); changes go to the history."""
    return await service.update_asset(session, asset_id, body, user)


@router.post(
    "/{asset_id}/status",
    response_model=AssetPublic,
    summary="Change asset status",
    responses={
        **NOT_FOUND,
        409: {"model": ErrorResponse, "description": "Transition not allowed"},
    },
)
async def change_status(
    asset_id: uuid.UUID, body: StatusChange, session: SessionDep, user: Writer
) -> Any:
    """Move an asset through its lifecycle (only allowed transitions)."""
    return await service.change_status(session, asset_id, body, user)


@router.delete(
    "/{asset_id}", response_model=Message, summary="Delete asset", responses=NOT_FOUND
)
async def delete_asset(
    asset_id: uuid.UUID, session: SessionDep, user: Manager
) -> Message:
    """Delete an asset and its history; contained assets are kept (detached)."""
    await service.delete_asset(session, asset_id, user)
    return Message(message="Asset deleted")


@router.get(
    "/{asset_id}/events",
    response_model=AssetEventsPublic,
    summary="List asset history",
    responses=NOT_FOUND,
)
async def list_events(
    asset_id: uuid.UUID, session: SessionDep, skip: Skip = 0, limit: Limit = 50
) -> Any:
    """History of one asset, newest first."""
    return await service.list_events(session, asset_id, skip, limit)


@router.post(
    "/{asset_id}/events",
    response_model=AssetEventPublic,
    status_code=201,
    summary="Add note to asset history",
    responses=NOT_FOUND,
)
async def add_note(
    asset_id: uuid.UUID, body: NoteCreate, session: SessionDep, user: Writer
) -> Any:
    """Add a free-text note to the history."""
    event = await service.add_note(session, asset_id, body.note, user)
    return {**event.model_dump(), "actor_name": user.full_name or user.email}
