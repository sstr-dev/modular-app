# Two-worker routing example

This example uses two worker instances with different registered task sets and queues.
Both use the same code/image, broker, tracking store and module configuration. The new
`app.tasks.reverse` task reverses a text string, reusing tracking, cancellation, retries
and actual worker attribution. It requires no additional schema migration.

| Instance | Queues | Registered application tasks |
| --- | --- | --- |
| `primary@...` | `celery` by default | `app.tasks.example`, `app.tasks.add`, `app.tasks.progress` |
| `routing@...` | `routing-demo` | `app.tasks.reverse` |

`WORKER_TASKS` is an optional JSON array of exact registered task names. Missing/null means
all application tasks from loaded modules; `[]` permits none. Unknown names fail startup.
The filter runs after module registration and before the worker starts, so discovery's
`task_types` reflects the effective set. Celery's built-in tasks are not filtered.
`APP_MODULES` still controls which modules are available before this filter is applied.

Routing and registration are separate: producers route messages using `TASK_ROUTES`;
workers consume only `WORKER_QUEUES`. Celery does not consult the Valkey worker registry to
select a capable worker. Never attach a worker to a queue carrying handlers it does not
register: such messages may be rejected as unregistered tasks rather than forwarded.

## Container example

The optional Compose profile `routing` starts `worker-routing` alongside the primary worker.
The shared producer configuration routes `app.tasks.reverse` to `routing-demo`. The primary
worker always excludes reverse; without the optional worker, reverse tasks remain queued.
Keep `WORKER_QUEUES` at its default and `EXAMPLE_TASK_QUEUE=celery` for this example.

```bash
./scripts/compose.sh -f compose.app.yml --profile routing build
./scripts/compose.sh -f compose.app.yml --profile routing up -d
```

For an existing installation, apply outstanding migrations using the procedure in the
[container guide](containers.md#database-and-migration-lifecycle) before replacing SQL-using
services. Open `http://127.0.0.1:8080/` and check the Workers panel: two distinct names,
queues and task sets should appear. Use **Routing demo: reverse text**, or submit via HTTP:

```bash
curl -X POST http://127.0.0.1:8080/api/v1/tasks/reverse \
  -H 'Content-Type: application/json' -d '{"text":"routing works"}'
curl -X POST http://127.0.0.1:8080/api/v1/tasks/add \
  -H 'Content-Type: application/json' -d '{"a":2,"b":3}'
curl http://127.0.0.1:8080/api/v1/workers
# Replace TASK_ID with each returned task id.
curl http://127.0.0.1:8080/api/v1/tasks/TASK_ID
```

Expected after completion: reverse returns `{"message":"skrow gnituor"}` and a worker name
starting with `routing@`; addition returns `{"sum":5.0}` with `primary@`. Check both the
result and `worker_id`/`worker_name` rather than assuming SUCCESS proves correct routing.
The static and Flask task tables show the actual assigned worker.

To demonstrate queue isolation, stop only the second worker after its current work finishes:

```bash
./scripts/compose.sh -f compose.app.yml --profile routing stop worker-routing
```

Submit another reverse task and an addition task. The reverse task should stay PENDING
with no worker assignment while addition completes on the primary worker. Then resume:

```bash
./scripts/compose.sh -f compose.app.yml --profile routing up -d --no-deps worker-routing
```

The queued reverse task should complete on the restarted routing instance, which receives
a new worker UUID. This observation assumes no other consumers use `routing-demo`.
For logs use `./scripts/compose.sh -f compose.app.yml --profile routing logs -f worker worker-routing`.
Stop the example with `./scripts/compose.sh -f compose.app.yml --profile routing down`; named
volumes remain. These commands target the container stack, not local shell-script processes.

## Local example

Set producer routing in `.env` before starting/restarting the API and Flask:

```dotenv
TASK_ROUTES={"app.tasks.reverse":{"queue":"routing-demo"}}
WORKER_NAME=primary@%h
WORKER_QUEUES=["celery"]
WORKER_TASKS=["app.tasks.example","app.tasks.add","app.tasks.progress"]
```

Start the local stack with `./scripts/start.sh` (or restart after changing `.env`). Start
the second worker separately in another terminal from the repository root:

```bash
WORKER_NAME='routing@%h' \
WORKER_QUEUES='["routing-demo"]' \
WORKER_TASKS='["app.tasks.reverse"]' \
uv run --locked python -m app.workers.main
```

Use the same requests on port 8000. The second process shares tracking settings from
`.env`, while the command overrides its name, queue and task set. Ctrl+C stops it;
`./scripts/stop.sh` does not own this separately launched worker. Drain its jobs before
changing configuration, then stop both workers and restore the intended `.env` settings.

## In-app and WebSocket submission

Pass `ReversePayload(text="routing works")` to `TaskService.create`, or call
`tasks.reverse` over `/websocket` with `params.payload.text`. `rpc.discover` lists the
method. Flask exposes `POST /api/v1/tasks/reverse`, prefixed with `/legacy` when mounted.
Every producer must have the same task route; direct producers with a different route
can send the message to a worker that cannot handle it. Worker presence records show
capabilities but do not provide an automatic routing fallback.
