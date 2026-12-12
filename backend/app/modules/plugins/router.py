import uuid
from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, UploadFile
from fastapi.routing import APIRoute
from starlette.routing import BaseRoute

from app.core.dependencies import SessionDep
from app.core.exceptions import DomainError
from app.core.schemas import ErrorResponse
from app.modules.apps import launch
from app.modules.auth.dependencies import (
    CurrentUser,
    get_client_ip,
    get_current_active_superuser,
    get_current_user,
)
from app.modules.plugins import catalog
from app.modules.plugins.base import Plugin
from app.modules.plugins.schemas import (
    PluginCatalog,
    PluginCatalogInstall,
    PluginCatalogSourceCreate,
    PluginCatalogSourcePublic,
    PluginCatalogSourcesPublic,
    PluginCatalogSourceUpdate,
    PluginConfiguration,
    PluginDirectorySettings,
    PluginMenu,
    PluginNavigation,
    PluginPublic,
    PluginsPublic,
)
from app.modules.plugins.service import PluginManager
from app.modules.rbac import service as rbac_service


async def get_manager(request: Request) -> PluginManager:
    manager: PluginManager = request.app.state.plugin_manager
    return manager


ManagerDep = Annotated[PluginManager, Depends(get_manager)]
router = APIRouter(
    prefix="/plugins",
    tags=["plugins"],
    dependencies=[Depends(get_current_active_superuser)],
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Active superuser required"},
        404: {"model": ErrorResponse, "description": "Plugin not installed"},
        422: {"description": "Invalid configuration"},
    },
)


menu_router = APIRouter(prefix="/plugin-menu", tags=["plugins"])


@menu_router.get("/", response_model=PluginMenu)
async def read_plugin_menu(
    manager: ManagerDep, session: SessionDep, user: CurrentUser
) -> dict[str, Any]:
    """Return only visible, running plugins whose linked app the caller can launch."""
    permissions = await rbac_service.get_user_permission_keys(
        session=session, user_id=user.id
    )
    if not user.is_superuser and "apps:read" not in permissions:
        return {"data": []}
    result = []
    for plugin in await manager.list_plugins():
        if (
            not plugin.show_in_nav
            or plugin.status != "running"
            or not plugin.enabled
            or not plugin.app_id
        ):
            continue
        if not user.is_superuser and (
            not plugin.permission or plugin.permission not in permissions
        ):
            continue
        try:
            application = await launch.authorized_app(session, user, plugin.app_id)
        except DomainError as exc:
            if exc.status_code in {403, 404}:
                continue
            raise
        if launch.menu_item(application).ready:
            result.append(
                {"id": plugin.id, "name": plugin.name, "app_id": plugin.app_id}
            )
    return {"data": result}


@router.get("/settings", response_model=PluginDirectorySettings)
async def read_plugin_settings(manager: ManagerDep) -> dict[str, Any]:
    await manager.refresh()
    return {
        "plugins_dir": str(manager.plugins_dir.resolve())
        if manager.plugins_dir
        else None,
        "dev_dir": str(manager.dev_dir.resolve()) if manager.dev_dir else None,
        "errors": manager.discovery_errors,
    }


@router.post("/install", response_model=PluginsPublic)
async def install_plugin(file: UploadFile, manager: ManagerDep) -> dict[str, Any]:
    from app.modules.plugins.loader import MAX_ARCHIVE_BYTES

    try:
        archive = await file.read(MAX_ARCHIVE_BYTES + 1)
        data = await manager.install(archive)
        return {"data": data, "count": len(data)}
    finally:
        await file.close()


@router.get(
    "/catalog",
    response_model=PluginCatalog,
    summary="Read the plugin catalog",
    responses={
        502: {"model": ErrorResponse, "description": "Catalog unreachable or invalid"}
    },
)
async def read_plugin_catalog(
    manager: ManagerDep, session: SessionDep
) -> dict[str, Any]:
    """Plugins of the default and the added catalogs, with the release that fits
    this application version and whether each is installed. A catalog that
    cannot be read reports its error; the others are still listed."""
    return await catalog.read_catalog(session, manager)


@router.post(
    "/catalog/install",
    response_model=PluginsPublic,
    summary="Install a plugin from the catalog",
    responses={
        409: {
            "model": ErrorResponse,
            "description": "Not configured, installed or incompatible",
        },
        502: {
            "model": ErrorResponse,
            "description": "Download failed or checksum mismatch",
        },
    },
)
async def install_catalog_plugin(
    body: PluginCatalogInstall,
    manager: ManagerDep,
    session: SessionDep,
    user: CurrentUser,
    request: Request,
) -> dict[str, Any]:
    """Download exactly the listed release, compare size and SHA-256 with the
    catalog and install it like an uploaded ZIP (only plugins not installed yet)."""
    data = await catalog.install_from_catalog(
        session,
        manager,
        body.catalog,
        body.id,
        body.version,
        actor=user.email,
        client_ip=get_client_ip(request),
    )
    return {"data": data, "count": len(data)}


@router.get(
    "/catalog/sources",
    response_model=PluginCatalogSourcesPublic,
    summary="List added plugin catalogs",
)
async def list_catalog_sources(session: SessionDep) -> dict[str, Any]:
    """Catalogs added besides the default one (tokens are never returned)."""
    return {"data": await catalog.list_sources(session)}


@router.post(
    "/catalog/sources",
    response_model=PluginCatalogSourcePublic,
    status_code=201,
    summary="Add a plugin catalog",
    responses={
        409: {"model": ErrorResponse, "description": "Token without DB_ENC_KEY"}
    },
)
async def create_catalog_source(
    body: PluginCatalogSourceCreate, session: SessionDep, user: CurrentUser
) -> dict[str, Any]:
    """A Forgejo repository, or an index URL with a file URL pattern."""
    return await catalog.create_source(session, body, actor=user.email)


