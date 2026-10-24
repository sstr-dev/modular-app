"""Superuser administration of shared module and plugin data."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request

from app.core.schemas import ErrorResponse
from app.modules.auth.dependencies import get_current_active_superuser
from app.modules.datastore.schemas import (
    DeleteResponse,
    ItemInput,
    ItemResponse,
    Name,
    NamespaceResponse,
)
from app.modules.datastore.service import DataStore


async def get_store(request: Request) -> DataStore:
    return DataStore(request.app.state.module_session_factory)


Store = Annotated[DataStore, Depends(get_store)]


def create_router() -> APIRouter:
    router = APIRouter(
        prefix="/datastore",
        tags=["datastore"],
        dependencies=[Depends(get_current_active_superuser)],
        responses={
            401: {"model": ErrorResponse, "description": "Authentication required"},
            403: {
                "model": ErrorResponse,
                "description": "Active superuser required; API-key restrictions apply",
            },
            404: {
                "model": ErrorResponse,
                "description": "User or requested item not found",
            },
        },
    )

    @router.get("/list", response_model=NamespaceResponse)
    async def list_namespaces(store: Store) -> dict[str, Any]:
        """List registered namespaces, including empty ones. Requires a superuser."""
        return {"namespaces": await store.list_namespaces()}

    @router.get("/item", response_model=ItemResponse)
    async def get_item(
        store: Store, namespace: Name, key: Name | None = None
    ) -> dict[str, Any]:
        """Read an item, or all items when key is omitted; missing items return 404."""
        try:
            value = (
                await store.get_namespace(namespace)
                if key is None
                else await store.get_item(namespace, key)
            )
        except KeyError as error:
            raise HTTPException(404, "DataStore item not found") from error
        return {"namespace": namespace, "key": key, "value": value}

    @router.post("/item", response_model=ItemResponse)
    async def set_item(item: ItemInput, store: Store) -> dict[str, Any]:
        """Create or replace a JSON value atomically; register its namespace if absent."""
        try:
            await store.set_item(item.namespace, item.key, item.value)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        return item.model_dump()

    @router.delete("/item", response_model=DeleteResponse)
    async def delete_item(
        store: Store, namespace: Name, key: Name | None = None
    ) -> dict[str, Any]:
        """Delete one item, or clear a namespace when key is omitted."""
        return {"count": await store.delete_item(namespace, key)}

    @router.post("/namespace", response_model=NamespaceResponse)
    async def register_namespace(store: Store, namespace: Name) -> dict[str, Any]:
        """Register an empty namespace idempotently. Requires a superuser."""
        await store.register_namespace(namespace)
        return {"namespaces": [namespace]}

    @router.delete("/namespace", response_model=DeleteResponse)
    async def delete_namespace(store: Store, namespace: Name) -> dict[str, Any]:
        """Remove a namespace and all its items; count is zero if absent."""
        return {"count": int(await store.delete_namespace(namespace))}

    return router


router = create_router()
