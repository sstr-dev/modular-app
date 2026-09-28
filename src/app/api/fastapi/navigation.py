"""Validated navigation CRUD and shared database access for server-rendered menus."""

from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database.applications import ApplicationRecord
from app.core.database.menu import MenuLink, MenuOrdering
from app.core.lifecycle.container import get_container


class LinkInput(BaseModel):
    """Only local absolute paths and HTTP(S) destinations can become menu links."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=100)
    url: str = Field(default="", max_length=2048)
    application_id: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")
    group: str | None = Field(default=None, max_length=100)
    position: int = Field(default=0, ge=0, le=10000)
    embedded: bool = True
    enabled: bool = True
    icon: str | None = Field(default=None, max_length=32)
    icon_only: bool = False

    @model_validator(mode="after")
    def validate_icon(self) -> LinkInput:
        """Icon-only links must still have a visible symbol and accessible title."""
        if not self.url and not self.application_id:
            raise ValueError("Select an application or enter a URL")
        if self.icon_only and not self.icon:
            raise ValueError("Icon-only links require a symbol")
        return self

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        """Reject executable schemes, credentials and ambiguous browser URLs."""
        if not value:
            return value
        if "\\" in value or any(ord(char) <= 32 or ord(char) == 127 for char in value):
            raise ValueError("URL must not contain whitespace or control characters")
        parsed = urlsplit(value)
        if value.startswith("/") and not value.startswith("//"):
            return value
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
        ):
            raise ValueError("Use an absolute local path or an HTTP(S) URL without credentials")
        return value


class LinkResponse(LinkInput):
    """Stable identity for editing and embedded-view routing."""

    model_config = ConfigDict(from_attributes=True)
    id: UUID


def check_write_origin(request: Request) -> None:
    """Reject cross-origin browser writes; deployment authentication remains external."""
    origin = request.headers.get("origin")
    if request.headers.get("sec-fetch-site") == "cross-site" or (
        origin is not None and origin != str(request.base_url).rstrip("/")
    ):
        raise HTTPException(403, "Cross-origin menu changes are not allowed")


async def resolve_link(row: MenuLink, session: AsyncSession) -> LinkResponse:
    """Resolve the current application destination rather than copying it into navigation."""
    result = LinkResponse.model_validate(row)
    if row.application_id:
        application = await session.get(ApplicationRecord, row.application_id)
        if application is None:
            raise HTTPException(404, "Application not found")
        ready = (
            bool(application.url)
            if application.install_method == "link"
            else bool(application.current_generation)
        )
        url = (
            application.url if application.install_method == "link" else f"/apps/{application.id}/"
        )
        result = result.model_copy(
            update={
                "url": url if ready else f"/webapps?app={application.id}",
                "embedded": row.embedded and application.embedded and ready,
            }
        )
    return result


async def validate_application(payload: LinkInput, session: AsyncSession) -> dict:
    values = payload.model_dump()
    if payload.application_id:
        if await session.get(ApplicationRecord, payload.application_id) is None:
            raise HTTPException(404, "Application not found")
        values["url"] = ""
    return values


async def list_links(request: Request) -> list[LinkResponse]:
    """Read current entries and their referenced application configuration."""
    try:
        async with get_container(request.app).database.transaction() as session:
            rows = await session.scalars(
                select(MenuLink).order_by(MenuLink.position, MenuLink.title)
            )
            return [await resolve_link(row, session) for row in rows]
    except SQLAlchemyError as error:
        raise HTTPException(
            503, "Menu database unavailable; check database and migrations"
        ) from error


class OrderingInput(BaseModel):
    """Editor preferences override environment defaults without altering links."""

    model_config = ConfigDict(extra="forbid")
    mode: Literal["manual", "name"] = "manual"
    priorities: dict[str, int] = Field(default_factory=dict, max_length=2000)


async def get_ordering(request: Request) -> OrderingInput:
    container = get_container(request.app)
    try:
        async with container.database.transaction() as session:
            row = await session.get(MenuOrdering, 1)
            if row is not None:
                return OrderingInput.model_validate(
                    {"mode": row.mode, "priorities": row.priorities}
                )
    except SQLAlchemyError as error:
        raise HTTPException(503, "Menu ordering unavailable; check migrations") from error
    return OrderingInput(
        mode=container.settings.menu_sort, priorities=container.settings.menu_order
    )


def create_router() -> APIRouter:
    """Expose explicit editor operations, not generic database access."""
    router = APIRouter(prefix="/api/v1/menu", tags=["navigation"])

    @router.get("/ordering", response_model=OrderingInput)
    async def read_ordering(request: Request) -> OrderingInput:
        return await get_ordering(request)

    @router.put("/ordering", response_model=OrderingInput)
    async def save_ordering(payload: OrderingInput, request: Request) -> OrderingInput:
        check_write_origin(request)
        try:
            async with get_container(request.app).database.transaction() as session:
                row = await session.get(MenuOrdering, 1)
                if row is None:
                    row = MenuOrdering(id=1)
                    session.add(row)
                row.mode = payload.mode
                row.priorities = payload.priorities
            return payload
        except SQLAlchemyError as error:
            raise HTTPException(503, "Could not save menu ordering; check migrations") from error

    @router.get("", response_model=list[LinkResponse])
    async def get_links(request: Request) -> list[LinkResponse]:
        return await list_links(request)

    @router.post("", response_model=LinkResponse, status_code=201)
    async def add_link(payload: LinkInput, request: Request) -> LinkResponse:
        check_write_origin(request)
        try:
            async with get_container(request.app).database.transaction() as session:
                row = MenuLink(id=uuid4(), **await validate_application(payload, session))
                session.add(row)
                await session.flush()
                result = await resolve_link(row, session)
            return result
        except SQLAlchemyError as error:
            raise HTTPException(503, "Menu database unavailable; check migrations") from error

    @router.put("/{link_id}", response_model=LinkResponse)
    async def update_link(link_id: UUID, payload: LinkInput, request: Request) -> LinkResponse:
        check_write_origin(request)
        try:
            async with get_container(request.app).database.transaction() as session:
                row = await session.get(MenuLink, link_id)
                if row is None:
                    raise HTTPException(404, "Menu entry not found")
                for key, value in (await validate_application(payload, session)).items():
                    setattr(row, key, value)
                await session.flush()
                result = await resolve_link(row, session)
            return result
        except SQLAlchemyError as error:
            raise HTTPException(503, "Menu database unavailable; check migrations") from error

    @router.delete("/{link_id}", status_code=204)
    async def delete_link(link_id: UUID, request: Request) -> None:
        check_write_origin(request)
        try:
            async with get_container(request.app).database.transaction() as session:
                row = await session.get(MenuLink, link_id)
                if row is None:
                    raise HTTPException(404, "Menu entry not found")
                await session.delete(row)
        except SQLAlchemyError as error:
            raise HTTPException(503, "Menu database unavailable; check migrations") from error

    return router
