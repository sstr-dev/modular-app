# Celery workers and monitoring

[Installation and operations](../../../docs/operations/operations.md#starting-processes) ·
[Jobs](../../../docs/guide/jobs.md) · [Settings](../../../docs/reference/settings.md#celery-and-monitoring)

## Processes and files

Run all commands from `backend/`:

| Process | Command | Notes |
| --- | --- | --- |
| Worker | `uv run --locked python -m app.workers.main` | Prefork pool, `WORKER_CONCURRENCY` processes; scale by adding workers with unique `WORKER_NAME`s |
| Beat | `uv run --locked python -m app.workers.beat` | Exactly one per deployment; sends `app.jobs.scheduler_tick` every 30 seconds |
| Event monitor (optional) | `uv run --locked python -m app.workers.event_monitor` | One per broker namespace, see below |

| File | Responsibility |
| --- | --- |
| `celery_app.py` | Celery app, broker, task events, Beat schedule; registers the task modules of `apps`, `jobs` and `plugins` explicitly |
| `config.py` | `WORKER_*` and `CELERY_BROKER_URL` settings |
| `lifecycle.py` | Maps worker ready/shutdown to `app.started`/`app.stopping` on a per-process event bus ([Events](../../../docs/reference/events.md#startup-and-shutdown)) |
| `presence.py` | One heartbeat thread per worker supervisor (presence lease in Redis) |
| `tracking.py` | Celery signal adapters for payload-free task status and worker identity |
| `event_monitor.py` | Central receiver of native Celery events |

A new domain task is registered by calling the domain's `register_tasks()` from
`celery_app.py`. Tasks open their own `database_scope` inside the worker
process. No result backend is configured.

## Event monitor

Workers and publishers emit native Celery task events (`worker_send_task_events`,
`task_send_sent_event`). The optional receiver turns them into the Redis task
tracking and its SSE invalidations used by **Administration → Workers**. Use the
same broker and tracking settings as the application. It reconnects after broker
failures and exits on SIGINT/SIGTERM.

Local signals and worker presence remain the primary source and keep working
when the receiver is down. Delayed events cannot replace newer local state;
clocks should be synchronized. Only tasks registered in this application's Celery
registry are accepted (`celery.*` internals are skipped). Worker heartbeat and
offline events update existing presence records.

Tasks declared `monitoring_managed` (app installation/check) are excluded: their
SQL state and explicit progress/cancellation reporting remain authoritative.
The receiver keeps only task IDs/names, worker identity, timestamps, retry count
and mapped status; failure messages are generic. Arguments, keyword arguments,
results, tracebacks and exception text are not persisted or forwarded to the UI.
Native events on the broker may contain these fields, so restrict broker access
like task-queue access itself.

Events are transient monitoring, not job history. The receiver does not replay
events missed during an outage, infer success for unknown tasks, or modify
domain job state.
