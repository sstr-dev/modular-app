"""Saved positions of graph views, stored in the shared datastore.

Each view has a key such as `cmdb:all:grouped`, `locations:assets` or
`agents`; its prefix decides who may read and change it (the permissions of
the page that shows the graph). Saving only works when server layouts are
switched on (settings page → Graphs, or GRAPH_SERVER_LAYOUTS).
"""

import math
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from pydantic import BaseModel, Field, JsonValue, field_validator

from app.core.datetime import get_datetime_utc
from app.core.dependencies import SessionDep
from app.core.schemas import ErrorResponse, Message
from app.modules.app_settings import sections
from app.modules.auth.dependencies import CurrentUser
from app.modules.datastore.service import DataStore
from app.modules.layouts.settings import GRAPHS
from app.modules.rbac.dependencies import PermissionKeysDep
from app.modules.users.models import User

NAMESPACE = "graph-layouts"
MAX_NODES = 5000
# View prefix -> (permission to read, permission to write); None = superuser.
ACCESS: dict[str, tuple[str | None, str | None]] = {
    "cmdb": ("assets:read", "assets:write"),
    "locations": ("assets:read", "assets:write"),
    "agents": (None, None),
}
ViewKey = Annotated[str, Path(pattern=r"^[a-z]+(:[A-Za-z0-9_.-]+)*$", max_length=200)]


def _error(description: str) -> dict[str, Any]:
    return {"model": ErrorResponse, "description": description}


router = APIRouter(
    prefix="/graph-layouts",
    tags=["graph-layouts"],
    responses={401: _error("Authentication required")},
)


class Point(BaseModel):
    x: float
    y: float

    @field_validator("x", "y")
    @classmethod
    def finite(cls, value: float) -> float:
        if not math.isfinite(value) or abs(value) > 10_000_000:
            raise ValueError("Coordinates must be finite")
        return value


class LayoutInput(BaseModel):
    positions: dict[str, Point] = Field(max_length=MAX_NODES)


class LayoutPublic(BaseModel):
    view: str
    positions: dict[str, Point]
    updated_at: datetime | None = None
    updated_by: str | None = None


class LayoutConfig(BaseModel):
    server: bool = Field(description="Layouts are stored on the server.")


def _store(request: Request) -> DataStore:
    return DataStore(request.app.state.module_session_factory)


Store = Annotated[DataStore, Depends(_store)]


def _check(view: str, user: User, keys: frozenset[str], write: bool) -> None:
    access = ACCESS.get(view.split(":", 1)[0])
    if access is None:
        raise HTTPException(status_code=404, detail="Unknown graph view")
    needed = access[1] if write else access[0]
    if user.is_superuser:
        return
    if needed is None or needed not in keys:
        raise HTTPException(status_code=403, detail="Not allowed for this graph")


async def _enabled(session: Any) -> bool:
    return (await sections.resolve(GRAPHS, session)).server_layouts


@router.get("/config", response_model=LayoutConfig, summary="Layout storage")
async def layout_config(session: SessionDep, _user: CurrentUser) -> Any:
    """Whether dragged graph positions are stored on the server."""
    return {"server": await _enabled(session)}


@router.get(
    "/{view}",
    response_model=LayoutPublic,
    summary="Read graph layout",
    responses={403: _error("Not allowed"), 404: _error("Unknown view")},
)
async def read_layout(
    view: ViewKey, store: Store, user: CurrentUser, keys: PermissionKeysDep
) -> Any:
    """Saved positions of one graph view (empty when none are saved)."""
    _check(view, user, keys, write=False)
    try:
        item = await store.get_item(NAMESPACE, view)
    except KeyError:
        return {"view": view, "positions": {}}
    return {"view": view, **(item if isinstance(item, dict) else {})}


@router.put(
    "/{view}",
    response_model=LayoutPublic,
    summary="Save graph layout",
    responses={
        403: _error("Not allowed"),
        404: _error("Unknown view"),
        409: _error("Server layouts are switched off"),
    },
)
async def save_layout(
    view: ViewKey,
    body: LayoutInput,
    session: SessionDep,
    store: Store,
    user: CurrentUser,
    keys: PermissionKeysDep,
) -> Any:
    """Replace the saved positions of a graph view."""
    _check(view, user, keys, write=True)
    if not await _enabled(session):
        raise HTTPException(
            status_code=409, detail="Storing graph layouts on the server is off"
        )
    value: dict[str, JsonValue] = {
        "positions": {key: point.model_dump() for key, point in body.positions.items()},
        "updated_at": get_datetime_utc().isoformat(),
        "updated_by": user.email,
    }
    await store.set_item(NAMESPACE, view, value)
    return {"view": view, **value}


@router.delete(
    "/{view}",
    response_model=Message,
    summary="Reset graph layout",
    responses={403: _error("Not allowed"), 404: _error("Unknown view")},
)
async def reset_layout(
    view: ViewKey, store: Store, user: CurrentUser, keys: PermissionKeysDep
) -> Any:
    """Forget the saved positions (back to the automatic layout)."""
    _check(view, user, keys, write=True)
    await store.delete_item(NAMESPACE, view)
    return {"message": "Layout reset"}
