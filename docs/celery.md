# Celery and task lifecycle

`create_celery()` configures JSON-only messaging with bounded publishing waits and an
expiring result backend. `build_worker()` dynamically loads configured module factories
and calls worker hooks. The tasks module registers `app.tasks.example` and `app.tasks.add` with `shared=False`.
Their adapters validate input and own tracking/event resources for each run.

## Example operation

Input: `message` (1–1000 characters), `duration_seconds` (integer, 0–60). The API default
duration is zero for quick jobs; the frontend starts with five seconds so cancellation
can be exercised. The worker waits in one-second async steps and returns an uppercase
message. No database transaction is held during a wait.

```text
POST example → PENDING + retained payload committed → Celery publish
Worker → atomic claim to STARTED → cooperative steps → SUCCESS + result
                                      ↘ domain error → FAILURE + sanitized error
POST cancel → PENDING/STARTED/RETRY conditionally becomes CANCELLED
POST retry → new PENDING task from retained input; old attempt remains unchanged
```

## Controls and concurrency

`GET /api/v1/tasks` returns newest-first pagination, total count and an optional status
filter. Limit is 1–100, offset is nonnegative. Task responses include `can_cancel` and
`can_retry` so frontend controls follow application state. Controls validate state again
on the server because a worker may finish after a list response.

Cancellation is idempotent for CANCELLED records. Completed/failed tasks return 409.
Pending cancelled messages may remain in the broker but cannot be claimed. Running
examples observe cancellation between steps. Completion/failure writes require STARTED,
so late worker writes cannot overwrite a committed cancellation. No OS process is killed.
The Celery backend may report SUCCESS with no result for a skipped/cancelled adapter;
the selected application tracking store remains authoritative for the user's task state.

Retry accepts FAILURE/CANCELLED with retained input and creates a new UUID. Repeating a
retry request deliberately creates another attempt; there is no idempotency-key facility.
Legacy tasks have null input and cannot be replayed safely. RETRY is reserved for future
explicit retry policies; this UI action creates a new PENDING record instead.

## Durability and failure handling

Record creation commits before publish so even fast workers see their record. Broker
failure returns HTTP 503 with the persisted ID. A conditional failure update does not
overwrite a task already claimed by a worker. Network failure can still leave dispatch
confirmation ambiguous; there is no database/broker distributed transaction.

The selected tracking backend stores state and a small result. SQL is optional. Valkey DB 0 is the broker,
DB 1 is Celery's result backend (24-hour expiration), and DB 2 carries Pub/Sub connections.
Unknown IDs return 404 instead of trusting Celery's ambiguous PENDING state.

Atomic claims prevent duplicate example execution, not arbitrary exactly-once external
side effects. Early acknowledgements and worker crashes may leave STARTED records.
Automatic retries and crash recovery are deliberately not inferred. Future tasks must
define idempotency, retryable errors, bounded backoff and safe cancellation checkpoints.

```bash
python -m app.workers.main
./scripts/logs.sh worker
```

