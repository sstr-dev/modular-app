"""Application assembly and resource lifecycle; imports have no startup side effects."""

import asyncio
import base64
import json
import re
from collections.abc import AsyncIterator, Callable, Coroutine
from contextlib import asynccontextmanager, suppress
from dataclasses import replace
from pathlib import Path
from typing import Any
from uuid import UUID

from a2wsgi import WSGIMiddleware
from fastapi import FastAPI, HTTPException, Request, routing
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from app.api.fastapi.auth import AuthMiddleware
from app.api.fastapi.auth import create_router as auth_router
from app.api.fastapi.datastore import create_router as datastore_router
from app.api.fastapi.docs import configure_auth_docs
from app.api.fastapi.navigation import (
    OrderingInput,
    get_icon_defaults,
    get_ordering,
    get_page_overrides,
    list_links,
    override_page,
)
from app.api.fastapi.navigation import create_router as navigation_router
from app.api.fastapi.workers import create_router as workers_router
from app.api.websocket.manager import ConnectionManager
from app.api.websocket.router import create_router as websocket_router
from app.api.websocket.rpc import RpcRegistry
from app.config.settings import Settings
from app.core.auth.bootstrap import bootstrap_from_env
from app.core.auth.policy import permission_catalog, permission_for_scope
from app.core.auth.service import AuthError, Principal
from app.core.database.session import Database
from app.core.events.bus import EventBus
from app.core.events.transport import ValkeyEvents
from app.core.lifecycle.container import Container
from app.core.workers.registry import WorkerRegistry
from app.flask_app.factory import create_flask_app
from app.modules.registry import DatabaseRegistry, FrontendPage, installed_modules, register_modules
from app.modules.tasks.domain import TaskDispatcher
from app.modules.tasks.service import TaskService
from app.modules.tasks.tracking import create_tracking
from app.tasks.celery_app import CeleryDispatcher, create_celery


class HealthResponse(BaseModel):
    """Process liveness, deliberately independent of dependency availability."""

    status: str = "ok"


class StatusResponse(BaseModel):
    """Expose enabled modules and configuration context without credentials."""

    environment: str
    modules: list[str]


