# Agents

`ExampleAgent` is a separate process using settings and typed WebSocket envelopes, with
no persistence dependency. Configure `AGENT_URL`, `AGENT_NAME`, `AGENT_HEARTBEAT_SECONDS`
and `AGENT_BACKOFF_MAX`.

```bash
python -m app.agents.example
```

The agent sends `hello`, validates `welcome`, logs task events and sends application
heartbeats during idle periods. The WebSocket library also supplies transport pings.
Connection/protocol errors trigger bounded exponential backoff with small jitter,
reset after a successful handshake. The default maximum is 30 seconds.

SIGINT/SIGTERM cancel receive or reconnect waits; socket contexts close during shutdown.
The container agent uses `ws://api:8000/ws`. External agents may use the same public
reverse-proxy endpoint as the browser. Agent identity authentication is an extension point.
