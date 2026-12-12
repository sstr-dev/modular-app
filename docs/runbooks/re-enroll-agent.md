# Re-enroll an Agent

[Runbooks](README.md) · [Agents](../guide/agents.md) · [Printer agent pattern](../architecture/printer-agent-pattern.md)

An agent needs a new registration when its credential file is lost, it moves
to another host, or its credential was rotated or revoked.

```mermaid
flowchart TB
    symptom["Agent offline or rejected"]
    enabled{"Agent enabled<br/>in Administration → Agents?"}
    enable["Enable it again<br/>(credential is reused)"]
    issue["Issue a new registration<br/>(revokes the old credential)"]
    start["Start the agent with<br/>--enrollment-file within 10 minutes"]
    online["Agent online, configuration applied"]

    symptom --> enabled
    enabled -->|"no"| enable --> online
    enabled -->|"yes"| issue --> start --> online
```

## Check First

- **Administration → Agents**: enabled? last messages? configuration error?
- Agent log: can it reach `AGENT_BACKEND_URL` (including `/api/v1/agents`)?
  WebSocket allowed by the proxy, message size limits equal on both sides?

## Steps

1. Open the agent's detail panel and issue a new **registration**; download
   the JSON. This revokes the previous credential.
2. On the agent host, from the agent's working directory:

   ```sh
   modular-app-agent --enrollment-file /path/to/registration.json
   # source checkout: python -m agent.main --enrollment-file …
   ```

   The registration is valid once and for ten minutes; the new credential is
   saved in `.agent/credentials.json`.
3. Remove the registration file from the host.

## Verify

- The agent list shows it online with its version.
- Configuration revision is applied (no *pending* or *config error* badge in
  the topology view).
- Printers of its instances report live state again.

Commands queued while the agent was offline expired; repeat them after
checking the printer.
