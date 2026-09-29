# DataStore

DataStore persists JSON values under a namespace and key in the application's existing database. It is always available, independently of enabled modules. 

Import `DataStore` from `app.core.database.datastore` and construct it with the shared `Database`, or use `get_container(request.app).datastore` in API adapters. All helper methods are asynchronous and commit their own short transaction:

- `register_namespace(namespace)` registers an empty namespace idempotently.
- `list_namespaces()` returns sorted namespace names.
- `get_namespace(namespace)` returns its key/value mapping, or an empty mapping.
- `get_item(namespace, key)` returns any JSON value, including null; missing items raise `KeyError`.
- `set_item(namespace, key, value)` creates or replaces a value and automatically registers its namespace.
- `delete_item(namespace, key)` deletes one item and returns the deleted count. Omit the key to clear all items while preserving the namespace.
- `delete_namespace(namespace)` removes the namespace and its items, returning whether it existed.

Use a namespace specific to each core component or module. Names and keys are case-sensitive, must contain non-whitespace characters, have at most 255 characters and cannot contain NUL. SQLite and PostgreSQL support atomic upserts. Each helper owns its transaction; several calls are not a single transaction. Namespaces organize data and are not authorization boundaries.

The API exposes `GET /api/v1/datastore/list`, `GET /api/v1/datastore/item?namespace=…&key=…`, `POST /api/v1/datastore/item` with required JSON fields `namespace`, `key`, and `value`, and `DELETE /api/v1/datastore/item?namespace=…&key=…`. Omit `key` on GET to fetch the whole namespace or on DELETE to clear it. POST replaces the complete value. A missing item returns 404, invalid input returns 422, and cross-origin browser writes return 403. Deployment authentication follows the existing application setup.

Open **DataStore** in navigation (`/tools/datastore`) to browse namespaces, select items, edit JSON, and delete items or clear a namespace. Enter a new namespace and save its first item to create it. Destructive actions require browser confirmation.
