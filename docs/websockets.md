# WebSocket API

Browser clients and external agents connect to `/ws` using the same versioned JSON text
envelopes. The frontend container proxies WebSocket upgrades to the API without changing
the public URL. Local development connects directly to FastAPI.

```json
{"version":1,"type":"hello","agent_name":"example-agent"}
```

The server returns a `welcome` envelope. A `ping` optionally includes a UUID `request_id`;
the corresponding `pong` echoes it. Server notifications use `type: "event"` and a typed
payload with `name: "task.changed"`, `task_id` and `status`. The authoritative schemas
are in `api/websocket/schemas.py`. Clients cannot publish application task events.

Invalid JSON, unknown fields and invalid message types produce a controlled `error`
envelope while retaining the connection. Binary frames close with code 1003. Oversized
frames close with 1009; both application and Uvicorn transport enforce configured limits.

The connection manager serializes sends per socket, bounds send/lock waits and broadcasts
concurrently to peers. Broken connections are removed. Connections remain process-local;
Valkey bridges worker events to each API process. Reconnection provides no replay, so
clients refresh task state over HTTP.

Agent names are metadata, not authenticated identity. Before public deployment add
credentials, Origin restrictions, quotas and subscriptions filtered by authorization.
The development service broadcasts task state events to every connected local peer.

## JSON-RPC function calls

Connect to `/websocket` for JSON-RPC 2.0 requests and notifications. The protocol follows
the request/result/error shape used by [Moonraker's WebSocket API](https://moonraker.readthedocs.io/en/latest/external_api/introduction/).
This is not a complete Moonraker implementation and uses this application's method names.
The Nginx frontend proxies both WebSocket paths.

Discover loaded modules and all callable functions:

```json
{"jsonrpc":"2.0","method":"rpc.discover","id":1}
```

The result contains `modules`, `methods` and `discovery_method`. Each method lists its
name, description, HTTP path, HTTP verb, named parameters and the internal handler’s
`input_schema` (JSON Schema). This schema is authoritative for WebSocket validation. Disabled
modules contribute no callable routes. The discovery method itself is always available.

The router explicitly opts in with `openapi_extra={"x-websocket-method": "tasks.list"}`
on its FastAPI route decorator, and attaches an internal adapter using
`@websocket_handler(ParamsModel, handler)` immediately below the route decorator.
The async handler receives `(websocket, validated_params)` and calls application services
directly. Its Pydantic parameter model should set `extra="forbid"`. A flag without a
handler fails startup. Unflagged routes are never callable through JSON-RPC.
Names must be unique; the `rpc.` prefix is reserved. Flagged routes must have one HTTP
method. Registration is performed at application startup, after module routers are loaded.
Restart the API to apply router changes. Register JSON-returning routes with ordinary
path/query parameters and JSON request bodies; uploads and streaming are not supported.

Available initial methods:

| Method | Named parameters |
| --- | --- |
| `tasks.list` | Optional `limit`, `offset`, `status` |
| `tasks.get` | `task_id` |
| `tasks.example` | `payload` containing the example task input |
| `tasks.reverse` | `payload` containing `text` |
| `tasks.progress` | `payload` containing `steps`, `delay_seconds`, optional `report_progress` |
| `tasks.add` | `payload` containing numeric `a` and `b` |
| `tasks.cancel` | `task_id` |
| `tasks.retry` | `task_id` |
| `workers.list` | Optional `limit`, `active_only` (default `true`) |
| `workers.history` | Optional `limit`, `offset` |

Example submission:

```json
{"jsonrpc":"2.0","method":"tasks.example","params":{"payload":{"message":"Hello","duration_seconds":2}},"id":2}
```

The response is `{"jsonrpc":"2.0","id":2,"result":...}` with the same task object
as the HTTP API. Subsequent calls can use its ID with `tasks.get` or `tasks.cancel`.
Parameters use the names reported by discovery; a JSON body is supplied under its route
parameter name (`payload` here). Unknown parameters are rejected. The internal Pydantic parameter model
checks types, required inputs, enum values and numeric bounds.

RPC dispatch validates input and directly awaits the registered internal handler in the
application event loop. There is no HTTP request, ASGI bridge, or endpoint dependency
resolution. Handlers obtain lifespan-owned services through `get_container(websocket.app)`.
The task and worker handlers reuse the same services as HTTP adapters, keeping durable
state and transaction handling in the application layer.

The socket carries headers, connection state and caller context. Any authorization needed
by an internal handler must be enforced by the WebSocket connection or a shared service
policy; HTTP-only middleware and `Depends` guards do not run during internal dispatch.
Handlers return JSON-serializable values or Pydantic models and raise `RpcError` for
controlled protocol errors. Unexpected exceptions become sanitized internal errors.

Requests accept string/integer/null IDs. Omit `id` for a notification: the operation runs
but no response is sent, including when the operation fails. A nonempty batch array is
processed sequentially; replies exclude notifications. Named-object `params` are supported;
positional arrays are rejected with invalid-parameter errors.

Error codes: parse error `-32700`, invalid request `-32600`, method not found `-32601`,
invalid parameters `-32602`, internal error `-32603`, and application rejections `-32000`.
Pydantic validation details accompany invalid-parameter responses. Internal server errors do
not expose tracebacks to the client. Task events on RPC connections use
`{"jsonrpc":"2.0","method":"notify_task_changed","params":[EVENT]}`.
An event may arrive before its associated response; correlate responses using `id`.

The existing `/ws` hello/ping/event protocol remains available for agents and the current
frontend. Sending a JSON-RPC request on `/ws` switches that connection to RPC notifications;
use `/websocket` when RPC is desired from the first frame. The same message-size limits,
send locks and send timeouts apply.

Task change notifications include nullable `progress`. A running progress update uses
status STARTED; percentage 100 is emitted only after successful completion.