@router.put(
    "/catalog/sources/{source_id}",
    response_model=PluginCatalogSourcePublic,
    summary="Change a plugin catalog",
    responses={
        409: {"model": ErrorResponse, "description": "Token without DB_ENC_KEY"}
    },
)
async def update_catalog_source(
    source_id: uuid.UUID,
    body: PluginCatalogSourceUpdate,
    session: SessionDep,
    user: CurrentUser,
) -> dict[str, Any]:
    """An empty token keeps the stored one; a new server address drops it."""
    return await catalog.update_source(session, source_id, body, actor=user.email)


@router.delete(
    "/catalog/sources/{source_id}",
    status_code=204,
    summary="Remove a plugin catalog",
)
async def delete_catalog_source(
    source_id: uuid.UUID, session: SessionDep, user: CurrentUser
) -> None:
    """Installed plugins stay installed."""
    await catalog.delete_source(session, source_id, actor=user.email)


@router.put("/{plugin_id}/navigation", response_model=PluginPublic)
async def update_plugin_navigation(
    plugin_id: str, body: PluginNavigation, manager: ManagerDep
) -> dict[str, Any]:
    """Set menu visibility without restarting the plugin or changing its configuration."""
    return (await manager.update(plugin_id, show_in_nav=body.show_in_nav)).model_dump()


@router.get("/", response_model=PluginsPublic)
async def list_plugins(manager: ManagerDep) -> dict[str, Any]:
    """Discover and list plugins and their state in this API process."""
    data = await manager.list_plugins()
    return {"data": data, "count": len(data)}


@router.get("/{plugin_id}", response_model=PluginPublic)
async def read_plugin(plugin_id: str, manager: ManagerDep) -> dict[str, Any]:
    """Read manifest, JSON configuration schema, settings and lifecycle errors."""
    return (await manager.inspect(plugin_id)).model_dump()


@router.put("/{plugin_id}/config", response_model=PluginPublic)
async def configure_plugin(
    plugin_id: str, body: PluginConfiguration, manager: ManagerDep
) -> dict[str, Any]:
    """Validate and persist configuration; restart enabled instances when changed."""
    return (await manager.update(plugin_id, config=body.config)).model_dump()


@router.post("/{plugin_id}/start", response_model=PluginPublic)
async def start_plugin(plugin_id: str, manager: ManagerDep) -> dict[str, Any]:
    """Persist enabled state and start locally. Other API processes reconcile within five seconds.

    Hook failures are reported by status=error and an error message; enabled records desired state.
    """
    return (await manager.update(plugin_id, enabled=True)).model_dump()


@router.post("/{plugin_id}/stop", response_model=PluginPublic)
async def stop_plugin(plugin_id: str, manager: ManagerDep) -> dict[str, Any]:
    """Persist disabled state and stop locally, retaining configuration and plugin data."""
    return (await manager.update(plugin_id, enabled=False)).model_dump()


def register_plugin_routes(
    parent: APIRouter, plugins: tuple[type[Plugin], ...]
) -> None:
    """Mount plugin endpoints with per-route access and optional prefixes."""
    for plugin in plugins:

        def running_guard(plugin_id: str) -> Callable[..., Awaitable[None]]:
            async def guard(manager: ManagerDep) -> None:
                state = await manager.inspect(plugin_id)
                if not state.enabled or state.status != "running":
                    raise HTTPException(409, "Plugin is not running")

            return guard

        if plugin.router is None:
            continue
        for route in plugin.router.routes:
            if not isinstance(route, APIRoute):
                raise ValueError("Plugin routers support HTTP endpoints only")
            dependencies = []
            pending = [route.dependant]
            authenticated = False
            while pending:
                dependency = pending.pop()
                if dependency.call is get_current_user:
                    authenticated = True
                pending.extend(dependency.dependencies)
            public = getattr(route.endpoint, "__plugin_public__", False)
            if not public and not authenticated:
                dependencies.append(Depends(get_current_active_superuser))
            parent.include_router(
                APIRouter(routes=[route]),
                prefix=getattr(
                    route.endpoint,
                    "__plugin_prefix__",
                    f"/plugin-api/{plugin.manifest.id}",
                ),
                dependencies=[
                    *dependencies,
                    Depends(running_guard(plugin.manifest.id)),
                ],
            )


def dynamic_routes(
    app: FastAPI, prefix: str
) -> Callable[[tuple[type[Plugin], ...]], None]:
    """Replace only user-plugin routes in this worker; keep core and built-in routes."""
    mounted: list[BaseRoute] = []

    def replace(plugins: tuple[type[Plugin], ...]) -> None:
        parent = APIRouter()
        register_plugin_routes(parent, plugins)
        previous = {id(route) for route in mounted}
        app.router.routes[:] = [
            route for route in app.router.routes if id(route) not in previous
        ]
        start = len(app.router.routes)
        # include_router also merges the (empty) lifespan of `parent` into the
        # app's; repeated on every plugin change it would nest without end.
        lifespan = app.router.lifespan_context
        app.include_router(parent, prefix=prefix)
        app.router.lifespan_context = lifespan
        mounted[:] = app.router.routes[start:]
        # Plugin APIs must precede a possible SPA catch-all route.
        if mounted:
            del app.router.routes[start:]
            app.router.routes[:0] = mounted
        app.openapi_schema = None

    return replace
