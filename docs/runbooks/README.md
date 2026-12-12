# Runbooks

[Documentation](../README.md) · [Installation and operations](../operations/operations.md) · [System overview](../architecture/system-overview.md)

Step-by-step procedures for a concrete occasion. Each runbook lists what to
check before, the steps, how to verify the result and how to go back.

| Runbook | Occasion |
| --- | --- |
| [Backup and restore](backup-and-restore.md) | Regular backup, restore after data loss, move to a new host |
| [Update and migration](update-and-migration.md) | New version or image, database schema changes, rollback |
| [SQLite to PostgreSQL](sqlite-to-postgresql.md) | Move the database between SQLite and PostgreSQL |
| [Storage from local to S3](storage-local-to-s3.md) | Move blobs to an S3-compatible store |
| [Re-enroll an agent](re-enroll-agent.md) | Credentials lost, new host, agent stays offline |
| [Re-pair a station or recover an update](station-recovery.md) | Token lost, flash erased, firmware update failed |
| [Recover administrator access](admin-access.md) | Password lost, SSO unavailable |
| [Outages: integrations, Redis, worker](outages.md) | An external system, Redis/Valkey or the worker is down |
