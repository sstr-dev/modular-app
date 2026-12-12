# Outages: Integrations, Redis, Worker

[Runbooks](README.md) · [System overview](../architecture/system-overview.md) · [Troubleshooting](../operations/operations.md#troubleshooting)

What keeps working when a dependency is down, and what to check.

```mermaid
flowchart LR
    integration["External system down<br/>HA, FilaMan/Spoolman, NetBox, ..."]
    redis["Redis / Valkey down"]
    worker["Worker or Beat down"]

    integration --> i1["Requests answer with a clear error (502);<br/>printing continues"]
    redis --> r1["No agent message store or commands;<br/>no NFC scan list; no job queue"]
    worker --> w1["Jobs, webhooks and schedules wait;<br/>API and print farm keep running"]
```

## External System

| System | Effect | Check |
| --- | --- | --- |
| Home Assistant | No plug energy or switching, no HA notifications | **App settings → Home Assistant → Test** |
| FilaMan / Spoolman | Spool list and booking fail; failed bookings are retried in the background and listed under the spool list; never a switch to the local inventory | **App settings → Spool inventory → Test**, API key permissions |
| Paperless-ngx, NetBox, Wazuh | Documents, links or inventory data not shown | **Test** in the section; TLS settings (`tls_verify`) |
| SMTP, Pushover | Notifications not delivered (only logged) | **Notifications → Test** |
| OIDC provider | SSO login fails; password login still works if enabled | Provider status, callback URL, public URL |

## Redis / Valkey

- Agent messages, presence, telemetry buffer and commands live in Redis; there
  is no SQL fallback, so agent commands fail until Redis is back.
- NFC scans are not listed (scan actions still run).
- Celery jobs cannot be queued; worker tracking is empty.
- Check the URLs (`CELERY_BROKER_URL`, `WORKER_TRACKING_URL`,
  `AGENT_COMMS_URL`), then restart the affected processes after Redis is back.

## Worker or Beat

- Jobs, webhooks and installations stay queued; schedules are not checked
  without Beat. API and print farm (tracking, dispatch, switch-off) run in the
  API process and are not affected.
- **Workers** page: heartbeat and lease; start a worker and exactly one Beat.
- Jobs that were running during a crash are not replayed automatically;
  check their external effect first ([troubleshooting](../operations/operations.md#troubleshooting)).
