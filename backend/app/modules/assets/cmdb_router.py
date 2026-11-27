"""Services, relations between configuration items and the CMDB graph.

Reading needs assets:read, changes assets:write, deleting services
assets:manage. The service catalog (`/assets/catalog`) is open to every
signed-in user. Registered before the main asset router, whose
`/assets/{asset_id}` would otherwise catch `/assets/services`.
"""

import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Path, Query

from app.core.dependencies import SessionDep
from app.core.schemas import ErrorResponse, Message
from app.integrations.contracts import InventoryRows, Vulnerabilities
from app.modules.assets import cmdb, host_inventory, inventory_links, links
from app.modules.assets.schemas import (
    AssetVulnerabilitySummary,
    CatalogPublic,
    CiGraph,
    Environment,
    ExternalLinkPublic,
    ExternalLinksPublic,
    HostInventoryOverview,
    InventoryLinkCreate,
    InventoryLinkRecord,
    InventoryMasterImport,
    InventoryMasterPreview,
    InventoryObjects,
    InventoryRecordResult,
    InventorySourcePublic,
    InventorySync,
    LinkCandidatesPublic,
    LinkCreate,
    LinkedObjectType,
    LinkFillResult,
    LinkRecord,
    LinkTarget,
    RelationCreate,
    RelationFields,
    RelationPublic,
    RelationsPublic,
    ServiceFields,
    ServiceKind,
    ServicePublic,
    ServicesPublic,
    ServiceStatus,
    StructuredImportResult,
)
from app.modules.auth.dependencies import CurrentUser
from app.modules.rbac.dependencies import PermissionKeysDep, require_permission
from app.modules.users.models import User


def _error(description: str) -> dict[str, Any]:
    return {"model": ErrorResponse, "description": description}


Responses = dict[int | str, dict[str, Any]]
AUTH: Responses = {401: _error("Authentication required"), 403: _error("Access denied")}
router = APIRouter(
    prefix="/assets",
    tags=["assets"],
    dependencies=[Depends(require_permission("assets:read"))],
    responses=AUTH,
)
catalog_router = APIRouter(prefix="/assets", tags=["assets"], responses=AUTH)
Writer = Annotated[User, Depends(require_permission("assets:write"))]
Manager = Annotated[User, Depends(require_permission("assets:manage"))]
Skip = Annotated[int, Query(ge=0)]
Limit = Annotated[int, Query(ge=1, le=200)]
Search = Annotated[str | None, Query(max_length=128)]
NOT_FOUND: Responses = {404: _error("Not found")}
CHANGE: Responses = {
    404: _error("Not found"),
    409: _error("Duplicate or cycle"),
    422: _error("Invalid reference or value"),
}


# Service catalog


@catalog_router.get("/catalog", response_model=CatalogPublic, summary="Service catalog")
async def service_catalog(
    session: SessionDep, _user: CurrentUser, q: Search = None
) -> Any:
    """Services marked for the catalog (not retired), for every signed-in
    user: description, status, links and the responsible person."""
    return await cmdb.catalog(session, q)


# Services


@router.get("/services", response_model=ServicesPublic, summary="List services")
async def list_services(
    session: SessionDep,
    q: Search = None,
    kind: ServiceKind | None = None,
    status: ServiceStatus | None = None,
    environment: Environment | None = None,
    owner_person_id: uuid.UUID | None = None,
    catalog: bool | None = None,
    skip: Skip = 0,
    limit: Limit = 50,
) -> Any:
    """Business services, applications and technical services (also
    containers), with their number of relations."""
    return await cmdb.list_services(
        session,
        q=q,
        kind=kind,
        status=status,
        environment=environment,
        owner_person_id=owner_person_id,
        catalog=catalog,
        skip=skip,
        limit=limit,
    )


@router.post(
    "/services",
    response_model=ServicePublic,
    status_code=201,
    summary="Create service",
    responses=CHANGE,
)
async def create_service(body: ServiceFields, session: SessionDep, user: Writer) -> Any:
    """Create a service; the key is unique per environment."""
    return await cmdb.save_service(session, None, body, user)


