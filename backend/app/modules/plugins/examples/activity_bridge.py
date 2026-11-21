"""Mirror selected domain events into six bounded datastore snapshots."""

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.core.datetime import get_datetime_utc
from app.core.event_bus import EventData
from app.modules.plugins.base import (
    Plugin,
    PluginConfig,
    PluginContext,
    public_endpoint,
    route_prefix,
)
from app.modules.plugins.schemas import PluginManifest
from app.modules.rbac.dependencies import require_permission

type ActivityEvent = Literal[
    "auth.login_succeeded",
    "apps.created",
    "api_keys.created",
    "users.updated",
    "app.started",
    "app.stopping",
]


class ActivityConfig(PluginConfig):
    events: list[ActivityEvent] = Field(
        default_factory=lambda: list[ActivityEvent](
            [
                "auth.login_succeeded",
                "apps.created",
                "api_keys.created",
                "users.updated",
                "app.started",
                "app.stopping",
            ]
        )
    )


router = APIRouter(tags=["Plugin: Activity Bridge"])


@router.get(
    "/info",
    summary="Get public Activity Bridge information",
    description=(
        "Returns the plugin identifier and a short integration description. "
        "No authentication is required. The plugin must be enabled and running. "
        "No user activity or configuration is exposed."
    ),
    response_description="Public plugin metadata.",
    responses={409: {"description": "The plugin is disabled or not running."}},
)
# this marks the route as public
@public_endpoint
# add an additional prefix
@route_prefix("/integrations/activity")
async def info() -> dict[str, str]:
    return {
        "plugin": "activity_bridge",
        "description": "Application activity integration",
    }


@router.get(
    "/events",
    summary="List supported Activity Bridge events",
    description=(
        "Returns the event names supported by this integration, including user "
        "login, application creation, API key creation, user updates, and application "
        "startup/shutdown. This is the supported event catalog, not event history "
        "or the currently configured subscriptions. Requires an authenticated user "
        "with apps:read permission, or a superuser. The plugin must be running."
    ),
    response_description="Supported event names in the events array.",
    dependencies=[Depends(require_permission("apps:read"))],
    responses={
        401: {"description": "Authentication is missing or invalid."},
        403: {"description": "The authenticated user lacks apps:read permission."},
        409: {"description": "The plugin is disabled or not running."},
    },
)
@route_prefix("/activity")
async def supported_events() -> dict[str, list[str]]:
    return {"events": list(ActivityConfig().events)}


def summarize_activity(events: list[str]) -> dict[str, int]:
    """Example worker task; receives JSON data, never an API plugin instance."""
    counts: dict[str, int] = {}
    for event in events:
        counts[event] = counts.get(event, 0) + 1
    return counts


class ActivityBridge(Plugin):
    manifest = PluginManifest(
        id="activity_bridge",
        name="Activity Bridge",
        version="1.0.0",
        description="Example integration: mirror the latest application activities into the datastore and emit activity.updated.",
    )
    config_model = ActivityConfig
    router = router
    tasks = (summarize_activity,)

    async def start(self, context: PluginContext, config: BaseModel) -> None:
        settings = ActivityConfig.model_validate(config.model_dump())
        self.context = context
        context.events.register("activity.updated")
        # Optional: allow event rules (e.g. webhooks) on activity.updated.
        context.bind_job_rules("activity.updated")
        for event in dict.fromkeys(settings.events):
            context.events.subscribe(event, self.receive)

    async def receive(
        self, event: str, data: EventData, caller: str | None = None
    ) -> None:
        key = f"latest.{event}"
        await self.context.datastore.set_item(
            self.context.namespace,
            key,
            {
                "event": event,
                "data": data.model_dump(mode="json")
                if isinstance(data, BaseModel)
                else data,
                "caller": caller,
                "received_at": get_datetime_utc().isoformat(),
            },
        )
        await self.context.events.emit(
            "activity.updated",
            {"namespace": self.context.namespace, "key": key, "source_event": event},
            caller=f"plugin.{self.context.id}",
            callerobject=self,
        )

    async def stop(self) -> None:
        self.context.events.close()
