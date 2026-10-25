# Coding standards

## Python and packaging

Python 3.14+, PEP-621 metadata in `pyproject.toml`, src layout and setuptools packaging.
PEP 8 and PEP 257 guide style and docstrings; modern typing follows PEP 484/526/585/604.
Use built-in generics, union syntax and current forward-reference behavior. Framework
requirements and automated formatting take precedence over subjective layout preferences.

## Names, formatting and imports

Use snake_case for modules/functions/variables, PascalCase for classes and UPPER_CASE for
constants. Prefer clear full names, small functions and explicit dependencies. Avoid
mutable global application state and classes that merely act as namespaces.

Ruff handles linting, import sorting and formatting, with a shared 100-character line
limit in Ruff, EditorConfig and VS Code. Enabled rule families are E/F/I/UP/B/SIM/ASYNC/RUF.
Imports follow standard library, third party, absolute `app.*` order. No wildcard imports.
Role-specific imports in module factories are deliberate: they load only the adapter
needed at startup. Dynamic imports are limited to configured trusted module factories.

Public classes/functions have informative PEP-257 docstrings. Use Google-style Args,
Returns and Raises sections when useful; do not repeat trivial signatures in prose.
Documentation, code descriptions and user-facing text are written in English.

## Types and contracts

`mypy src` uses strict mode. Public APIs and core services are typed. Pydantic validates
inputs, outputs and settings; dataclasses model small internal descriptors; Protocols
define transport boundaries. ORM classes remain separate from response schemas.
The DBAPI connection callback uses Any at the untyped driver boundary only.

Celery/Kombu have narrowly scoped missing-import typing exceptions. a2wsgi mounts and
its standalone Uvicorn call have local argument-type exceptions because framework
ASGI/WSGI aliases disagree. Pydantic computed properties use a local `prop-decorator`
exception for mypy's decorator limitation; their return values remain typed and tested.
The Celery bootstep subclass has a local `misc` exception because Celery lacks typed
base classes; its controller boundary uses typed Protocols. No global type-checking
suppression is enabled.

## Async, errors and logging

Async I/O is preferred. Synchronous Celery publishing runs in a thread; WSGI uses the
adapter's executor. Use asyncio.sleep in async code; CPU-heavy work belongs in workers.
Every retry/readiness loop must be bounded or cancellable with backoff.

Use specific domain exceptions and sanitized HTTP errors. Never silently discard failures.
Bounded process-readiness polling has an explicit explanatory catch and a visible timeout.
Domain failures are persisted, logged and re-raised. Standard-library JSON logging records
timestamps, level, logger, message and optional task ID; avoid secret/config/payload dumps.
Only CLI tools use print for user-facing output.

## Persistence, tasks and modules

Use SQLAlchemy 2.x and explicit transaction scopes. No process-global sessions or sessions
shared between API and worker. Alembic owns schema changes; create_all is test-only.
Review generated migrations and never rewrite revisions used in shared environments.
Cancellation and completion use conditional updates to preserve concurrent state changes.

Celery adapters remain thin and register named tasks with shared=False on the provided
application. Enum values define statuses, task types and events. Module loading uses
operator configuration, validates descriptors and fails visibly; no untrusted import paths.
WebSocket messages use validated envelopes with explicit input limits.

## Tests and tools

Tests are deterministic, isolated and use temporary SQLite files. Mock waits where possible;
real network/worker smoke checks are explicitly separate. Test behavior and transaction
boundaries, not only implementation details. Shell scripts use set -euo pipefail, quote
variables and do not source .env as shell code. Pre-Commit is optional and not installed;
the four required quality commands remain directly executable.
