# Modular App

Manage applications and background tasks from one dashboard. Configure navigation,
open embedded apps, run example tasks and follow worker activity. Python modules let
you add your own features.

## Get started

For the local setup you need **uv**, **Git**, **Linux** and **Docker Compose v2**
or **Podman with a compatible Compose provider**. Initial setup requires internet
access; npm is not needed. Install [uv](https://docs.astral.sh/uv/getting-started/installation/)
first; uv selects Python 3.14 from `.python-version` and downloads it if needed.

Run these commands from the project directory:

```bash
./scripts/bootstrap.sh
./scripts/start.sh
```

Open **<http://127.0.0.1:8000/>**.

Bootstrap installs dependencies, prepares the database and creates `.env` if it does
not already exist. Start launches the application and its supporting services.
For setup options or troubleshooting, see [local development](docs/development.md).

Prefer separate containers? Follow the [container setup](docs/containers.md#build-and-run).

## First steps

- **Dashboard** (`/`): check system status, workers and recent tasks.
- **Menu editor** (`/settings/menu`): add applications and links, choose icons and sort the menu.
- **Example tasks** (`/tasks/examples`): run a task, then follow it in **Task history** (`/tasks/history`).
- **Apps → Manager** (`/webapps`): open the application workspace.

Use the top-bar buttons to change the theme or show, hide and collapse the menu to
icons. See the [dashboard guide](docs/dashboard.md) for navigation, sorting and branding,
and [web apps](docs/webapps.md) for application installation and management.

## Configure your app

Edit `.env` and restart the application after changes. Existing `.env` files are
preserved during setup.

- [Settings reference](docs/settings.md): available options and defaults.
- [.env.example](.env.example): commented configuration template.
- [Name and logo](docs/dashboard.md#set-the-brand-name-and-logo): branding options.

## Everyday commands

| Task | Command |
| --- | --- |
| Build application containers | `./scripts/build.sh` |
| Build local frontend CSS | `./scripts/build.sh css` |
| Check running services | `./scripts/status.sh` |
| Read API logs | `./scripts/logs.sh api` |
| Restart after configuration changes | `./scripts/restart.sh` |
| Stop the local stack | `./scripts/stop.sh` |

Stopping preserves databases and volumes. After an update that changes the database
schema, run `./scripts/migrate.sh` before restarting. More options are in the
[shell script reference](docs/development.md#shell-script-reference).

## Learn more

- [Documentation index](docs/README.md): all user, development and operations guides.
- [API documentation](http://127.0.0.1:8000/docs): explore the running local API.
- [Development and checks](docs/development.md): work on the code and run tests.
- [Add a module](docs/adding-a-module.md): extend the application.
- [Deployment and limits](docs/containers.md): run separate services and understand deployment requirements.
