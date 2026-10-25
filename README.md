# Modular App

A FastAPI backend and React frontend for browser apps, private and shared notes,
users and roles, plugins, and background jobs with recurring schedules.

## Documentation

**[Central handbook](docs/README.md)** — entry points for users, operators, and developers.

| I want to … | Guide |
| --- | --- |
| Use the application | [User guide](docs/user-guide.md) |
| Install, start, stop, or update it | [Installation and operations](docs/operations.md) |
| Check minimum requirements | [Requirements](docs/operations.md#minimum-requirements) |
| Understand settings and their effects | [Settings reference](docs/settings.md) |
| Create plugins or load them from a user directory | [Plugins and modules](docs/plugins.md) |
| Use events and startup/shutdown hooks | [Events and lifecycle](docs/events.md) |
| Set up webhooks, jobs, or recurring cleanup | [Jobs and schedules](docs/jobs.md) |
| Implement new handlers or worker tasks | [Developer guide](docs/jobs.md#new-handlers-and-worker-tasks) |

Additional technical references: [Backend](backend/README.md),
[domain modules](backend/app/modules/README.md), and [frontend](frontend/README.md).

The current application uses Python 3.14, uv, Bun, SQLite/PostgreSQL, and
Redis/Valkey for background work. The API, worker, and optional Beat/event monitor
are separate processes. The Compose file provides supporting infrastructure,
not a complete application deployment. Full startup instructions are in the handbook.

Historical script helpers and architecture guides are classified in the
[documentation index](docs/README.md#scope-and-historical-documentation);
they are not startup instructions for the current backend.