@router.get(
    "/services/{service_id}",
    response_model=ServicePublic,
    summary="Read service",
    responses=NOT_FOUND,
)
async def get_service(service_id: uuid.UUID, session: SessionDep) -> Any:
    """One service."""
    return await cmdb.get_service(session, service_id)


@router.put(
    "/services/{service_id}",
    response_model=ServicePublic,
    summary="Update service",
    responses=CHANGE,
)
async def update_service(
    service_id: uuid.UUID, body: ServiceFields, session: SessionDep, user: Writer
) -> Any:
    """Replace a service's data (relations are edited separately)."""
    return await cmdb.save_service(session, service_id, body, user)


@router.delete(
    "/services/{service_id}",
    response_model=Message,
    summary="Delete service",
    responses=NOT_FOUND,
)
async def delete_service(
    service_id: uuid.UUID, session: SessionDep, user: Manager
) -> Any:
    """Delete a service with its relations and documents attached only to it;
    contract lines covering it stay without target."""
    await cmdb.delete_service(session, service_id, user)
    return {"message": "Service deleted"}


# Relations


@router.get(
    "/relations",
    response_model=RelationsPublic,
    summary="List relations",
    responses=NOT_FOUND,
)
async def list_relations(item_id: uuid.UUID, session: SessionDep) -> Any:
    """Relations from and to one asset or service."""
    return await cmdb.list_relations(session, item_id)


@router.post(
    "/relations",
    response_model=RelationPublic,
    status_code=201,
    summary="Create relation",
    responses=CHANGE,
)
async def create_relation(
    body: RelationCreate, session: SessionDep, user: Writer
) -> Any:
    """Relate two items: "source <kind> target", e.g. an application runs_on
    a server. Duplicates and cycles are refused (409); without `required`
    the kind's default applies."""
    return await cmdb.create_relation(session, body, user)


@router.put(
    "/relations/{relation_id}",
    response_model=RelationPublic,
    summary="Update relation",
    responses=CHANGE,
)
async def update_relation(
    relation_id: uuid.UUID, body: RelationFields, session: SessionDep, _user: Writer
) -> Any:
    """Change kind, required flag or note; the ends stay."""
    return await cmdb.update_relation(session, relation_id, body)


@router.delete(
    "/relations/{relation_id}",
    response_model=Message,
    summary="Delete relation",
    responses=NOT_FOUND,
)
async def delete_relation(
    relation_id: uuid.UUID, session: SessionDep, user: Writer
) -> Any:
    """Remove one relation."""
    await cmdb.delete_relation(session, relation_id, user)
    return {"message": "Relation deleted"}


# Graph


@router.get(
    "/cmdb/graph", response_model=CiGraph, summary="CMDB graph", responses=NOT_FOUND
)
async def cmdb_graph(
    session: SessionDep,
    focus_id: uuid.UUID | None = None,
    direction: cmdb.Direction = "both",
    depth: Annotated[int, Query(ge=1, le=cmdb.MAX_DEPTH)] = cmdb.MAX_DEPTH,
) -> Any:
    """Without `focus_id`: all services and every asset with a relation.
    With it: what depends on the item (`up`, impact of a failure), what it
    depends on (`down`) or both, each node with its distance and whether it
    is reached through required relations only (`hard`)."""
    return await cmdb.graph(session, focus_id, direction, depth)


# Links to printers, stations and agents


@router.get(
    "/links",
    response_model=ExternalLinksPublic,
    summary="List linked objects",
    responses={422: _error("Give asset_id or service_id")},
)
async def list_links(
    session: SessionDep,
    user: CurrentUser,
    keys: PermissionKeysDep,
    asset_id: uuid.UUID | None = None,
    service_id: uuid.UUID | None = None,
) -> Any:
    """Printers, stations and agents linked to an asset or service, with
    their current state (details only with read access to the source)."""
    return await links.list_links(
        session, user, keys, asset_id=asset_id, service_id=service_id
    )


@router.get(
    "/links/lookup",
    response_model=ExternalLinkPublic | None,
    summary="Find the link of an object",
)
async def lookup_link(
    object_type: LinkedObjectType,
    external_id: Annotated[str, Query(max_length=128)],
    session: SessionDep,
    user: CurrentUser,
    keys: PermissionKeysDep,
) -> Any:
    """The asset or service a printer, station or agent is linked to, or null."""
    return await links.lookup(session, user, keys, object_type, external_id)


