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
    get_current_active_superuser,
    get_current_user,
)
from app.modules.plugins.base import Plugin
from app.modules.plugins.schemas import (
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
        app.include_router(parent, prefix=prefix)
        mounted[:] = app.router.routes[start:]
        # Plugin APIs must precede a possible SPA catch-all route.
        if mounted:
            del app.router.routes[start:]
            app.router.routes[:0] = mounted
        app.openapi_schema = None

    return replace
