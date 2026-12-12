# Activity Bridge

A built-in, disabled-by-default example plugin ([activity_bridge.py](activity_bridge.py),
registered in `plugins/registry.py`). Open **Administration → Plugins → Activity
Bridge → Start plugin** as a superuser. Plugin development in general:
[Plugins and modules](../../../../../docs/development/plugins.md).

The plugin subscribes to `auth.login_succeeded`, `apps.created`,
`api_keys.created`, `users.updated`, `app.started` and `app.stopping`. Trigger any of these actions, then open
**Datastore → plugin.activity_bridge**. Each `latest.<event>` entry contains
`event`, `data`, optional `caller`, and `received_at`.

Only the latest received value per event type is retained (at most six keys).
This is an activity snapshot, not a complete history or durable audit trail.
Writes from multiple processes replace the same key; it reflects the last
completed write, not guaranteed chronological event order.

The configuration's `events` list selects which of the six events to receive;
an empty list disables all subscriptions. Changes take effect through the
existing plugin restart lifecycle. Old datastore entries remain until deleted.

After saving a snapshot, the plugin emits the schema-free `activity.updated`
event with a dictionary containing `namespace`, `key`, and `source_event`.
Its `caller` is `plugin.activity_bridge`. Other plugins can subscribe after this
plugin has started, and the plugin binds the event to job rules, so
[event rules](../../../../../docs/guide/jobs.md#webhooks-and-event-rules) (e.g. a webhook)
can use it while the plugin runs. The incoming caller is preserved as supplied, including null.

Stopping the plugin removes its subscriptions. Datastore snapshots survive
restarts. Processing runs within the emitting API process and awaits the database
write; there are no background retries or cross-process event delivery. This
example sends no external requests and stores only the existing domain event
payloads, which exclude passwords, tokens, and raw API keys.


## Application lifecycle and caller objects

`app.started` and `app.stopping` are registered before FastAPI plugins start.
Subscribe through `context.events` during the plugin's `start()` hook. Their data
contains `application`, `process`, and `pid`. FastAPI dispatches stopping before
closing plugin subscriptions and database resources. Ordinary handler exceptions
are logged and do not prevent other lifecycle handlers from running.

Handlers may add an optional keyword parameter `callerobject=None`. The emitter
passes its object explicitly via `emit(..., callerobject=self)`; the bus preserves
identity and never copies or serializes it. Handlers without it receive
`(event, data, caller)`. The optional `caller` string remains separate. Neither value
is proof of identity or authorization. Activity Bridge emits itself as the
callerobject of `activity.updated`.

For FastAPI lifecycle events the object is the FastAPI app; for Celery it is the
Celery app. Worker-imported integrations subscribe through
`app.workers.celery_app.worker_lifecycle.bus` before startup. API plugins are not
automatically loaded in Celery. Celery events have `process=worker` for the
supervisor or `process=pool` for pool-process hooks. Each process has its own bus
and persistent asyncio runner for lifecycle handlers; this loop is not the loop
used by application tasks. Do not share loop-bound resources between them.

Keep pool-start handlers short: Celery imposes a four-second startup limit.
Stopping hooks are best effort; forced termination cannot guarantee cleanup.
See the [Celery signals documentation](https://docs.celeryq.dev/en/stable/userguide/signals.html).


Lifecycle snapshots use `latest.app.started` and `latest.app.stopping`.
Enable the plugin before the next API restart to capture startup: past events
are not replayed when enabling a plugin. Stopping the plugin itself does not
emit `app.stopping`; that event belongs to application shutdown. If a saved
configuration explicitly lists events, add these two names to that list (or
save `{}` to use all defaults).

## Routes and Celery task

The plugin also demonstrates per-endpoint access and route prefixes:
`GET /api/v1/integrations/activity/info` (public) and
`GET /api/v1/activity/events` (`apps:read`), both only while the plugin runs.
Its Celery task `plugin.activity_bridge.summarize_activity` takes a list of
event names and returns counts per name; publish it with Celery's `send_task`.
See [public routes and Celery tasks](../../../../../docs/development/plugins.md#public-routes-and-celery-tasks).
