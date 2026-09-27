# Documentation

Start with [architecture](architecture.md) for system boundaries, then use
[development](development.md#shell-script-reference) to operate a local checkout.

| Topic | Guide |
| --- | --- |
| Components, transports and resource ownership | [Architecture](architecture.md) |
| Environment variables, defaults and container overrides | [Settings](settings.md) |
| Setup, shell scripts, checks and dependency/Tailwind upgrades | [Development](development.md) |
| Database, migrations, builds and startup | [Operations](operations.md) |
| Docker/Podman targets, partial builds and deployment | [Containers](containers.md) |
| App configuration, workspace, themes, installation and data import | [Web apps](webapps.md) |
| Dashboard, modular pages, menu editor and module ownership | [Modules](modules.md) |
| Implementing a module and its adapters | [Adding a module](adding-a-module.md) |
| Declaring/submitting tasks, tracking, progress and retries | [Celery tasks](celery.md) |
| Worker discovery, leases, filters and stored metadata | [Workers](workers.md) |
| Two workers with different task sets and queues | [Worker routing](worker-routing.md) |
| JSON-RPC, discovery and internal handlers | [WebSockets](websockets.md) |
| Event transport and delivery semantics | [Events](events.md) |
| External agent process and reconnect behavior | [Agents](agents.md) |
| Code organization and conventions | [Coding standards](coding-standards.md) |
| Version numbers, tags, packages and release procedure | [Release management](releases.md) |