@router.get(
    "/links/targets",
    response_model=list[LinkTarget],
    summary="Linked assets and services of all objects of a type",
)
async def link_targets(object_type: LinkedObjectType, session: SessionDep) -> Any:
    """For printer, station and agent lists: which asset or service each
    linked object belongs to."""
    return await links.targets(session, object_type)


@router.get(
    "/links/candidates",
    response_model=LinkCandidatesPublic,
    summary="Objects not recorded yet",
)
async def link_candidates(
    session: SessionDep, user: Writer, keys: PermissionKeysDep
) -> Any:
    """Printers, stations and agents (that you may see) without a link."""
    return await links.candidates(session, user, keys)


@router.post(
    "/links",
    response_model=ExternalLinkPublic,
    status_code=201,
    summary="Link object",
    responses=CHANGE,
)
async def create_link(
    body: LinkCreate, session: SessionDep, user: Writer, keys: PermissionKeysDep
) -> Any:
    """Link a printer or station to an asset, an agent to a service. Printers
    and their agent's service are related (printer depends on agent)."""
    return await links.link(session, body, user, keys)


@router.post(
    "/links/record",
    response_model=ExternalLinkPublic,
    status_code=201,
    summary="Record object as asset or service",
    responses=CHANGE,
)
async def record_link(
    body: LinkRecord, session: SessionDep, user: Writer, keys: PermissionKeysDep
) -> Any:
    """Create an asset (printer, station; `type_id` required) or a service
    (agent) from the object and link it."""
    return await links.record(session, body, user, keys)


# Links to objects in external inventories (NetBox, …)

INTEGRATION_ERRORS: Responses = {
    409: _error("Not configured or already linked"),
    502: _error("The external system failed"),
}


@router.get(
    "/links/sources",
    response_model=list[InventorySourcePublic],
    summary="External inventories",
)
async def inventory_sources(session: SessionDep, _user: Writer) -> Any:
    """Configured integrations whose devices or VMs can be linked."""
    return await inventory_links.sources(session)