Default worker concurrency and prefetch are one, appropriate for SQLite development.
When SQL tracking is selected, use PostgreSQL for larger concurrency. See the official
[Celery worker controls](https://docs.celeryq.dev/en/stable/userguide/workers.html) for the
distinction between revoking messages and forcibly terminating worker processes.

## Worker presence and attribution

The worker supervisor owns a Valkey heartbeat bootstep. The bound task adapter passes its
instance UUID and actual Celery hostname to the executor, which records them atomically
with the STARTED claim. Cancellation, failures and completion retain that attribution;
a retry begins unassigned. Heartbeat expiry does not trigger task re-execution.
See [worker registration](workers.md) for configuration, status API and limitations.

## Selectable task tracking and addition task

Task tracking defaults to Redis/Valkey, independently of Celery's broker and result backend.
Use the same settings on FastAPI, Flask and every worker:

| Setting | Default | Purpose |
| --- | --- | --- |
| `TASK_TRACKING_BACKEND` | `redis` | `redis` or `database` |
| `TASK_TRACKING_URL` | `redis://127.0.0.1:6379/4` | Tracking store |
| `TASK_TRACKING_PREFIX` | `app.tasks.v1` | Application key namespace |
| `TASK_TRACKING_TTL_SECONDS` | `604800` | Seven days from task creation; minimum one hour |

Compose uses `redis://valkey:6379/4`. In Redis mode, submission, status, history, cancellation,
retry, input/result retention and worker assignment do not read or write SQL task records.
Records and sorted indexes are independent of Celery's result backend. Atomic optimistic
transactions protect claims and conditional updates, preventing duplicate claims and late
completion from overwriting cancellation. History supports status filters and pagination.

TTL is fixed from creation, not extended by progress or retry of the original record.
Choose a retention interval longer than the maximum queue delay and execution time.
Expired records cannot be queried, executed or retried; retry before expiry creates a new
ID with a new retention interval. Indexes are pruned during writes and list queries and
expire after inactivity. Redis persistence/eviction policy determines survival of restarts;
this is not a durable SQL archive. Deploy against a single Redis/Valkey instance, not Redis
Cluster (the history script and transactions access multiple keys).

Set `TASK_TRACKING_BACKEND=database` to retain the existing SQL behavior and apply existing
migrations before starting. Both example types use the existing JSON columns; this change
needs no new migration. Switching backends does not copy old records. Drain workers before
switching, then restart all producers and workers together. Pending tasks must finish on
the store that contains their records. Existing SQL history remains available when SQL
tracking is selected again. Worker metadata persistence is a separate optional setting.
Other installed modules may still require SQL even when task tracking uses Redis.

The second example task, `app.tasks.add`, accepts finite numeric `a` and `b` (each between
-1e100 and 1e100) and returns `{"sum":5.0}` for `{"a":2,"b":3}`. Arithmetic uses Python
floating-point values. The worker registers both addition and uppercase-message handlers,
so both appear in worker metadata. Both support the same status, cancellation and retry
operations; addition normally finishes too quickly for cancellation after it starts.

Submit through `POST /api/v1/tasks/add` in FastAPI or Flask (with `/legacy` when mounted).
For internal WebSocket dispatch, use `tasks.add` with named `params.payload` containing
`a` and `b`. Both task manager frontends provide an **Add numbers** form and show the sum.
Worker or in-app producers can pass a validated `AddPayload` to `TaskService.create` using
the existing `task_service_scope`. Route `app.tasks.add` in `TASK_ROUTES` when selecting a
special queue/context; otherwise it uses the default `celery` queue.



## Declare a Celery task directly

The repository's `worker.py` registers functions using
`application.task(name=..., shared=False, bind=True)(function)`. The equivalent decorator
is supported inside a module's `register_worker(application, settings)` hook:

```python
from celery import Celery
from app.config.settings import Settings


def register_worker(application: Celery, settings: Settings) -> None:
    @application.task(name="arithmetic.add", shared=False)
    def add(a: float, b: float) -> float:
        return a + b
```

Return this hook in the module's worker-role descriptor. The loader invokes it on the
specific worker application after configuring its task base. No import-time Celery
singleton is needed. `shared=False` keeps registration local to that application;
`@shared_task` uses Celery's shared registration mechanism and is not the pattern used
for role-isolated module loading here. Use `bind=True` when the function needs its Celery
request (for example `self.request.hostname`). Type annotations alone do not validate
plain Celery arguments; validate untrusted input explicitly in the adapter.

This minimal `arithmetic.add` is a plain Celery task: it does not create an application
tracking record, appear in the task manager, or implement cooperative cancellation.
It still appears among registered worker task names. Submit it from a synchronous
producer using an explicitly constructed Celery application:

```python
from app.config.settings import Settings
from app.tasks.celery_app import create_celery

celery = create_celery(Settings())
try:
    result = celery.send_task("arithmetic.add", kwargs={"a": 2, "b": 3})
    print(result.id)
finally:
    celery.close()
```

If that producer has registered the task locally, the equivalent call is
`celery.tasks["arithmetic.add"].delay(a=2, b=3)` or `.apply_async(kwargs={...})`.
Calling the Python function directly runs locally rather than enqueueing it.
Move synchronous Celery publishing off an async HTTP event loop with `asyncio.to_thread`.
Do not block inside another task waiting for its result.

## Use the tracked examples

The built-in `app.tasks.example` and `app.tasks.add` adapters require a pre-created
tracking ID and a validated payload. Calling their `.delay(a=2, b=3)` directly is not
supported: their worker signature is `(task_id, payload)`. Use the application service,
HTTP API or WebSocket method so tracking exists before the message is published.

```python
import asyncio
from app.config.settings import Settings
from app.modules.tasks.domain import AddPayload
from app.tasks.services import task_service_scope


async def main() -> None:
    async with task_service_scope(Settings()) as tasks:
        task = await tasks.create(AddPayload(a=2, b=3))
        print(task.id)
        # Poll tasks.get(task.id) later; completion is asynchronous.


asyncio.run(main())
```

Inside an existing async application, await that coroutine instead of calling
`asyncio.run`. The FastAPI container also exposes `container.tasks` for same-loop use.
Flask and worker producers can use the scope above without sharing async resources.

```bash
curl -X POST http://127.0.0.1:8000/api/v1/tasks/add \
  -H 'Content-Type: application/json' -d '{"a":2,"b":3}'
# Replace TASK_ID with the returned id.
curl http://127.0.0.1:8000/api/v1/tasks/TASK_ID
```

Equivalent WebSocket request to `/websocket`:

```json
{"jsonrpc":"2.0","method":"tasks.add","params":{"payload":{"a":2,"b":3}},"id":1}
```

For uppercase conversion, submit `ExamplePayload(message="Hello", duration_seconds=2)`
or POST its JSON fields to `/api/v1/tasks/example`. Flask exposes the same routes at
port 8001, or under `/legacy` when integrated/proxied. Results and task-control contracts
are shared across transports.

## Add another tracked task type

The current task manager explicitly supports four task types; Celery registration alone
does not extend its contracts. To add another tracked operation, update:

1. `domain.py`: stable `TaskType`, validated input/result models, `TaskPayload` and
   `TaskResult` unions, and the `task_type(payload)` dispatch mapping.
2. `worker.py`: registration and input validation for the new task name.
3. `execution.py`: domain operation within the existing claim/state-transition flow.
4. HTTP, Flask and internal RPC adapters: explicitly expose creation and input models.
5. Frontend input/result presentation when users should submit it from the task manager.

The repositories store JSON input/results, so a new operation usually needs no SQL
migration. Reuse the existing cancellation and worker-attribution transitions; avoid
putting business operations in repository code. A separate module can instead own its
own service/tracking contract and register its own HTTP/RPC adapters.


## Optional percentage progress

`app.tasks.progress` calculates the sum of squares from 1 through `steps` in batches.
Submit `POST /api/v1/tasks/progress` with `steps` (1–60, default 20), `delay_seconds`
(0.1–1, default 0.25), and `report_progress` (default true). Flask exposes the same route;
WebSocket uses `tasks.progress` with these fields inside `params.payload`. In-app producers
pass `ProgressPayload` to `TaskService.create`.

Task responses include nullable `progress` (0–100). Existing examples and requests with
`report_progress=false` have null progress, so no percentage is displayed. Both frontends
include a reporting checkbox and render a progress bar when a value exists. The static
frontend refreshes on events/polling; Flask/Jinja shows the value at page refresh.

The executor's reusable `report_progress(task_id, completed, total)` method commits an
update to the selected store and then publishes `TaskChanged` with the percentage.
It requires an opted-in record (initial progress 0), a positive total, valid completed
count and STARTED state. Running updates are monotonic and capped at 99; the atomic
SUCCESS transition alone sets 100. Updates cannot overwrite cancelled/completed state.
Cancellation or failure preserves the last percentage; retry starts at 0 with a new ID.
Other task types opting in must initialize their tracking record's progress as well.

The example returns `completed_steps` and `sum_squares`; for 3 steps the sum is 14.
It checks cancellation between batches whether reporting is enabled or disabled.
Progress describes completed work, not an estimated completion time. Redis retains its
original TTL. SQL requires migration `0005_task_progress` before the updated application
reads task records. Apply it with `./scripts/migrate.sh` before restarting SQL-backed services.

## Routing demonstration

`app.tasks.reverse` accepts `ReversePayload(text=...)` and returns the reversed text in
`message`. The [two-worker example](worker-routing.md) assigns it exclusively to a second
worker via `WORKER_TASKS`, `WORKER_QUEUES` and producer task routes.
