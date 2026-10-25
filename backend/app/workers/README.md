# Celery monitoring

Workers and publishers emit native Celery task events. Start one central receiver
alongside the existing API/worker processes, from `backend/`:

```sh
../.venv/bin/python -m app.workers.event_monitor
```

Use the same broker and tracking settings as the application. Restart existing
API/worker processes to load event settings. The receiver reconnects on broker
failure and exits on SIGINT/SIGTERM. It needs no new dependencies or SQL tables.
Deploying/starting this additional process is a separate operational step.

The receiver feeds the existing Redis task tracking and its SSE invalidations;
the current worker/task UI needs no changes. Existing local signals and worker
presence remain the primary source and provide fallback if the receiver is down.
Delayed events cannot replace newer local state. Clocks should be synchronized.
Only tasks registered in this application's Celery registry are accepted.
Worker heartbeat/offline events update existing presence records.

App installation/check jobs marked `monitoring_managed` are excluded: their SQL
state and explicit progress/cancellation reporting remain authoritative.
The receiver accepts only task IDs/names, worker identity, timestamps, retry count
and mapped status; failure messages are generic. Arguments, keyword arguments,
results, tracebacks and exception text are not persisted or forwarded to the UI.
Native events on the broker may contain these sensitive fields, so broker access
must remain restricted like task-queue access itself.

No result backend is enabled. Events are transient monitoring, not guaranteed
job history. The receiver does not replay events missed during an outage, infer
success for unknown tasks, or modify domain job state.
