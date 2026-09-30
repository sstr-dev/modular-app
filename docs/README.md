# Documentation

## Get started

1. Follow the [project README](../README.md) to install and start the app.
2. Use the [dashboard guide](dashboard.md) to explore navigation and the menu editor.
3. Open [Web apps](webapps.md) to configure applications, themes and imports.

For setup problems, see [Development](development.md). For configuration values,
use the [Settings reference](settings.md).

For multi-user access, follow [Users, roles and authentication](auth.md).

## Develop and extend

Start with the runnable [first module tutorial](adding-a-module.md#your-first-module).
Then choose the references relevant to your feature.

| Topic | Guide |
| --- | --- |
| Setup, shell scripts, checks and dependency/Tailwind upgrades | [Development](development.md) |
| Implementing a module and its adapters | [Adding a module](adding-a-module.md) |
| Module lifecycle, frontend pages and static assets | [Modules](modules.md) |
| Reusable namespace/key storage and CRUD helpers | [DataStore](datastore.md) |
| Components, transports and resource ownership | [Architecture](architecture.md) |
| Storage, transactions and schema history | [Database](database.md) |
| Declaring/submitting tasks, tracking, progress and retries | [Celery tasks](celery.md) |
| Worker discovery, leases, filters and stored metadata | [Workers](workers.md) |
| Two workers with different task sets and queues | [Worker routing](worker-routing.md) |
| JSON-RPC, discovery and internal handlers | [WebSockets](websockets.md) |
| Event transport and delivery semantics | [Events](events.md) |
| External agent process and reconnect behavior | [Agents](agents.md) |
| Code organization and conventions | [Coding standards](coding-standards.md) |

## Operate and deploy

| Topic | Guide |
| --- | --- |
| Environment variables, defaults and container overrides | [Settings](settings.md) |
| Database, migrations, builds and startup | [Operations](operations.md) |
| Docker/Podman targets, partial builds and deployment | [Containers](containers.md) |
| External modules, Docker/Kubernetes mounts and Python import paths | [External modules](modules.md#external-modules-in-docker-and-kubernetes) |
| Version numbers, tags, packages and release procedure | [Release management](releases.md) |