@router.get(
    "/links/inventory",
    response_model=InventoryObjects,
    summary="Search an external inventory",
    responses=INTEGRATION_ERRORS,
)
async def search_inventory(
    session: SessionDep,
    _user: Writer,
    system: Annotated[str, Query(max_length=16)],
    object_type: Annotated[str, Query(max_length=32)],
    q: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> Any:
    """Objects of an external inventory with their link here, if any."""
    return await inventory_links.search(session, system, object_type, q, limit)


@router.post(
    "/links/inventory",
    response_model=ExternalLinkPublic,
    status_code=201,
    summary="Link external object",
    responses={**CHANGE, **INTEGRATION_ERRORS},
)
async def create_inventory_link(
    body: InventoryLinkCreate,
    session: SessionDep,
    user: Writer,
    keys: PermissionKeysDep,
) -> Any:
    """Link a NetBox device or VM (or another inventory's object) to an
    asset or service."""
    ref = await inventory_links.link(session, body, user)
    return (await links.publish(session, [ref], user, keys))[0]


@router.post(
    "/links/inventory/record",
    response_model=InventoryRecordResult,
    summary="Record external objects as assets or services",
    responses={**CHANGE, **INTEGRATION_ERRORS},
)
async def record_inventory_link(
    body: InventoryLinkRecord,
    session: SessionDep,
    user: Writer,
    keys: PermissionKeysDep,
) -> Any:
    """Create assets from devices or VMs (name, serial number, asset tag,
    location, manufacturer and model) or services from NetBox services
    ("runs on" their linked host), and link them. Each object on its own;
    failures are listed in `errors`."""
    result = await inventory_links.record(session, body, user)
    result["created"] = await links.publish(session, result["created"], user, keys)
    return result


@router.get(
    "/links/inventory/master",
    response_model=InventoryMasterPreview,
    summary="Master data of an external inventory",
    responses=INTEGRATION_ERRORS,
)
async def preview_inventory_master(
    session: SessionDep,
    _user: Writer,
    system: Annotated[str, Query(max_length=16)],
) -> Any:
    """Sites, locations and racks (with device counts) and manufacturers
    (with devices, installed components and catalog types), each marked if
    it exists here, to choose what to import."""
    return await inventory_links.master_preview(session, system)


@router.post(
    "/links/inventory/master",
    response_model=StructuredImportResult,
    summary="Import master data from an external inventory",
    responses=INTEGRATION_ERRORS,
)
async def import_inventory_master(
    body: InventoryMasterImport, session: SessionDep, user: Writer
) -> Any:
    """The chosen locations (by path) and manufacturers (as companies);
    existing ones are kept. With `dry_run` (default) nothing is written."""
    return await inventory_links.import_master_data(session, body, user)


@router.post(
    "/links/inventory/sync",
    response_model=StructuredImportResult,
    summary="Fill in empty asset fields from all linked inventory objects",
    responses=INTEGRATION_ERRORS,
)
async def sync_inventory(body: InventorySync, session: SessionDep, user: Writer) -> Any:
    """For every asset linked to NetBox, Wazuh, …: take over serial number,
    host name, asset tag, model, location and specs (CPU, RAM, OS, … into
    the type's custom fields of the same key) where the asset has none.
    With `dry_run` (default) nothing is written; the report lists what
    would be filled in."""
    return await inventory_links.sync(session, body.system, body.dry_run, user)


@router.post(
    "/links/{link_id}/fill",
    response_model=LinkFillResult,
    summary="Fill in empty asset fields from the linked object",
    responses={**CHANGE, **INTEGRATION_ERRORS},
)
async def fill_from_link(link_id: uuid.UUID, session: SessionDep, user: Writer) -> Any:
    """Take over serial number, host name, asset tag, model or manufacturer
    and location where the asset has none (linking does the same)."""
    return {"filled": await inventory_links.fill_from_link(session, link_id, user)}


# Host inventory and vulnerabilities (Wazuh), read live


@router.get(
    "/links/{link_id}/host-inventory",
    response_model=HostInventoryOverview,
    summary="Inventory lists and vulnerability counts of a linked host",
    responses={**NOT_FOUND, **INTEGRATION_ERRORS},
)
async def host_inventory_overview(link_id: uuid.UUID, session: SessionDep) -> Any:
    return await host_inventory.overview(session, link_id)


@router.get(
    "/links/{link_id}/host-inventory/{kind}",
    response_model=InventoryRows,
    summary="One inventory list of a linked host",
    responses={**NOT_FOUND, **INTEGRATION_ERRORS},
)
async def host_inventory_list(
    link_id: uuid.UUID,
    kind: Annotated[str, Path(max_length=32)],
    session: SessionDep,
    q: Annotated[str | None, Query(max_length=128)] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> Any:
    """Packages, open ports, processes, … (`kind` from the overview's
    lists), filtered by name."""
    return await host_inventory.inventory_list(session, link_id, kind, q, limit)


@router.get(
    "/links/{link_id}/vulnerabilities",
    response_model=Vulnerabilities,
    summary="Vulnerabilities of a linked host",
    responses={**NOT_FOUND, **INTEGRATION_ERRORS},
)
async def host_vulnerabilities(
    link_id: uuid.UUID,
    session: SessionDep,
    severity: Annotated[
        Literal["critical", "high", "medium", "low", "other"] | None, Query()
    ] = None,
    q: Annotated[str | None, Query(max_length=128)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> Any:
    """Most severe first; `summary` counts all of the host's, the items
    follow `severity` and `q` (CVE or package)."""
    return await host_inventory.vulnerabilities(session, link_id, severity, q, limit)


@router.get(
    "/vulnerability-summary",
    response_model=list[AssetVulnerabilitySummary],
    summary="Vulnerability counts per asset",
)
async def vulnerability_summary(session: SessionDep) -> Any:
    """For assets linked to hosts with vulnerability data; systems that
    cannot be reached are left out."""
    return await host_inventory.summaries(session)


@router.delete(
    "/links/{link_id}",
    response_model=Message,
    summary="Unlink object",
    responses=NOT_FOUND,
)
async def delete_link(link_id: uuid.UUID, session: SessionDep, user: Writer) -> Any:
    """Remove a link; asset or service and the source object stay."""
    await links.unlink(session, link_id, user)
    return {"message": "Link removed"}