def create_app(
    settings: Settings | None = None, dispatcher: TaskDispatcher | None = None
) -> FastAPI:
    """Compose isolated dependencies; migrations run only via explicit tooling."""
    settings = settings or Settings()
    modules = installed_modules(settings.modules)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        database = Database(settings.database_url)
        tracking = create_tracking(settings, database)
        celery = create_celery(settings) if dispatcher is None else None
        task_dispatcher = dispatcher if dispatcher is not None else CeleryDispatcher(celery)
        workers = WorkerRegistry(settings)
        events = EventBus()
        connections = ConnectionManager(settings.websocket_send_timeout)
        events.subscribe(connections.broadcast)
        transport = ValkeyEvents(settings.events_url) if settings.events_enabled else None
        listener = asyncio.create_task(transport.listen(events)) if transport else None
        application.state.container = Container(
            settings,
            database,
            events,
            connections,
            TaskService(tracking, task_dispatcher, transport or events),
            workers,
        )
        try:
            if settings.auth_enabled:
                await bootstrap_from_env(database, settings)
            yield
        finally:
            if listener:
                listener.cancel()
                with suppress(asyncio.CancelledError):
                    await listener
            if transport:
                await transport.close()
            await workers.close()
            if tracking is not database:
                await tracking.close()
            await database.close()
            if celery:
                celery.close()

    application = FastAPI(
        title="Modular App", version="0.1.0", lifespan=lifespan,
        docs_url=None if settings.auth_enabled else "/docs",
    )
    if settings.auth_enabled:
        configure_auth_docs(application)
        application.add_middleware(AuthMiddleware, settings=settings)
        application.include_router(auth_router(settings))

        @application.exception_handler(AuthError)
        async def auth_error(request: Request, error: AuthError) -> JSONResponse:
            return JSONResponse({"detail": error.message}, status_code=error.status)

    application.state.modules = {module.name: module for module in modules}
    application.state.database_registry = DatabaseRegistry(modules)
    register_modules(application, modules)
    application.include_router(websocket_router())
    application.include_router(workers_router())
    application.include_router(datastore_router())
    if settings.mount_flask:
        legacy = create_flask_app(settings, behind_auth_gateway=True)
        application.mount("/legacy", WSGIMiddleware(legacy))  # type: ignore[arg-type]
    frontend = Path(__file__).resolve().parents[2] / "frontend"
    brand_logo = settings.brand_logo
    if settings.serve_frontend and settings.brand_logo_type == "icon":
        icons = json.loads((frontend / "static" / "data" / "heroicons.json").read_text())
        brand_icon = next((
            icon for icon in icons
            if brand_logo in (icon["id"], icon["value"], f"{icon['variant']}:{icon['name']}")
            or (icon["variant"] == "24-outline" and icon["name"] == brand_logo)
        ), None)
        if brand_icon is None:
            raise ValueError(f"Unknown Heroicons brand logo: {brand_logo}")
        brand_logo = brand_icon["id"]
    elif settings.serve_frontend and settings.brand_logo_type == "file":
        image_path = Path(brand_logo).expanduser()
        media_types = {
            ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
            ".gif": "image/gif", ".webp": "image/webp", ".avif": "image/avif",
            ".svg": "image/svg+xml", ".ico": "image/x-icon", ".bmp": "image/bmp",
        }
        try:
            with image_path.open("rb") as image_file:
                image_data = image_file.read(1048577)
        except OSError as error:
            raise ValueError(f"Could not read brand image: {image_path}") from error
        if not image_data or len(image_data) > 1048576:
            raise ValueError("Brand image must be between 1 byte and 1 MiB")
        brand_logo = (
            f"data:{media_types[image_path.suffix.lower()]};base64,"
            + base64.b64encode(image_data).decode("ascii")
        )
    elif settings.brand_logo_type == "svg" and brand_logo.startswith("<"):
        brand_logo = "data:image/svg+xml;base64," + base64.b64encode(
            brand_logo.encode("utf-8")
        ).decode("ascii")
    module_assets: dict[str, str] = {}
    if settings.serve_frontend:
        for module in modules:
            if module.static_dir is None:
                continue
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", module.name):
                raise ValueError(f"Invalid module name for static assets: {module.name}")
            prefix = f"/module-assets/{module.name}"
            contexts = getattr(routing, "iter_route_contexts", None)
            routes = contexts(application.routes) if contexts else application.routes
            for route in routes:
                route_path = getattr(route, "path", "")
                if route_path == prefix or route_path.startswith(prefix + "/"):
                    raise ValueError(f"Module asset route conflict: {prefix}")
            application.mount(
                prefix, StaticFiles(directory=module.static_dir.resolve()),
                name=f"module-assets:{module.name}",
            )
            module_assets[module.name] = prefix
        application.mount("/static", StaticFiles(directory=frontend / "static"), name="static")

    @application.get("/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        return HealthResponse()

    @application.get("/api/v1/status", response_model=StatusResponse)
    async def status() -> StatusResponse:
        return StatusResponse(environment=settings.environment, modules=[m.name for m in modules])

    if settings.serve_frontend:
        application.include_router(navigation_router())
        frame_template = frontend / "modules" / "menu" / "frame.html"
        pages = (
            FrontendPage("Dashboard", "/", frontend / "modules/dashboard/home.html"),
            *(page for module in modules for page in module.frontend_pages),
            FrontendPage(
                "DataStore", "/tools/datastore", frontend / "modules/datastore/editor.html"
            ),
            FrontendPage("API", "/tools/docs", frame_template, frame_url="/docs"),
            FrontendPage("Menu editor", "/settings/menu", frontend / "modules/menu/editor.html"),
        )
        if settings.mount_flask:
            pages += (FrontendPage("Flask", "/tools/flask", frame_template, frame_url="/legacy/"),)

        if settings.auth_enabled:
            pages += (
                FrontendPage("Account", "/account", frontend / "modules/auth/account.html"),
                FrontendPage(
                    "Users and roles", "/settings/access", frontend / "modules/auth/admin.html"
                ),
            )
        application.state.frontend_pages = pages

        async def custom_pages(request: Request) -> tuple[FrontendPage, ...]:
            links = await list_links(request)
            return tuple(
                FrontendPage(
                    link.title,
                    f"/links/{link.id}" if link.embedded else link.url,
                    frame_template,
                    group=link.group or None,
                    frame_url=link.url if link.embedded else None,
                    external=not link.embedded,
                    icon=link.icon,
                    icon_only=link.icon_only,
                )
                for link in links
                if link.enabled
                and (not link.application_id or "webapps" in application.state.modules)
            )

        occupied = {getattr(route, "path", "") for route in application.routes}
        for page in pages:
            if (
                not page.path.startswith("/")
                or page.path.startswith("//")
                or any(char in page.path for char in "?#{}")
                or page.path in occupied
                or page.path.startswith(("/static/", "/legacy/", "/module-assets/"))
                or page.path == "/module-assets"
            ):
                raise ValueError(f"Invalid or duplicate frontend path: {page.path}")
            occupied.add(page.path)

        def page_handler(
            page: FrontendPage,
        ) -> Callable[[Request], Coroutine[Any, Any, HTMLResponse]]:
            templates = Jinja2Templates(directory=[page.template.parent, frontend])
            templates.get_template(page.template.name)

            async def render(request: Request) -> HTMLResponse:
                try:
                    overrides = await get_page_overrides(request)
                except HTTPException:
                    overrides = {}
                try:
                    defaults = await get_icon_defaults(request)
                except HTTPException:
                    defaults = {}
                resolved_pages = tuple(override_page(entry, overrides, defaults) for entry in pages)
                display_page = override_page(page, overrides, defaults) if page in pages else page
                try:
                    navigation = resolved_pages + tuple(
                        override_page(entry, {}) for entry in await custom_pages(request)
                    )
                except HTTPException:
                    navigation = resolved_pages
                try:
                    ordering = await get_ordering(request)
                except HTTPException:
                    ordering = OrderingInput(
                        mode=settings.menu_sort, priorities=settings.menu_order
                    )
                identity = request.scope.get("principal")
                if isinstance(identity, Principal):
                    navigation = tuple(entry for entry in navigation if entry.external or (
                        (required := permission_for_scope(application.routes, {
                            **request.scope, "path": entry.path, "method": "GET"
                        })) is None or identity.allows(required)
                    ))
                if page.path == "/login":
                    navigation = ()
                menu_tree: list[dict[str, Any]] = []
                for entry in navigation:
                    branch = menu_tree
                    for title in (part.strip() for part in (entry.group or "").split("/")):
                        if not title:
                            continue
                        group = next((node for node in branch if node.get("title") == title), None)
                        if group is None:
                            group = {
                                "title": title, "source_title": title,
                                "children": [], "item": entry,
                            }
                            branch.append(group)
                        branch = group["children"]
                    branch.append({"item": entry})
                def sort_nodes(nodes: list[dict[str, Any]], parents: tuple[str, ...] = ()) -> None:
                    for node in nodes:
                        node["key"] = (
                            " / ".join((*parents, node["source_title"]))
                            if "children" in node else node["item"].path
                        )
                        if "children" in node:
                            group_page = replace(
                                node["item"], path="group:" + node["key"],
                                title=node["source_title"], icon=None, icon_only=False,
                            )
                            node["item"] = override_page(group_page, overrides, defaults)
                            node["title"] = node["item"].title
                    if ordering.mode == "name":
                        nodes.sort(
                            key=lambda node: str(node.get("title", node["item"].title)).casefold()
                        )
                    else:
                        nodes.sort(key=lambda node: ordering.priorities.get(node["key"], max_rank))
                    for node in nodes:
                        if "children" in node:
                            sort_nodes(node["children"], (*parents, node["source_title"]))

                max_rank = max(ordering.priorities.values(), default=0) + 1
                sort_nodes(menu_tree)
                return templates.TemplateResponse(
                    request=request,
                    name=page.template.name,
                    context={
                        "page": display_page,
                        "pages": navigation,
                        "menu_tree": menu_tree,
                        "builtin_pages": resolved_pages,
                        "module_assets": {
                            name: str(request.url_for(f"module-assets:{name}", path="")).rstrip("/")
                            for name in module_assets
                        },
                        "brand_name": settings.brand_name,
                        "brand_logo_type": settings.brand_logo_type,
                        "brand_logo": brand_logo,
                        "menu_sort": ordering.mode,
                        "menu_order": ordering.priorities,
                        "mount_flask": settings.mount_flask,
                        "assets": {
                            name: (
                                f"/static/{asset_path}?v="
                                f"{(frontend / 'static' / asset_path).stat().st_mtime_ns}"
                            )
                            for name, asset_path in {
                                "app.js": "js/app.js",
                                "dropdowns.js": "js/dropdowns.js",
                                "app.css": "css/app.css",
                                "custom.css": "css/custom.css",
                                "webapps.js": "js/webapps.js",
                                "application_editor.js": "js/application_editor.js",
                                "menu_editor.js": "js/menu_editor.js",
                                "datastore.js": "js/datastore.js",
                            }.items()
                        },
                    },
                )

            return render

        if settings.auth_enabled:
            application.add_api_route(
                "/login",
                page_handler(FrontendPage(
                    "Sign in", "/login", frontend / "modules/auth/login.html"
                )),
                methods=["GET"], response_class=HTMLResponse, include_in_schema=False,
            )

        for page in pages:
            application.add_api_route(
                page.path,
                page_handler(page),
                methods=["GET"],
                response_class=HTMLResponse,
                include_in_schema=False,
                openapi_extra={"x-permission": f"module:{owner.name}:read"} if (
                    owner := next(
                        (module for module in modules if page in module.frontend_pages), None
                    )
                ) else None,
            )

        @application.get("/links/{link_id}", include_in_schema=False)
        async def embedded_link(link_id: UUID, request: Request) -> HTMLResponse:
            entries = await custom_pages(request)
            selected = next((entry for entry in entries if entry.path == f"/links/{link_id}"), None)
            if selected is None:
                raise HTTPException(404, "Embedded menu entry not found")
            return await page_handler(selected)(request)

    application.state.permissions = permission_catalog(application.routes)
    application.state.rpc = RpcRegistry(application.routes, [module.name for module in modules])
    return application
