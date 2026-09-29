"""HTTP access to the shared DataStore, also discoverable through RPC."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import AfterValidator, BaseModel, ConfigDict, JsonValue

from app.api.fastapi.navigation import check_write_origin
from app.core.database.datastore import DataStore, validate_name
from app.core.lifecycle.container import get_container

Name = Annotated[str, AfterValidator(validate_name)]


class ItemInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    namespace: Name
    key: Name
    value: JsonValue


class ItemResponse(BaseModel):
    namespace: str
    key: str | None
    value: JsonValue


class NamespaceResponse(BaseModel):
    namespaces: list[str]


class DeleteResponse(BaseModel):
    count: int


def get_store(request: Request) -> DataStore:
    return get_container(request.app).datastore


Store = Annotated[DataStore, Depends(get_store)]


def create_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1/datastore", tags=["datastore"])

    @router.get("/list", response_model=NamespaceResponse)
    async def list_namespaces(store: Store) -> NamespaceResponse:
        return NamespaceResponse(namespaces=await store.list_namespaces())

    @router.get("/item", response_model=ItemResponse)
    async def get_item(store: Store, namespace: Name, key: Name | None = None) -> ItemResponse:
        try:
            value = (await store.get_namespace(namespace) if key is None
                     else await store.get_item(namespace, key))
        except KeyError as error:
            raise HTTPException(404, "DataStore item not found") from error
        return ItemResponse(namespace=namespace, key=key, value=value)

    @router.post("/item", response_model=ItemResponse)
    async def set_item(request: Request, item: ItemInput, store: Store) -> ItemResponse:
        check_write_origin(request)
        try:
            await store.set_item(item.namespace, item.key, item.value)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        return ItemResponse(**item.model_dump())

    @router.delete("/item", response_model=DeleteResponse)
    async def delete_item(
        request: Request, store: Store, namespace: Name, key: Name | None = None
    ) -> DeleteResponse:
        """Delete one item, or clear a namespace when key is omitted."""
        check_write_origin(request)
        return DeleteResponse(count=await store.delete_item(namespace, key))

    return router
