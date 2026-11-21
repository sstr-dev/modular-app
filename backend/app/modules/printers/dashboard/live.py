"""Printer RPC methods and Redis-backed subscriptions."""

import asyncio
import uuid
from typing import Any

from pydantic import Field

from app.api.rpc import Connection, Params, RpcError, register
from app.core.exceptions import DomainError
from app.modules.agents.store import communication_store
from app.modules.printers.control import load_history
from app.modules.printers.dashboard.overview import overview, visible_dashboard
from app.modules.printers.wire import PrinterHistoryRequest
from app.modules.rbac.service import get_user_permission_keys


class Filters(Params):
    printer_id: uuid.UUID | None = Field(default=None, strict=False)
    skip: int = Field(default=0, ge=0)
    limit: int = Field(default=24, ge=1, le=100)
    group: str | None = Field(default=None, max_length=128)
    include_inactive: bool = False


def update_frame(
    previous: dict[str, Any] | None, current: dict[str, Any]
) -> dict[str, Any]:
    if previous is None:
        return {"type": "snapshot", **current}
    old = {row["id"]: row for row in previous["data"]}
    order = [row["id"] for row in current["data"]]
    return {
        "type": "update",
        "data": [row for row in current["data"] if row != old.get(row["id"])],
        "removed": [identity for identity in old if identity not in order],
        "order": order,
        "count": current["count"],
        "live_available": current["live_available"],
    }


async def list_printers(connection: Connection, params: Filters) -> dict[str, Any]:
    async with connection.factory() as session:
        user = await connection.authorize(session, "printers:read")
        if params.printer_id is not None:
            await connection.authorize(session, "printers:details")
        keys = await get_user_permission_keys(session=session, user_id=user.id)
        return visible_dashboard(
            await overview(
                session,
                params.skip,
                params.limit,
                params.group,
                params.printer_id,
                params.include_inactive,
            ),
            user.is_superuser or "printers:details" in keys,
        ).model_dump(mode="json")


async def subscribe(connection: Connection, params: Filters) -> dict[str, str]:
    async def updates(identity: str) -> None:
        async with communication_store() as store, store.redis.pubsub() as subscription:
            await subscription.subscribe(store.dashboard_channel)
            previous = None
            while True:
                current = await list_printers(connection, params)
                await connection.notify(
                    "printers.changed",
                    {"subscription": identity, **update_frame(previous, current)},
                )
                previous = current
                await subscription.get_message(
                    ignore_subscribe_messages=True, timeout=15
                )
                await asyncio.sleep(0.25)
                for _ in range(100):
                    if not await subscription.get_message(
                        ignore_subscribe_messages=True, timeout=0
                    ):
                        break

    return {"subscription": connection.subscribe(updates)}


register("printers.list", Filters, list_printers, permission="printers:read")
register("printers.subscribe", Filters, subscribe, permission="printers:read")


class HistoryParams(Params):
    printer_id: str = Field(min_length=1, max_length=36)
    skip: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=50)


async def history(connection: Connection, params: HistoryParams) -> dict[str, Any]:
    try:
        printer_id = uuid.UUID(params.printer_id)
    except ValueError:
        raise RpcError(-32602, "Invalid printer ID") from None
    async with connection.factory() as session:
        await connection.authorize(session, "printers:read")
        await connection.authorize(session, "printers:details")
    try:
        result = await load_history(
            connection.factory,
            printer_id,
            PrinterHistoryRequest(skip=params.skip, limit=params.limit),
        )
    except DomainError as exc:
        raise RpcError(-32002, exc.detail) from None
    async with connection.factory() as session:
        await connection.authorize(session, "printers:read")
        await connection.authorize(session, "printers:details")
    return result.model_dump(mode="json")


register("printers.history", HistoryParams, history, permission="printers:details")
