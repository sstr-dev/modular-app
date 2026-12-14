# Notifications

[Documentation](../README.md) · [Events](../reference/events.md) · [Settings](../reference/settings.md)

The server sends print-farm events by email, Pushover or Home Assistant.
Configure it under **App settings → Notifications** (superusers); environment
variables win over stored values and are shown locked. **Test** sends a test
message to the selected channels (email goes to your own address).

## Channels

| Channel | Needs |
| --- | --- |
| Email | SMTP host and sender address (`SMTP_*`, `EMAILS_FROM_*` or the form), plus **Email recipients** (comma-separated) |
| Pushover | App token and user or group key from pushover.net; priority −2 … 1 (urgent events are sent one level higher, at most 1) |
| Home Assistant | The [Home Assistant connection](costs-energy.md#smart-plugs-home-assistant) and one or more notify services (e.g. `mobile_app_<device>`); the form lists the services Home Assistant reports |

Choose the channels under **Send event notifications via**. Secrets (SMTP
password, Pushover keys) are stored encrypted and need `DB_ENC_KEY`. The SMTP
settings also send account emails (password reset); those do not depend on the
selected channels.

## Events

Choose the events under **Notify about** (default: print completed, print
failed, spool low, plate awaiting confirmation):

| Event | Sent when |
| --- | --- |
| `printers.print_completed`, `printers.print_failed`, `printers.print_cancelled`, `printers.print_paused` | A recorded print changes state ([Printers](printers.md#recorded-prints)) |
| `printers.spool_low` | A booked print takes a spool to its low-stock threshold ([Filaments](filaments.md#spool-inventory-spoolman-or-filaman)) |
| `printers.powered_off` | [Automatic switch-off](costs-energy.md#automatic-switch-off) cut the power |
| `printers.offline` | A printer lost its connection for five minutes while printing or paused |
| `printers.maintenance_due`, `assets.maintenance_due` | A [maintenance task](maintenance.md) of a printer or asset reached its interval (once per due period) |
| `production.awaiting_confirmation`, `production.dispatch_failed`, `production.project_completed` | [Production](production.md) progress |
| `assets.consumable_low` | A consumable dropped below its minimum stock ([Assets](../reference/assets-import-export.md#consumables)) |
| `assets.license_expiring`, `assets.contract_notice_due`, `assets.contract_ending`, `assets.warranty_ending` | A license expiry, contract notice deadline, contract end or warranty end is within `ASSET_REMINDER_DAYS` ([Assets](assets.md#reminders)) |

Failed prints, offline printers and failed dispatches are marked urgent.
Delivery runs in the background; a failing channel is logged and does not
affect the others or the printer. For other events or targets use
[event rules](jobs.md#webhooks-and-event-rules) with a webhook.
