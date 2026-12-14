"""Recurring maintenance of printers and assets.

- `models`: `MaintenanceTask` for exactly one printer or one asset
- `service`: due state (print hours for printers, days for both), marking a
  task done (printer log entry or asset history event), printers with due tasks
- `router`: HTTP routes under `/maintenance`; `maintenance:manage` defines
  tasks, `maintenance:perform` marks them done; reading follows the subject
  (printers:read + printers:details, or assets:read)
- `reminders`: hourly loop that sends `printers.maintenance_due` or
  `assets.maintenance_due` once per due period and holds printers if asked
"""
