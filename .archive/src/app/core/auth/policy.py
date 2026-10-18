"""One permission vocabulary for module HTTP adapters, RPC and navigation."""

from typing import Any

from fastapi import routing
from starlette.routing import Match
from starlette.types import Scope


def route_permission(route: Any) -> str | None:
    extra = getattr(route, "openapi_extra", None) or {}
    if "x-permission" in extra:
        permission = extra["x-permission"]
        if not isinstance(permission, str) or not permission.strip() or permission == "*":
            raise ValueError("x-permission must be a nonempty permission key")
        return permission
    path = getattr(route, "path", "")
    if path == "/static":
        return None
    if path.startswith("/module-assets/"):
        return f"module:{path.split('/')[2]}:read"
    if path.startswith("/api/v1/auth/admin") or path == "/settings/access":
        return "auth:manage"
    if path.startswith("/api/v1/auth/") or path in ("/account", "/api/v1/status"):
        return None  # Authenticated self-service, with ownership checks in the service.
    if path.startswith("/api/v1/workers"):
        return "workers:read"
    if path.startswith(("/api/v1/datastore", "/tools/datastore")):
        return "datastore:manage"  # Raw namespace access can bypass module business rules.
    if path.startswith(("/api/v1/menu", "/settings/menu")):
        return "navigation:manage"
    if path == "/":
        return "module:tasks:read"
    return "auth:manage"  # Undeclared routes, mounts and docs fail closed.


def routes_with_context(routes: list[Any]) -> list[Any]:
    contexts = getattr(routing, "iter_route_contexts", None)
    return list(contexts(routes)) if contexts else routes


def permission_for_scope(routes: list[Any], scope: Scope) -> str | None:
    for route in routes_with_context(routes):
        match, _ = route.matches(scope)
        if match == Match.FULL:
            return route_permission(route)
    return "auth:manage"


def permission_catalog(routes: list[Any]) -> set[str]:
    return {
        permission
        for route in routes_with_context(routes)
        if (permission := route_permission(route)) is not None
    }
