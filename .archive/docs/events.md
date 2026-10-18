# Events

Each application owns an `EventBus`. `TaskChanged` is a validated payload containing
`EventName.TASK_CHANGED`, a task UUID and `TaskStatus`. Explicit subscriptions run in
order; duplicate subscriptions are avoided and handler errors propagate visibly.

Workers publish events after committed state changes through the injected `EventPublisher`.
Cancellation also publishes a committed CANCELLED transition. `ValkeyEvents` uses channel
`app.events.v1`; each API process validates received payloads and invokes its local
connection manager. Application instances do not share mutable connection state.

Pub/Sub is best effort. Reconnects lose events; the selected task tracking store is the recovery source, while its records remain available.
Publishing failures are logged without turning successful domain operations into failures.
Sends have a timeout; the listener reconnects with bounded backoff. The frontend combines
notifications with automatic HTTP list refresh. `EVENTS_ENABLED=false` disables transport
for tests and offline development.

New events need explicit names and typed payloads plus corresponding wire validation.
Use direct service calls for straightforward control flow instead of opaque event chains.
Durable event delivery requires an outbox/replay design and is not provided here.
