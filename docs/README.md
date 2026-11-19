# Documentation

Start here for the current FastAPI/React application.
The following pages are the authoritative entry points for using and extending it.
Menu names match the English interface.

## I want to use the application

1. [User guide](user-guide.md): apps, notes, permissions, and administration.
2. [Jobs and schedules](jobs.md): webhooks, recurring cleanup, and error handling.
3. [Plugins](plugins.md#using-plugins): install, configure, start, and stop plugins.
4. [GitHub repository files](apps-repository-files.md): install individual app files.
5. [Printers](printers.md): live status, print history, operations and fleet overview;
   [filaments, spools and NFC tags](filaments.md); [print files](print-files.md).
6. [Production](production.md): projects, parts and automatic dispatch with operator sign-off.
7. [Devices](devices.md): pair spool stations and other LAN devices, tokens and offline state.

## I install or operate the application

1. [Installation and operations](operations.md): minimum requirements, initial setup,
   process startup, shutdown, updates, and troubleshooting.
2. [Settings reference](settings.md): defaults, effects, and required restarts.
3. [Events and lifecycle](events.md): the startup/shutdown signals actually available.

## I develop plugins, modules, or background functions

| Task | Entry point |
| --- | --- |
| Create a plugin; use the user plugin directory | [Plugin development](plugins.md#creating-a-plugin) |
| Store data without new tables | [Plugin context and datastore](plugins.md#context-and-data) |
| Register and receive local events | [Event bus](events.md) |
| Add a job handler or Celery task | [Extending jobs](jobs.md#new-handlers-and-worker-tasks) |
| Run recurring functions | [Schedules](jobs.md#schedules) |
| Add a domain module with its own tables and API | [Adding a domain module](plugins.md#adding-a-domain-module) |
| Develop React, generate the client, and run tests | [Frontend reference](../frontend/README.md) |
| Backend scripts, migrations, and tests | [Backend reference](../backend/README.md) |
| Build, flash and test the ESP32 spool station firmware | [Spool station firmware](../firmware/station/README.md) |

## Scope and historical documentation

The handbook pages linked above describe `backend/app/modules/`, the current
React interface, and the processes under `backend/app/workers/`. The backend and
frontend READMEs provide additional technical details; settings defaults are
maintained centrally in [settings.md](settings.md).

Historical architecture and user guides are in the
[documentation archive](../.archive/docs/legacy-guides-2026-10-25/README.md).
They describe previous implementations and are not current startup instructions.
The pre-existing older archive under `.archive/docs/` is retained.
Old routes such as `/tasks/history` or `/webapps` and imports from `app.tasks`
do not apply to the current backend structure.

Document changes to UI workflows, settings, or extension interfaces in the relevant
handbook page. Link new entry points here; do not add independent startup or settings
guides to module READMEs.
