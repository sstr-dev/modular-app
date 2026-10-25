# DataStore

Shared persistent JSON storage for backend modules and plugins, without individual
models. Apply the normal Alembic migration (`alembic upgrade head`) before use.
SQLite and PostgreSQL are supported.

## Manager

Import `DataStore` from `app.core.datastore` and construct it with the application's
async session factory (`request.app.state.module_session_factory` in API handlers).
Workers and plugins can pass the session factory provided by `database_scope`.
All methods are async and own an independent transaction.

| Method | Purpose |
| --- | --- |
| `register_namespace(namespace)` | Register an empty namespace, idempotently |
| `list_namespaces()` | List namespaces in ascending order |
| `set_item(namespace, key, value)` | Atomically create namespace and insert/replace value |
| `get_item(namespace, key)` | Read value; missing items raise `KeyError` |
| `get_namespace(namespace)` | Read key/value mapping; absent namespace returns `{}` |
| `delete_item(namespace, key)` | Delete one item; return deleted count |
| `delete_item(namespace)` | Clear items, retain namespace |
| `delete_namespace(namespace)` | Delete namespace and its items; return whether it existed |

Values may be any JSON value, including null. Non-finite numbers are rejected.
Names and keys are case-sensitive, contain 1–255 characters, cannot be blank or
contain NUL. Namespaces organize shared data, rather than isolating plugin access.
Use a stable module/plugin-specific namespace, or agree on one for shared data.
Concurrent writes to the same key use last-write-wins semantics.

## Superuser API

Every endpoint requires an active superuser. Normal users cannot read or write
this store through the API. Existing API-key restrictions still apply.

| Endpoint | Purpose |
| --- | --- |
| `GET /api/v1/datastore/list` | List namespaces |
| `GET /api/v1/datastore/item` | Read one item or a namespace |
| `POST /api/v1/datastore/item` | Upsert JSON body containing `namespace`, `key`, `value` |
| `DELETE /api/v1/datastore/item` | Delete one item or clear namespace |
| `POST /api/v1/datastore/namespace` | Register empty namespace |
| `DELETE /api/v1/datastore/namespace` | Remove namespace and all items |

Except for POST item, pass `namespace` and optional `key` as query parameters.
Omitting `key` on item GET/DELETE addresses all items in the namespace.
A missing individual item returns 404; invalid names or values return 422.
